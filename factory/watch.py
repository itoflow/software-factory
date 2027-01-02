"""The watcher: cron every 2 minutes, or event-driven with --loop, no model tokens.

Each pass:
  1. Mail: a thread with unread bus mail older than nudge_after_s and an idle
     pane gets one line typed in: a fixed one, or, for a thread that
     bus.inline_mail names, its short messages themselves (factory/inline.py),
     marked read once the pane has taken the line. Ignored unread mail keeps
     the nudge_cooldown_s ceiling; brand-new mail arriving after every
     previously nudged message was read uses bus.new_mail_cooldown_s instead.
     Mail stuck longer than
     stuck_alert_s gets a bus alert to the Router; the Router's own stuck mail
     goes to the owner as a notification. A Router that nothing can be typed to
     for router_unreached_minutes is also told to the threads in
     router_unreached_tell, once an hour. A pane left scrolled back takes no
     keys: once nobody has touched it for leave_scroll_after_s, it returns to
     the live view and gets the nudge.
  2. Blocked panes: a pane on a permission menu or dialog for dialog_after_s
     gets a tier-1 row on the owner's attention view (only the owner answers
     permission prompts) and the Router one bus alert, again while it stays blocked, after each gap in
     dialog_realert_s in turn (the last one repeats). The
     row, alert and notification name the pane and the kind of dialog, never text from the request. A pane at a usage limit gets a row and one bus alert
     for the Router, once per episode. Rows close when the pane clears or its
     window closes, and that ends the episode: the next dialog or limit in the
     same window alerts anew.
  3. Runs: a run whose last.md has landed gets a due row and one compact
     RUN-DONE bus message for its owner (push, not poll). A run whose window
     closed, or whose pane has not changed for run_idle_s, gets a fallback
     last.md so nobody waits forever.
  4. Board: a thread whose lane has claimable tasks, that holds no live lease
     and whose pane is idle gets one fixed line telling it to claim (the brief
     reaches it only when it claims). At most one per thread per
     nudge_cooldown_s. A lease that ran out tells the task's poster once. A run
     still working renews its owner's leases on every pass.
  5. Disk: free space under disk.min_free_gb sends the Router one alert (again
     every disk.alert_cooldown_s while it stays low), and one line when it
     recovers. A full disk can corrupt the tracker database, so an hourly scan
     is too slow to catch it.

  factory watch [--dry-run] [--loop]

Cron:  */2 * * * * FACTORY_HOME=... /path/to/factory watch >> <home>/watch.log 2>&1
Loop:  FACTORY_HOME=... /path/to/factory watch --loop >> <home>/watch.log 2>&1
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import json
import re
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import time

try:
    import fcntl
except ImportError:
    fcntl = None

from . import board, bus, inline, panes, tracker
from . import config as cfgmod
from .threads import _tmux, load_threads, windows
from .timeutil import parse_ts

WHO = "watch"


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40]


def summarize_report(path, limit: int = 200) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")[:4096]
        if text.startswith("# NO REPORT"):   # never the screen copy a watcher fallback holds
            text = text.split("\n~~~\n", 1)[0]
        return " ".join(text.split())[:limit]
    except OSError:
        return ""


NUDGE_PREFIX = inline.TAG
nudge_line = inline.fixed_line
TOOK_WAITS = (1.5, 3.0)   # seconds to look at the pane again after typing mail into it


def board_line(lane: str, n: int) -> str:
    q = shlex.quote(lane)
    return (f"{NUDGE_PREFIX} {n} task{'s' if n != 1 else ''} ready for {lane} on the board: "
            f"run factory board claim --lane {q}")


def notify(title: str, text: str) -> bool:
    """False when the notification failed. It never raises: a desktop message must not end the watch pass."""
    if sys.platform != "darwin":
        return True   # no desktop channel here: the watch log is the record
    try:
        return subprocess.run(["osascript", "-e", f"display notification {json.dumps(text)} with title {json.dumps(title)}"],
                              capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class Watcher:
    def __init__(self, cfg, capture_fn=None, windows_fn=None, send_fn=None, notify_fn=None, clock=None, dry_run=False,
                 free_gb_fn=None, kill_fn=None, mode_fn=None, leave_scroll_fn=None):
        self.cfg = cfg
        self.kill = kill_fn or (lambda target: _tmux("kill-window", "-t", target, check=False).returncode == 0)
        self.capture = capture_fn or (lambda target: panes.capture(target, ansi=True))
        self.windows = windows_fn or (lambda: windows(cfg.session))
        self.send = send_fn or panes.type_line
        self.copy_mode = mode_fn or panes.in_copy_mode
        self.leave_scroll = leave_scroll_fn or panes.leave_stale_scroll
        self.notify = notify_fn or (notify if cfg["watch"].get("notify", True) else (lambda *a: None))
        self.clock = clock or time.time
        self.dry = dry_run
        self.free_gb = free_gb_fn or (lambda: shutil.disk_usage(cfg["disk"]["path"]).free / 1e9)
        self.state_path = cfg.path("watch_state.json")
        try:
            self.state = json.loads(self.state_path.read_text())
        except (OSError, ValueError):
            self.state = {}
        self.log: list[str] = []
        self._panes: dict[str, str | None] = {}
        self._pending_mail: list[tuple[str, str]] = []
        self._scrolls: set[str] = set()   # scrolls still open in this pass; a timer outside it is stale
        self._working: set[str] = set()   # owners of runs still working this pass
        self._due_s: float | None = None
        self._retry_busy = False
        self._retry_blocked = False

    def _record_due(self, wait_s: float) -> None:
        if wait_s > 0:
            self._due_s = wait_s if self._due_s is None else min(self._due_s, wait_s)

    def next_delay_s(self) -> float | None:
        """Earliest seconds until a fast re-check makes sense (for --loop), or None when idle."""
        w = self.cfg["watch"]
        waits: list[float] = []
        if self._due_s is not None:
            waits.append(max(0.5, self._due_s))
        if self._retry_busy:
            waits.append(max(0.5, float(w["loop_busy_retry_s"])))
        if self._retry_blocked:
            waits.append(max(1.0, float(w["loop_blocked_retry_s"])))
        return min(waits) if waits else None

    def pane(self, window: str) -> str | None:
        if window not in self._panes:
            self._panes[window] = self.capture(f"{self.cfg.session}:{window}")
        return self._panes[window]

    def say(self, line: str) -> None:
        self.log.append(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.clock())) + " " + line)

    # ---- 1. mail
    def unscroll(self, target: str, after: int) -> None:
        """Leave a scroll first seen `after` seconds ago. Its viewer may have just detached, so a missing terminal proves nothing."""
        key, now = f"scroll:{target}", self.clock()
        if not self.copy_mode(target):
            return
        if now - self.state.setdefault(key, now) >= after and self.leave_scroll(target, after):
            self.say(f"LEFT-SCROLL {target}")
        else:
            self._scrolls.add(key)

    def nudge(self, target: str, line: str, after: int = 0) -> str | None:
        """Type one line into an idle pane, first leaving a scroll untouched for `after` seconds. Returns why it could not."""
        try:
            if after:
                self.unscroll(target, after)
            fresh = self.capture(target)   # the pane may have changed since the pass looked: a draft, a new turn
            if panes.state(fresh) != "idle":
                return "its pane is no longer idle"
            panes.safe_send(target, line, capture_fn=lambda _t: fresh, mode_fn=self.copy_mode, type_fn=self.send)
        except panes.Refused as e:
            return "its pane is scrolled back or shows a tmux picker" if e.code == 3 else e.message.splitlines()[0]
        except (subprocess.SubprocessError, OSError) as e:   # the window closed between capture and send
            return f"typing failed ({type(e).__name__})"
        return None

    def mail_line(self, name: str) -> tuple[str, list[int], int]:
        """(line to type, ids it holds whole, newest id it mentions or 0)."""
        shown = self.state.get(f"shown:{name}", 0)
        on = {n.lower() for n in self.cfg["bus"]["inline_mail"]} & {name, "all"}
        held = {m["id"] for m in bus.held_lines(self.cfg)}   # they wait for the sweep, and must not crowd out the rest
        rows = [r for r in bus.inbox(self.cfg.db, name, peek=True) if r["id"] not in held] if on else []
        if not rows or rows[-1]["id"] <= shown:
            return nudge_line(name), [], 0
        return inline.build(rows, name, self.cfg["owner"]["name"], shown)

    def took(self, target: str, line: str) -> bool:
        """The pane shows the line as a sent turn: all of it is on the screen and the input box is empty. Any doubt is a no:
        the mail stays unread and the next nudge shows it again."""
        for w in TOOK_WAITS:
            time.sleep(w)
            try:
                screen = self.capture(target) or ""
            except (OSError, subprocess.SubprocessError):
                continue
            if panes.state(screen) in ("idle", "busy") and panes.empty_box(screen) and inline.arrived(line, panes.ANSI_RE.sub("", screen)):
                return True
        return False

    def mail(self, threads, live) -> None:
        b = self.cfg["bus"]
        now = self.clock()
        by_name = {t.name.lower(): t for t in threads}
        router = self.cfg["router"]["name"].lower()   # the bus keeps names in lower case
        unread = bus.waiting(self.cfg)
        if router not in {g["recipient"] for g in unread}:
            self.state.pop("unreached", None)   # nothing waits for it
        for g in unread:
            name, age = g["recipient"], now - parse_ts(g["oldest_utc"]).timestamp()
            if age < b["nudge_after_s"]:
                self._record_due(b["nudge_after_s"] - age)
                continue
            t = by_name.get(name)
            reason, reached = None, False   # reached: something can be typed into its pane
            if t is None:
                reason = "no thread of that name in threads.tsv"
            elif live is None or t.window not in live:
                reason = "its window is missing"
                if live is not None:
                    self._retry_blocked = True
            else:
                st = panes.state(self.pane(t.window))
                if st == "idle":
                    reason, reached = "it gets the notices but has not read them", True
                    last_nudge = self.state.get(f"nudge:{name}", 0)
                    nudged_max = self.state.get(f"nudged_max:{name}")
                    # Brand-new mail after every previously nudged message was read uses the short cooldown;
                    # still-unread mail keeps the full nudge_cooldown_s anti-spam ceiling.
                    cooldown = (
                        b["new_mail_cooldown_s"]
                        if nudged_max is not None and g["oldest_id"] > nudged_max
                        else b["nudge_cooldown_s"]
                    )
                    elapsed = now - last_nudge
                    if elapsed >= cooldown:
                        target, (line, whole, newest) = f"{self.cfg.session}:{t.window}", self.mail_line(name)
                        refused = None if self.dry else self.nudge(target, line, self.cfg["watch"]["leave_scroll_after_s"])
                        if refused:
                            reason, reached = refused, False
                            self._retry_blocked = True
                            self.say(f"NUDGE-REFUSED {name}: {reason}")
                        else:
                            self.state[f"nudge:{name}"] = now
                            seen = bool(newest) and not self.dry and self.took(target, line)
                            if seen:
                                self.state[f"shown:{name}"] = newest
                                if whole:
                                    bus.mark_read(self.cfg.db, whole)
                            self.state[f"nudged_max:{name}"] = newest if (seen and newest) else g["newest_id"]
                            if seen and whole and newest < g["newest_id"]:
                                rem = next((x for x in bus.waiting(self.cfg) if x["recipient"] == name), None)
                                if rem and rem["oldest_id"] > newest:
                                    self._record_due(b["new_mail_cooldown_s"])
                            self.say(f"NUDGE {name} unread={g['unread']}" + (f" delivered={len(whole) if seen else 0}" if whole else "")
                                     + ("" if seen or not newest else " NOT-SEEN"))
                    else:
                        self._record_due(cooldown - elapsed)
                else:
                    reason = f"its pane is {st}"
                    if st == "busy":
                        self._retry_busy = True
                    else:
                        self._retry_blocked = True
            if name == router:
                self.router_unreached(reached, g["unread"], reason, now - age)
            if age < b["stuck_alert_s"]:
                continue
            if now - self.state.get(f"stuck:{name}", 0) < b["stuck_alert_cooldown_s"]:
                continue
            # The nudge above, or the reader, may have read some of it since this pass began.
            g = next((x for x in bus.waiting(self.cfg) if x["recipient"] == name), None)
            if g is None or (age := now - parse_ts(g["oldest_utc"]).timestamp()) < b["stuck_alert_s"]:
                continue
            self.say(f"STUCK-MAIL {name}: {reason}")
            is_router = name == router
            if is_router:   # mail to the Router about the Router would sit in the same box
                if not self.dry and self.notify("Router not reading", f"{g['unread']} unread for {int(age // 60)} min; {reason}.") is False:
                    self.say("NOTIFY-FAILED owner: the Router's stuck mail; trying again next pass")
                    continue
            self.state[f"stuck:{name}"] = now
            if not self.dry and not is_router:
                bus.send(self.cfg.db, self.cfg["router"]["name"],
                         f"Mail stuck: {name} has {g['unread']} unread for {int(age // 60)} min; {reason}. "
                         "Look for a draft in its input box, a dialog, or a closed window.", sender=WHO)
        for key in [k for k in self.state if k.startswith("scroll:") and k not in self._scrolls]:
            del self.state[key]

    def router_unreached(self, reached: bool, unread: int, reason: str, oldest: float) -> None:
        """The Router's own mail cannot say that no mail reaches it, and a notification needs the owner at this machine.
        After watch.router_unreached_minutes with no way to type to it, tell watch.router_unreached_tell, once an hour."""
        w, now = self.cfg["watch"], self.clock()
        minutes, tell = w.get("router_unreached_minutes") or 0, w.get("router_unreached_tell") or []
        if reached or not minutes or not tell:
            self.state.pop("unreached", None)
            return
        # Unread mail newer than the start means the Router read the older mail since: count from the newer one.
        since = self.state["unreached"] = max(self.state.get("unreached", now), oldest)
        stuck = int((now - since) // 60)
        if stuck < minutes or now - self.state.get("unreached_told", 0) < 3600:
            return
        self.state["unreached_told"] = now
        self.say(f"ROUTER-UNREACHED {stuck} min: {reason}")
        text = (f"THE ROUTER GETS NO MAIL: no mail reached it for {stuck} min ({reason}); {unread} unread. Look at "
                f"its window without typing into it. A menu or a draft there is for the {self.cfg['owner']['name']} to answer.")
        self._pending_mail += [(str(n), text) for n in tell if str(n).lower() != self.cfg["router"]["name"].lower()]

    # ---- 2. blocked panes
    def end_episode(self, con, kind: str, name: str, why: str) -> None:
        """The thread's pane no longer shows this blocker: forget the episode, and close its row.

        The next dialog or limit in the same window is then a new episode: it waits dialog_after_s again and
        raises again, instead of hiding behind the alert of the one before.
        """
        key, rid = f"{kind}:{name}", f"{kind}-{slug(name)}"
        if key not in self.state:
            return
        del self.state[key]
        self.state.pop(key + ":raised", None)
        self.state.pop(key + ":fp", None)
        self.state.pop(key + ":told", None)
        if not self.dry:
            tracker.ensure_closed(con, rid, WHO, why)
        self.say(f"CLEAR {rid}")

    def blockers(self, con, threads, live) -> None:
        now = self.clock()
        after, again = self.cfg["watch"]["dialog_after_s"], self.cfg["watch"]["dialog_realert_s"]
        gaps = [g for g in (again if isinstance(again, list) else [again]) if g]   # one number: the same gap each time
        owner, router = self.cfg["owner"]["name"], self.cfg["router"]["name"]
        for t in threads:
            if live is None:
                continue
            # A closed window shows no blocker, so it ends the episode too.
            text = self.pane(t.window) if t.window in live else None
            st = panes.state(text) if t.window in live else "closed"
            what = panes.dialog(text) if st == "dialog" else ("", "", "")
            where = f"{self.cfg.session}:{t.window}"
            for kind in ("dialog", "limit"):
                key, rid = f"{kind}:{t.name}", f"{kind}-{slug(t.name)}"
                if st == kind == "dialog" and self.state.get(key + ":fp", what[2]) != what[2]:
                    self.end_episode(con, kind, t.name, "another dialog replaced it")
                if st != kind:
                    self.end_episode(con, kind, t.name, "window closed" if st == "closed" else f"{kind} cleared")
                    continue
                first = self.state.setdefault(key, now)
                if kind == "dialog":
                    self.state.setdefault(key + ":fp", what[2])
                last = self.state.get(key + ":raised")
                if last is True:   # a state file from before the repeat stored a flag, not a time
                    last = self.state[key + ":raised"] = now
                told = self.state.get(key + ":told", 1)   # alerts sent in this episode, once there is a last one
                repeat = kind == "dialog" and last and gaps and now - last >= gaps[min(told, len(gaps)) - 1]
                if now - first < after or (last and not repeat):
                    continue
                self.state[key + ":raised"], self.state[key + ":told"] = now, told + 1 if last else 1
                self.say(f"{'REALERT' if last else 'RAISE'} {rid}")
                if self.dry:
                    continue
                if kind == "dialog":
                    # The kind of dialog and, for a picker, its fixed title: never text from the request.
                    label = (f"{what[0]} dialog" if what[0] != "other" else "dialog") + (f" ({what[1]})" if what[1] else "")
                    ask = f"{t.name} has sat on a {label} in {where} since {fmt_s_ep(first)}. Only you can answer it, in its window."
                    tracker.ensure_open(con, rid, WHO, f"{t.name} blocked on a {label}", tier=1, rank=0, kind="ask",
                                        owner=owner, ask=ask, pick="Read it and answer in the window", next_check_utc="now")
                    self.notify("Thread blocked", f"{t.name}: {label} in {t.window}")
                    self._pending_mail.append((router, f"{'STILL ' if last else ''}BLOCKED: {t.name} ({where}) waits on a {label} "
                                               f"(row {rid}); only {owner} can answer it, in its window."))
                else:
                    tracker.ensure_open(con, rid, WHO, f"{t.name} hit a usage limit; move its work or wait for the reset",
                                        kind="ask", owner=router, next_check_utc="now")
                    self._pending_mail.append((
                        router,
                        f"USAGE LIMIT: {t.name} ({where}) hit a usage limit (row {rid}); "
                        "move urgent work to another model or wait for the reset.",
                    ))

    # ---- 3. runs
    def run_owner(self, d, threads) -> str:
        """The thread a run reports to. Prefer an exact thread name over a shared-window fallback, in any case;
        anything else goes to the Router, so a finished run never reports into an unread mailbox."""
        router = self.cfg["router"]["name"]
        try:
            raw = (d / "owner").read_text().strip().lower()
        except OSError:
            return router
        for t in threads:
            if raw == t.name.lower():
                return t.name
        for t in threads:
            if raw == t.window.lower():
                return t.name
        return raw if raw == router.lower() else router

    def runs(self, con, live, threads=()) -> None:
        root = self.cfg.path("runs")
        if not root.exists():
            return
        now = self.clock()
        for d in sorted(p for p in root.iterdir() if (p / "started").exists()):
            name, last, win = d.name, d / "last.md", f"run-{d.name}"
            if not last.exists() and live is not None:
                tail = ""
                if win not in live:
                    reason = "The run's window closed before it wrote last.md."
                else:
                    self._working.add(self.run_owner(d, threads))   # its board leases are renewed after the commit
                    cap = self.pane(win) or ""
                    h = hashlib.md5(cap.encode()).hexdigest()
                    seen = self.state.get(f"idle:{name}")
                    if not seen or seen["h"] != h:
                        self.state[f"idle:{name}"] = {"h": h, "t": now}
                        continue
                    if now - seen["t"] < self.cfg["watch"]["run_idle_s"]:
                        continue
                    reason = f"The run's window has not changed for {int((now - seen['t']) // 60)} min and it has not written last.md."
                    st, kind = panes.state(cap), panes.dialog(cap)[0]
                    # An approval, also one whose controls sit above the lines state() reads: name its kind, copy none
                    # of its text. A screen state() calls idle is a finished turn, even when it printed a question.
                    if st == "dialog" or (st != "idle" and kind != "other"):
                        reason += f" It waits on a {kind} dialog; answer it in its window."
                    else:
                        tail = cap[-3000:]
                self.state.pop(f"idle:{name}", None)
                if not self.dry:
                    last.write_text(f"# NO REPORT: fallback written by the watcher\n\n{reason} Read the window if it is still open, "
                                    f"and look in {d} for files.\n\n" + (f"~~~\n{tail}\n~~~\n" if tail else ""))
                    (d / "fallback").write_text(fmt_s_ep(now))
                self.say(f"NO-REPORT {name}")
            if last.exists() and (d / "fallback").exists() and not last.read_text().startswith("# NO REPORT"):
                for m in ("reported", "fallback"):
                    (d / m).unlink(missing_ok=True)
            if last.exists() and not (d / "reported").exists():
                owner = self.run_owner(d, threads)
                self.say(f"RUN-DONE {name} -> {owner}")
                if self.dry:
                    continue
                rid = f"run-done-{slug(name)}"
                tracker.ensure_open(con, rid, WHO, f"Run {name} finished: read {last}, act, close its window",
                                    kind="run", owner=owner, waits_on=f"{owner}: read last.md", next_check_utc="now")
                # Sent once the tracker transaction commits (run() below); the bus shares the database file.
                summary = summarize_report(last) or "(empty)"
                self._pending_mail.append((owner, f"RUN-DONE {name} (row {rid}): {summary} | {last}"))
                (d / "reported").write_text(fmt_s_ep(now))
                self.notify("Run finished", f"{name} -> {owner}")
            self.close_if_read(con, d, win, live, now)

    def close_if_read(self, con, d, win: str, live, now: float) -> None:
        """Close a finished run's window once its owner marked the run-done row done and its screen has not changed for
        watch.close_quiet_s. The screen's text decides, not the terminal's activity time: an idle agent interface
        writes to the terminal every second without changing a character, so an activity check kept 74 of 76
        finished windows open."""
        name = d.name
        if not self.cfg["watch"].get("close_read_runs", True) or live is None or win not in live:
            return
        if not ((d / "last.md").exists() and (d / "reported").exists()):
            return
        row = tracker.find(con, f"run-done-{slug(name)}")
        if not row or row["state"] not in ("done", "dropped"):
            return
        h = hashlib.md5((self.pane(win) or "").encode()).hexdigest()
        seen = self.state.get(f"read:{name}")
        if not seen or seen["h"] != h:
            self.state[f"read:{name}"] = {"h": h, "t": now}
            return
        if now - seen["t"] < self.cfg["watch"].get("close_quiet_s", 600) or self.dry:
            return
        if self.kill(f"{self.cfg.session}:{win}"):
            self.state.pop(f"read:{name}", None)
            self.say(f"CLOSED run-{name}: finished, read, screen unchanged")

    # ---- 4. board
    def board(self, threads, live) -> None:
        now = self.clock()
        at = dt.datetime.fromtimestamp(now, dt.UTC).replace(microsecond=0)
        router = self.cfg["router"]["name"]
        con = board.connect(self.cfg.db)
        try:
            if not self.dry:
                for owner in sorted(self._working):
                    board.renew(con, owner, at=at)
                for r in board.lapsed(con, at):
                    self.say(f"BOARD-LAPSED {r['task_id']} {r['lane']} {r['lease_owner']}")
                    try:
                        bus.send(self.cfg.db, r["poster"] or router,
                                 f"Board: {r['task_id']} ({r['lane']}: {(r['title'] or '')[:80]}) lease held by {r['lease_owner']} "
                                 f"ran out at {r['lease_until']}, and the task went back to {r['lane']} then. "
                                 f"Now: factory board show {r['task_id']}", sender=WHO, at=at)
                    except bus.BusError:
                        bus.send(self.cfg.db, router, f"Board: {r['task_id']} lease held by {r['lease_owner']} ran out; "
                                 f"its poster {r['poster']!r} has no mailbox.", sender=WHO, at=at)
                    board.told(con, r["n"], at)
            free = board.free_lanes(con, at)
            busy = {x.lower() for x in board.busy_lanes(con, at)}
        finally:
            con.close()
        unread = {g["recipient"] for g in bus.waiting(self.cfg)}
        # by window, not name: two names sharing a window share both mail priority and live-lease suppression
        unread_windows = {t.window for t in threads if t.name.lower() in unread}
        busy_windows = {t.window for t in threads if t.name.lower() in busy}
        nudged_windows: set[str] = set()
        for t in threads:
            n = free.get(t.name)
            # mail goes first, and a window holding a live lease under any alias gets no second task
            if not n or t.window in unread_windows or t.window in busy_windows or t.window in nudged_windows or live is None:
                continue
            if t.window not in live:
                self._retry_blocked = True
                continue
            st = panes.state(self.pane(t.window))
            if st != "idle":
                if st == "busy":
                    self._retry_busy = True
                else:
                    self._retry_blocked = True
                continue
            elapsed = now - self.state.get(f"board:{t.name}", 0)
            if elapsed < self.cfg["bus"]["nudge_cooldown_s"]:
                self._record_due(self.cfg["bus"]["nudge_cooldown_s"] - elapsed)
                continue
            if not self.dry:
                refused = self.nudge(f"{self.cfg.session}:{t.window}", board_line(t.name, n))
                if refused:
                    self._retry_blocked = True
                    self.say(f"BOARD-REFUSED {t.name}: {refused}")
                    continue
            self.state[f"board:{t.name}"] = now
            nudged_windows.add(t.window)
            self.say(f"BOARD {t.name} ready={n}")

    # ---- 5. disk
    def disk(self) -> None:
        try:
            free = self.free_gb()
        except OSError:
            return
        d, now, router = self.cfg["disk"], self.clock(), self.cfg["router"]["name"]
        if free < d["min_free_gb"]:
            if "disk:low" in self.state and now - self.state["disk:low"] < d["alert_cooldown_s"]:
                return
            self.state["disk:low"] = now
            self.say(f"DISK LOW {free:.0f} GB")
            if not self.dry:
                bus.send(self.cfg.db, router, f"DISK LOW: {free:.0f} GB free on {d['path']} (floor {d['min_free_gb']} GB). "
                         "Find what grows and have its owner clear it; 'factory reap' lists worktrees safe to remove.", sender=WHO)
        elif "disk:low" in self.state and free >= d["min_free_gb"] + d["recover_margin_gb"]:
            del self.state["disk:low"]
            self.say(f"DISK OK {free:.0f} GB")
            if not self.dry:
                bus.send(self.cfg.db, router, f"Disk recovered: {free:.0f} GB free on {d['path']}.", sender=WHO)

    def flush_mail(self) -> None:
        if not self.dry and self._pending_mail:
            at = dt.datetime.fromtimestamp(self.clock(), dt.UTC).replace(microsecond=0)
            for recipient, text in self._pending_mail:
                try:
                    bus.send(self.cfg.db, recipient, text, sender=WHO, at=at)
                except bus.BusError as e:
                    self.say(f"no bus message to {recipient} ({e})")
        self._pending_mail.clear()

    def _live_run_owners(self, live, threads) -> set[str]:
        root = self.cfg.path("runs")
        if live is None or not root.exists():
            return set()
        owners: set[str] = set()
        for d in root.iterdir():
            if (d / "started").exists() and not (d / "last.md").exists() and f"run-{d.name}" in live:
                owners.add(self.run_owner(d, threads))
        return owners

    def run(self, full: bool = True) -> list[str]:
        threads = load_threads(self.cfg.threads_file)
        live = self.windows()
        live = set(live) if live is not None else None
        if full:
            con = tracker.connect(self.cfg.db)
            con.executescript(bus.SCHEMA)
            with con:
                self.blockers(con, threads, live)
                self.runs(con, live, threads)
            con.close()
            self.flush_mail()
        else:
            self._working = self._live_run_owners(live, threads)
        self.mail(threads, live)
        self.flush_mail()
        try:
            self.board(threads, live)
        except (sqlite3.Error, board.BoardError, bus.BusError) as e:   # the board must not stop the pass
            self.say(f"BOARD-ERROR {type(e).__name__}: {str(e)[:160]}")
        if full:
            self.disk()
        if not self.dry:
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state, sort_keys=True))
            tmp.replace(self.state_path)
            self.cfg.path("watch.heartbeat").write_text(fmt_s_ep(self.clock()) + "\n")
        return self.log


def fmt_s_ep(epoch: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


@contextlib.contextmanager
def _watch_lock(cfg, blocking: bool = False):
    """Serialize watcher passes so cron and --loop never race on watch_state.json or double-nudge."""
    if fcntl is None:
        yield True
        return
    lock_path = cfg.path("watch.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+", encoding="utf-8") as fh:
        flags = fcntl.LOCK_EX if blocking else (fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            fcntl.flock(fh.fileno(), flags)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _wake_token(path) -> tuple[int, str] | None:
    try:
        st = path.stat()
        return (st.st_mtime_ns, path.read_text(encoding="utf-8", errors="replace")[:64])
    except OSError:
        return None


def watch_loop(cfg, *, dry_run: bool = False, runner=None, clock=time.monotonic, sleep_fn=time.sleep,
               max_passes: int | None = None, on_lines=None) -> int:
    """Event-driven watcher loop: fast mail/board passes on .bus_wake, full passes every watch.loop_full_s."""
    wcfg = cfg["watch"]
    poll_s = max(0.05, float(wcfg["loop_poll_s"]))
    full_s = max(1.0, float(wcfg["loop_full_s"]))
    wake = bus.wake_path(cfg.db)
    stop = False

    def _stop(*_a):
        nonlocal stop
        stop = True

    prev_term = None
    if max_passes is None:
        try:
            prev_term = signal.signal(signal.SIGTERM, _stop)
        except ValueError:
            prev_term = None

    def emit(lines: list[str]) -> None:
        if on_lines is not None:
            on_lines(lines)
        else:
            for line in lines:
                print(line, flush=True)

    def run_pass(full: bool) -> float | None:
        if runner is not None:
            lines, delay = runner(full)
            emit(lines)
            return delay
        if dry_run:
            w = Watcher(cfg, dry_run=True)
            emit(w.run(full=full))
            return w.next_delay_s()
        with _watch_lock(cfg, blocking=True) as got:
            if not got:
                return poll_s
            w = Watcher(cfg, dry_run=False)
            emit(w.run(full=full))
            return w.next_delay_s()

    passes = 0
    last_wake = _wake_token(wake)
    last_full: float | None = None
    retry_at: float | None = None
    try:
        while not stop and (max_passes is None or passes < max_passes):
            now = clock()
            token = _wake_token(wake)
            woke = token != last_wake
            need_full = last_full is None or (now - last_full >= full_s)
            retry_due = retry_at is not None and now >= retry_at
            if need_full or woke or retry_due:
                last_wake = token
                try:
                    delay = run_pass(full=need_full)
                except Exception as e:
                    emit([f"{fmt_s_ep(time.time())} WATCH-ERROR {type(e).__name__}: {str(e)[:160]}"])
                    delay = float(wcfg["loop_blocked_retry_s"])
                passes += 1
                after = clock()
                if need_full:
                    last_full = after
                retry_at = (after + delay) if delay is not None else None
                continue
            until_full = max(0.0, full_s - (now - last_full))
            until_retry = max(0.0, retry_at - now) if retry_at is not None else until_full
            sleep_fn(min(poll_s, until_full, until_retry))
    except KeyboardInterrupt:
        pass
    finally:
        if prev_term is not None:
            signal.signal(signal.SIGTERM, prev_term)
    return 0


def main(argv=None, cfg=None) -> int:
    cfg = cfg or cfgmod.load()
    p = argparse.ArgumentParser(prog="factory watch", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--loop", action="store_true",
                   help="stay running: watch .bus_wake for fast mail/board passes, plus a full pass every watch.loop_full_s")
    a = p.parse_args(argv)
    cfg.home.mkdir(parents=True, exist_ok=True)
    if a.loop:
        return watch_loop(cfg, dry_run=a.dry_run)
    if a.dry_run:
        for line in Watcher(cfg, dry_run=True).run():
            print(line, flush=True)
        return 0
    with _watch_lock(cfg, blocking=False) as got:
        if not got:
            return 0
        for line in Watcher(cfg, dry_run=False).run():
            print(line, flush=True)
    return 0
