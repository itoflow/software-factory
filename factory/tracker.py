"""The tracker: one row per thing someone owes, with a time to look at it again.

Every open row has a next check time, so nothing sits unseen. The Router runs
'due' every scan and 'quiet' once a day. Rows the owner must answer carry a
tier (1 answer now, 2 next, 3 later, 4 waiting) and show in 'attention'.

  factory track add ID --title T [--owner X] [--waits-on W] [--next +4h] [--tier 1 --ask .. --pick ..]
  factory track set ID field=value ... [--note TEXT]
  factory track heard ID TEXT [--next +4h]      progress; moves the row's clock (a parked row keeps its date)
  factory track checked ID [--note TEXT]        looked, nothing moved
  factory track done ID TEXT | drop ID TEXT
  factory track answer ID TEXT                  record the owner's own answer
  factory track due | quiet [--hours 24] | doctor | list [--all] [--owner X] | show ID
  factory track render [--out PATH]             write TRACKER.md
  factory track batch                           commands on stdin, one transaction

Write commands need --who NAME or FACTORY_WHO. Times are UTC.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import io
import os
import re
import shlex
import shutil
import sqlite3
import sys
import textwrap
from pathlib import Path

from . import config as cfgmod
from . import ideagate
from .timeutil import age, fmt, now, parse_ts, parse_when

FIELDS = (
    "title", "kind", "state", "owner", "waits_on", "link", "due_utc", "next_check_utc",
    "last_heard_utc", "last_checked_utc", "flag", "tier", "ask", "pick", "rank",
    "answer", "answered_utc", "notes",
)
ALIASES = {"next": "next_check_utc", "due": "due_utc"}
OPEN = ("open", "waiting", "parked")
STATES = OPEN + ("done", "dropped")
KINDS = ("build", "run", "ask", "decision", "gate", "watch", "cleanup", "handover", "objective", "review", "promise")
TIME_FIELDS = ("due_utc", "next_check_utc", "last_heard_utc", "last_checked_utc", "answered_utc")
TIERS = {1: "ANSWER NOW", 2: "NEXT", 3: "LATER", 4: "WAITING, NOTHING TO DO NOW"}
WRITES = frozenset({"add", "set", "heard", "checked", "done", "drop", "answer"})

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
  id TEXT PRIMARY KEY, title TEXT NOT NULL, kind TEXT, state TEXT NOT NULL DEFAULT 'open',
  owner TEXT, waits_on TEXT, link TEXT, due_utc TEXT, next_check_utc TEXT NOT NULL,
  last_heard_utc TEXT, last_checked_utc TEXT, flag TEXT, tier INTEGER NOT NULL DEFAULT 0,
  ask TEXT, pick TEXT, rank INTEGER, answer TEXT, answered_utc TEXT, notes TEXT,
  created_utc TEXT NOT NULL, updated_utc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (
  n INTEGER PRIMARY KEY AUTOINCREMENT, item_id TEXT NOT NULL, at_utc TEXT NOT NULL,
  who TEXT, text TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_events_item ON events(item_id, n);
CREATE TABLE IF NOT EXISTS pauses (
  n INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, since_utc TEXT NOT NULL, stops TEXT NOT NULL,
  ends TEXT NOT NULL, by_utc TEXT NOT NULL, ended_utc TEXT);
"""
PAUSE_REF = re.compile(r"\bpause:([\w-]+)")   # a row's waits_on naming a recorded pause


class TrackerError(Exception):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.message, self.code = message, code


def connect(db_path) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    con = sqlite3.connect(str(db_path), timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    return con


def log(con, item_id: str, who: str, text: str) -> None:
    con.execute("INSERT INTO events(item_id, at_utc, who, text) VALUES (?,?,?,?)",
                (item_id, fmt(now()), who, text))


def get(con, item_id: str):
    row = con.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
    if row is None:
        raise TrackerError(f"no row {item_id!r}")
    return row


def find(con, item_id: str):
    return con.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()


def check_value(field: str, value):
    field = ALIASES.get(field, field)
    if field not in FIELDS:
        raise TrackerError(f"unknown field {field!r}; fields: {', '.join(FIELDS)}", 2)
    if value is None:
        return field, None
    value = str(value)
    if field in TIME_FIELDS:
        try:
            return field, parse_when(value)
        except ValueError as e:
            raise TrackerError(str(e), 2) from None
    if field == "state" and value not in STATES:
        raise TrackerError(f"state must be one of {', '.join(STATES)}", 2)
    if field == "kind" and value not in KINDS:
        raise TrackerError(f"kind must be one of {', '.join(KINDS)}", 2)
    if field in ("tier", "rank"):
        if value == "" and field == "rank":
            return field, None
        try:
            n = int(value)
        except ValueError:
            raise TrackerError(f"{field} must be a whole number", 2) from None
        if field == "tier" and n not in (0, 1, 2, 3, 4):
            raise TrackerError("tier: 0 not the owner's, 1 answer now, 2 next, 3 later, 4 waiting", 2)
        return field, n
    return field, value or None


def check_parked(con, state: str, waits_on: str | None, next_check: str | None, max_days: int | None) -> None:
    """With pauses.enforce on, a parked row says what ends the pause and has a date ahead, and a waiting or parked row
    names only pauses that are on. max_days None: no check."""
    if max_days is None or state not in ("waiting", "parked"):
        return
    for name in PAUSE_REF.findall(waits_on or ""):
        if not con.execute("SELECT 1 FROM pauses WHERE name=? AND ended_utc IS NULL", (name,)).fetchone():
            raise TrackerError(f"no pause {name!r} is on, so nothing would open this row. Start that pause first, "
                               "or say in waits_on what this row waits for.", 2)
    if state != "parked":
        return
    t = now()
    if (waits_on or "").strip() and next_check and t < parse_ts(next_check) <= t + dt.timedelta(days=max_days):
        return
    raise TrackerError(f'a parked row says what ends the pause and when to look again: waits_on="what has to happen" '
                       f"next=<a date ahead, at most {max_days} days>. Nothing to wait for? Leave it open, or drop it.", 2)


def park_days(cfg) -> int | None:
    return cfg["pauses"]["max_days"] if cfg["pauses"]["enforce"] else None


def idea_dir(cfg) -> Path | None:
    return cfg.path("ideas") if cfg["ideas"]["enforce"] else None


def check_objective(item_id: str, ideas: Path | None) -> None:
    """With ideas.enforce on, a row becomes an objective only when its idea page lets work start. ideas None: no check."""
    if ideas is None:
        return
    why = ideagate.check(ideas / f"{item_id}.md")
    if why:
        raise TrackerError(f"{item_id} cannot be an objective yet: {why}.", 2)


def add(con, item_id: str, who: str, title: str, *, max_park_days: int | None = None, ideas: Path | None = None,
        **fields) -> None:
    if find(con, item_id):
        raise TrackerError(f"{item_id} exists; use set")
    t = fmt(now())
    vals = {"title": title, "kind": "build", "state": "open", "tier": 0}
    for k, v in fields.items():
        if v is not None:
            f, val = check_value(k, v)
            vals[f] = val
    # Before the default below: a parked row's date has to be chosen.
    check_parked(con, vals["state"], vals.get("waits_on"), vals.get("next_check_utc"), max_park_days)
    if vals["kind"] == "objective":
        check_objective(item_id, ideas)
    vals.setdefault("next_check_utc", fmt(now() + dt.timedelta(hours=24)))
    vals.setdefault("last_heard_utc", t)
    cols = ["id", *vals, "created_utc", "updated_utc"]
    con.execute(f"INSERT INTO items({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                [item_id, *vals.values(), t, t])
    log(con, item_id, who, f"added: {title}")


def set_fields(con, item_id: str, who: str, changes: dict, note: str | None = None, max_park_days: int | None = None,
               ideas: Path | None = None) -> str:
    row = get(con, item_id)
    clean = dict(check_value(k, v) for k, v in changes.items())
    if clean.get("kind") == "objective" and row["kind"] != "objective":
        check_objective(item_id, ideas)
    if clean.keys() & {"state", "waits_on", "next_check_utc"}:   # other edits of an old parked row pass
        after = {**dict(row), **clean}
        check_parked(con, after["state"], after["waits_on"], after["next_check_utc"], max_park_days)
    if clean:
        sets = ", ".join(f"{f}=?" for f in clean)
        con.execute(f"UPDATE items SET {sets}, updated_utc=? WHERE id=?", [*clean.values(), fmt(now()), item_id])
    text = "; ".join(f"{f}={v}" for f, v in clean.items())
    if note:
        text = f"{text} | {note}" if text else note
    log(con, item_id, who, text or "touched")
    return text


def heard(con, item_id: str, who: str, text: str, next_check: str | None = None, max_park_days: int | None = None) -> str:
    row = get(con, item_id)
    t = fmt(now())
    nxt = parse_when(next_check) if next_check else row["next_check_utc"]
    # A note moves a past check a day on. A parked row's date ends its pause, so only a new date moves it.
    if not next_check and row["state"] != "parked" and nxt and nxt <= t:
        nxt = fmt(now() + dt.timedelta(hours=24))
    if next_check:
        check_parked(con, row["state"], row["waits_on"], nxt, max_park_days)
    con.execute("UPDATE items SET last_heard_utc=?, next_check_utc=?, updated_utc=? WHERE id=?", (t, nxt, t, item_id))
    log(con, item_id, who, text)
    return nxt


def checked(con, item_id: str, who: str, note: str | None = None) -> None:
    get(con, item_id)
    con.execute("UPDATE items SET last_checked_utc=? WHERE id=?", (fmt(now()), item_id))
    log(con, item_id, who, f"checked: {note}" if note else "checked")


def close(con, item_id: str, who: str, state: str, text: str) -> None:
    get(con, item_id)
    if not text:
        raise TrackerError(f"{state} needs a reason", 2)
    t = fmt(now())
    con.execute("UPDATE items SET state=?, flag=NULL, tier=0, last_heard_utc=?, updated_utc=? WHERE id=?", (state, t, t, item_id))
    log(con, item_id, who, f"{state}: {text}")


def answer(con, item_id: str, who: str, text: str) -> None:
    get(con, item_id)
    t = fmt(now())
    con.execute("UPDATE items SET answer=?, answered_utc=?, tier=0, last_heard_utc=?, updated_utc=? WHERE id=?",
                (text, t, t, t, item_id))
    log(con, item_id, who, f"owner answered: {text}")


def ensure_open(con, item_id: str, who: str, title: str, note: str | None = None, **fields) -> str:
    """Open a row, or reopen a closed one. Used by watchers. Returns opened, reopened or kept."""
    row = find(con, item_id)
    if row is None:
        add(con, item_id, who, title, **fields)
        result = "opened"
    elif row["state"] not in OPEN:
        set_fields(con, item_id, who, {"state": "open", "title": title, **fields})
        result = "reopened"
    else:
        result = "kept"
    if note:
        heard(con, item_id, who, note, next_check=fields.get("next_check_utc") or fields.get("next"))
    return result


def ensure_closed(con, item_id: str, who: str, text: str) -> bool:
    row = find(con, item_id)
    if row is not None and row["state"] in OPEN:
        close(con, item_id, who, "done", text)
        return True
    return False


def open_rows(con, where: str = "1=1", args=()):
    return con.execute(
        f"SELECT * FROM items WHERE state IN ('open','waiting','parked') AND {where} "
        "ORDER BY COALESCE(due_utc, next_check_utc), id", args).fetchall()


def due_rows(con):
    t = fmt(now())
    return open_rows(con, "(next_check_utc <= ? OR (due_utc IS NOT NULL AND due_utc <= ?))", (t, t))


def quiet_rows(con, hours: int):
    cut = fmt(now() - dt.timedelta(hours=hours))
    return open_rows(con, "COALESCE(last_heard_utc, created_utc) <= ?", (cut,))


def line(r) -> str:
    tail = []
    for word, f in (("owner", "owner"), ("waits on", "waits_on"), ("due", "due_utc")):
        if r[f]:
            tail.append(f"{word} {r[f]}")
    tail += [f"check {r['next_check_utc']}", f"heard {r['last_heard_utc'] or '-'}"]
    if r["tier"]:
        tail.append(f"tier {r['tier']}")
    if r["flag"]:
        tail.append(f"FLAG {r['flag']}")
    return f"[{r['id']}] {r['title']} — " + "; ".join(tail)


def doctor(con, known_owners: set[str], stall_hours: int) -> list[str]:
    rows = open_rows(con)
    out = []
    unknown = [r for r in rows if not r["owner"] or r["owner"] not in known_owners]
    out.append(f"DOCTOR: {len(rows)} open rows, {len(unknown)} with an unknown owner")
    for r in unknown:
        out.append(f"  owner? [{r['id']}] owner={r['owner'] or '(none)'} — {r['title']}")
    cut = now() - dt.timedelta(hours=stall_hours)
    stalled = [r for r in rows if parse_ts(r["last_heard_utc"] or r["created_utc"]) < cut]
    out.append(f"No move for more than {stall_hours} h: {len(stalled)}")
    for r in stalled:
        out.append(f"  stalled [{r['id']}] last moved {age(r['last_heard_utc'] or r['created_utc'])} ago, owner {r['owner'] or '-'} — {r['title']}")
    return out


def md_table(rows) -> list[str]:
    if not rows:
        return ["None.", ""]
    out = ["| ID | Item | Owner | Waits on | Next check | Last heard | Flag |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        cells = [r["id"], r["title"], r["owner"], r["waits_on"], r["next_check_utc"], r["last_heard_utc"], r["flag"]]
        out.append("| " + " | ".join((c or "").replace("|", "/") for c in cells) + " |")
    return out + [""]


def render(con, owner_label: str = "owner") -> str:
    since = fmt(now() - dt.timedelta(hours=24))
    closed = con.execute("SELECT * FROM items WHERE state IN ('done','dropped') AND updated_utc >= ? "
                         "ORDER BY updated_utc DESC", (since,)).fetchall()
    allopen, due = open_rows(con), due_rows(con)
    return "\n".join([
        "# Tracker", "",
        f"Generated {fmt(now())} by 'factory track render'. Don't edit by hand.",
        f"Open rows: {len(allopen)}. Due now: {len(due)}.", "",
        "## Due now", "", *md_table(due),
        f"## Waiting on the {owner_label}", "", *md_table(open_rows(con, "tier > 0")),
        "## Quiet for 24 h or more", "", *md_table(quiet_rows(con, 24)),
        "## All open rows", "", *md_table(allopen),
        "## Closed in the last 24 h", "", *md_table(closed),
    ])


def attention(con, cfg, color: bool = False, width: int | None = None, show_answered: bool = False) -> str:
    """The owner's one list: what needs an answer, ranked, plus long-term objectives."""
    width = width or min(shutil.get_terminal_size((100, 40)).columns, 110)
    paint = (lambda c: (lambda x: f"\033[{c}m{x}\033[0m")) if color else (lambda c: (lambda x: x))
    bold, yellow, dim, cyan = paint("1"), paint("1;33"), paint("2"), paint("36")
    n = now()
    label_owner = cfg["owner"]["name"]
    clock = f"{n:%H:%M}Z"
    off = int(cfg["owner"].get("utc_offset_minutes") or 0)
    if off:
        clock += f" / {n + dt.timedelta(minutes=off):%H:%M} local"
    out = [bold(f"What needs the {label_owner}") + dim(f"   {clock}. The Router keeps this current.")]
    stamp = cfg.path(".last_full_scan")
    try:
        t0 = parse_ts(stamp.read_text().strip())
        h = (n - t0).total_seconds() / 3600
        msg = f"   Router's last full scan: {t0:%H:%M}Z ({h:.1f} h ago)"
        out.append(yellow(msg + ". STALE: this view may be out of date.") if h > cfg["router"]["scan_stale_hours"] else dim(msg))
    except (OSError, ValueError):
        out.append(yellow("   Router's last full scan: none recorded. This view may be out of date."))
    out.append("")
    rows = con.execute("SELECT * FROM items WHERE state IN ('open','waiting','parked') AND tier > 0 "
                       "AND COALESCE(kind,'') != 'objective' ORDER BY tier, COALESCE(rank, 50), created_utc").fetchall()
    goals = open_rows(con, "kind = 'objective'")

    words = int(cfg["tracker"].get("ask_words") or 60)

    def capped(r, text, n=None):
        # Readable on a phone: a long ask shows its first words and where the rest is.
        w = (text or "").split()
        n = n or words
        return text if len(w) <= n else " ".join(w[:n]) + f" ... detail: factory track show {r['id']}"

    def label(r):
        return capped(r, r["ask"] or r["title"])

    def wrap(text, w):
        return textwrap.wrap(text, max(20, w)) or [""]

    def emit_goals():
        if not goals:
            return
        out.append(bold(f"LONG-TERM OBJECTIVES ({len(goals)})"))
        for r in goals:
            moved = r["last_heard_utc"] or r["created_utc"]
            stale = (n - parse_ts(moved)) > dt.timedelta(hours=cfg["tracker"]["stall_hours"])
            tail = f"  [last moved {age(moved)} ago]"
            body = wrap(label(r), width - 4 - len(tail))
            for i, part in enumerate(body):
                end = (yellow if stale else dim)(tail) if i == len(body) - 1 else ""
                out.append(("  * " if i == 0 else "    ") + part + end)
            for word, f in (("Owner", "owner"), ("Now", "waits_on"), ("Next", "pick")):
                if r[f]:
                    out.extend("    " + cyan(p) for p in wrap(f"{word}: {capped(r, r[f], words * 2 // 3)}", width - 4))
        out.append("")

    k, shown_goals = 0, False
    for tier, head in TIERS.items():
        if tier > 1 and not shown_goals:
            emit_goals()
            shown_goals = True
        group = [r for r in rows if r["tier"] == tier]
        if not group:
            continue
        out.append((yellow if tier == 1 else bold)(f"{head} ({len(group)})"))
        for r in group:
            if tier == 4:
                first, pad, tail = "  - ", "    ", ""
            else:
                k += 1
                first, pad, tail = f"{k:>3}. ", "     ", f"  [open {age(r['created_utc'])}]"
            body = wrap(label(r), width - len(pad) - len(tail))
            for i, part in enumerate(body):
                out.append((first if i == 0 else pad) + part + (dim(tail) if i == len(body) - 1 else ""))
            if r["pick"]:
                word = "Why" if tier == 4 else "Pick"
                out.extend(pad + cyan(p) for p in wrap(f"{word}: {capped(r, r['pick'], words * 2 // 3)}", width - len(pad)))
        out.append("")
    if not shown_goals:
        emit_goals()
    if not rows:
        out += [f"Nothing waits on the {label_owner}.", ""]
    if show_answered:
        done = con.execute("SELECT * FROM items WHERE answered_utc >= ? ORDER BY answered_utc DESC",
                           (fmt(n - dt.timedelta(hours=24)),)).fetchall()
        if done:
            out.append(bold(f"ANSWERED IN THE LAST 24 H ({len(done)})"))
            for r in done:
                out.extend("  + " + dim(p) for p in wrap(f"{r['answered_utc'][11:16]}Z {label(r)} -> {r['answer']}", width - 4))
            out.append("")
    out.append(dim("Answer in the Router's chat. Refreshes every 30 s with --watch."))
    return "\n".join(out)


# ---------------------------------------------------------------- CLI

def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--who", default=argparse.SUPPRESS, help="who writes (or FACTORY_WHO)")
    p = argparse.ArgumentParser(prog="factory track", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter, parents=[common])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("add", parents=[common])
    s.add_argument("id")
    s.add_argument("--title", required=True)
    for f in ("kind", "state", "owner", "waits-on", "link", "due", "next", "flag", "ask", "pick", "rank", "notes"):
        s.add_argument(f"--{f}", dest=f.replace("-", "_"))
    s.add_argument("--tier", type=int, default=0)
    s = sub.add_parser("set", parents=[common]); s.add_argument("id"); s.add_argument("pairs", nargs="*"); s.add_argument("--note")
    s = sub.add_parser("heard", parents=[common]); s.add_argument("id"); s.add_argument("text"); s.add_argument("--next")
    s = sub.add_parser("checked", parents=[common]); s.add_argument("id"); s.add_argument("--note")
    for name in ("done", "drop"):
        s = sub.add_parser(name, parents=[common]); s.add_argument("id"); s.add_argument("text", nargs="?"); s.add_argument("--note")
    s = sub.add_parser("answer", parents=[common]); s.add_argument("id"); s.add_argument("text")
    sub.add_parser("due", parents=[common])
    s = sub.add_parser("quiet", parents=[common]); s.add_argument("--hours", type=int)
    s = sub.add_parser("doctor", parents=[common]); s.add_argument("--hours", type=int)
    s = sub.add_parser("show", parents=[common]); s.add_argument("id")
    s = sub.add_parser("list", parents=[common]); s.add_argument("--all", action="store_true"); s.add_argument("--owner")
    s = sub.add_parser("render", parents=[common]); s.add_argument("--out")
    sub.add_parser("batch", parents=[common])
    return p


def _who(a, fallback: str | None = None) -> str | None:
    who = (getattr(a, "who", None) or fallback or os.environ.get("FACTORY_WHO") or "").strip()
    if not who and a.cmd in WRITES:
        raise TrackerError(f"'{a.cmd}' writes, so it needs --who NAME or FACTORY_WHO=NAME", 2)
    return who or None


def dispatch(a, con, cfg) -> None:
    c = a.cmd
    if c == "add":
        fields = {k: getattr(a, k) for k in ("kind", "state", "owner", "waits_on", "link", "flag", "ask", "pick", "rank", "notes")}
        fields.update(due_utc=a.due, next_check_utc=a.next, tier=a.tier)
        add(con, a.id, a.who, a.title, max_park_days=park_days(cfg), ideas=idea_dir(cfg), **fields)
        print(f"added {a.id}")
    elif c == "set":
        pairs = {}
        for pair in a.pairs:
            if "=" not in pair:
                raise TrackerError(f"expected field=value, got {pair!r}", 2)
            k, v = pair.split("=", 1)
            pairs[k] = v
        print(f"set {a.id}: {set_fields(con, a.id, a.who, pairs, a.note, park_days(cfg), idea_dir(cfg))}")
    elif c == "heard":
        print(f"heard {a.id}; next check {heard(con, a.id, a.who, a.text, a.next, park_days(cfg))}")
    elif c == "checked":
        checked(con, a.id, a.who, a.note)
        print(f"checked {a.id}")
    elif c in ("done", "drop"):
        text = " | ".join(x for x in (a.text, a.note) if x)
        close(con, a.id, a.who, "done" if c == "done" else "dropped", text)
        print(f"{'done' if c == 'done' else 'dropped'} {a.id}")
    elif c == "answer":
        answer(con, a.id, a.who, a.text)
        print(f"answered {a.id}")
    elif c == "due":
        rows = due_rows(con)
        print(f"{len(rows)} due at {fmt(now())}")
        print("\n".join(line(r) for r in rows))
    elif c == "quiet":
        hours = a.hours or cfg["tracker"]["quiet_hours"]
        rows = quiet_rows(con, hours)
        print(f"{len(rows)} open rows with nothing heard for {hours} h")
        print("\n".join(line(r) for r in rows))
    elif c == "doctor":
        from .threads import load_threads
        known = {t.name for t in load_threads(cfg.threads_file)} | {cfg["router"]["name"], cfg["owner"]["name"]}
        print("\n".join(doctor(con, known, a.hours or cfg["tracker"]["stall_hours"])))
    elif c == "show":
        r = get(con, a.id)
        for k in r.keys():
            if r[k] not in (None, ""):
                print(f"{k}: {r[k]}")
        print("events:")
        for e in con.execute("SELECT at_utc, who, text FROM events WHERE item_id=? ORDER BY n", (a.id,)):
            print(f"  {e['at_utc']} {e['who'] or '-'}: {e['text']}")
    elif c == "list":
        if a.all:
            rows = con.execute("SELECT * FROM items ORDER BY state, id").fetchall()
        elif a.owner:
            rows = open_rows(con, "owner = ?", (a.owner,))
        else:
            rows = open_rows(con)
        for r in rows:
            print(f"{r['state']:8} {line(r)}")
    elif c == "render":
        out = a.out or str(cfg.path("TRACKER.md"))
        with open(out, "w") as fh:
            fh.write(render(con, cfg["owner"]["name"]))
        print(f"wrote {out}")


def run_batch(a, con, cfg, parser) -> None:
    batch_who = getattr(a, "who", None)
    con.isolation_level = None
    buf, done_n, cur = io.StringIO(), 0, ""
    try:
        lines = sys.stdin.readlines()   # all of it first: nobody else can write while this holds the lock
        con.execute("BEGIN IMMEDIATE")
        with contextlib.redirect_stdout(buf):
            for raw in lines:
                cur = raw.strip()
                if not cur or cur.startswith("#"):
                    continue
                sub = parser.parse_args(shlex.split(cur))
                if sub.cmd == "batch":
                    raise TrackerError("nested batch is not allowed", 2)
                sub.who = _who(sub, batch_who)
                dispatch(sub, con, cfg)
                done_n += 1
        con.execute("COMMIT")
    except BaseException as exc:
        if con.in_transaction:
            con.execute("ROLLBACK")
        msg = exc.message if isinstance(exc, TrackerError) else str(exc)
        raise TrackerError(f"batch failed at ({cur}); rolled back {done_n} command(s): {msg}",
                           getattr(exc, "code", 1) or 2) from None
    sys.stdout.write(buf.getvalue())


def main(argv=None, cfg=None) -> int:
    cfg = cfg or cfgmod.load()
    parser = build_parser()
    a = parser.parse_args(argv)
    try:
        con = connect(cfg.db)
        if a.cmd == "batch":
            run_batch(a, con, cfg, parser)
        else:
            a.who = _who(a)
            with con:
                if a.cmd in WRITES:
                    con.execute("BEGIN IMMEDIATE")   # what a write checks, such as a pause being on, holds until it is saved
                dispatch(a, con, cfg)
    except TrackerError as exc:
        print(exc.message, file=sys.stderr)
        return exc.code
    return 0
