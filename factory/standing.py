"""Standing work that stopped: the day of its last real result, read from where the result is kept. No model call.

Work with no end date (a post every two weeks, a daily read of real sessions) stops in silence: no row falls due, and a
report that says it goes on is taken for a result. Each [[standing]] entry in factory.toml names a read-only command that
prints the day of the last result, and how many days may pass without a new one. Past that the owner gets one bus line a
UTC day until there is a new result, not until someone answers. An answer changes nothing; a result does.

The newest YYYY-MM-DD the command prints counts. A command that fails, prints no date or prints one still to come is a
fault of its own and is told the same way, never read as "fine". End a pipe with a command that prints nothing when it
is given nothing: the shell reports only the last command's failure.

  factory standing [--dry-run]

  [[standing]]
  name = "blog"
  owner = "writer"
  what = "a post published"
  days = 14
  command = "git -C ~/src/site log -1 --format=%cs origin/main -- posts"
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import signal
import subprocess

from . import bus
from . import config as cfgmod
from .timeutil import fmt, now

WHO = "standing"
TIMEOUT_S = 60


def newest_day(text: str) -> dt.date | None:
    days = []
    for found in re.findall(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)", text):
        try:
            days.append(dt.date.fromisoformat(found))
        except ValueError:   # 2026-13-40 is no day
            pass
    return max(days, default=None)


def run(command: str) -> subprocess.CompletedProcess:
    """Run it in a group of its own, so that a time limit ends every part of a pipe and not only the shell."""
    p = subprocess.Popen(command, shell=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         text=True, errors="replace", start_new_session=True)
    try:
        out, _ = p.communicate(timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        raise
    return subprocess.CompletedProcess(command, p.returncode, out)


def problem(w: dict, today: dt.date) -> str | None:
    """Why this work counts as stopped, or None while its last result is recent enough. It never repeats what the command
    printed: that can hold anything."""
    if not w.get("command") or not isinstance(w.get("days"), int):
        return "its [[standing]] entry needs a command and a whole number of days"
    try:
        r = run(w["command"])
    except subprocess.TimeoutExpired:
        return f"its last result could not be read: the command ran over {TIMEOUT_S} s"
    if r.returncode:
        return f"its last result could not be read: the command ended with {r.returncode}"
    last = newest_day(r.stdout)
    if not last:
        return "its last result could not be read: the command printed no date"
    age = (today - last).days
    if age < -1:   # a command may print local days, one ahead of UTC at most
        return f"its last result could not be read: {last} is still to come"
    return f"last on {last}, {age} days ago; its limit is {w['days']}" if age > w["days"] else None


def check(cfg, dry: bool = False, at: dt.datetime | None = None) -> list[str]:
    t = at or now()
    work = cfg.get("standing") or []
    if not work:
        return ["standing work: none listed"]
    con = bus.connect(cfg.db)
    try:
        sent_today = [r[0] for r in con.execute("SELECT text FROM messages WHERE sender=? AND at_utc >= ?", (WHO, fmt(t)[:10]))]
    finally:
        con.close()
    router = cfg["router"]["name"]
    out, stopped = [], 0
    for w in work:
        why = problem(w, t.date())
        if not why:
            continue
        stopped += 1
        name, owner = w.get("name") or "(no name)", w.get("owner") or router
        out.append(f"   STOPPED {name} ({owner}): {why}")
        tag = f"[standing:{name}]"
        if any(tag in text for text in sent_today):
            continue
        to, lead = owner, ""
        try:
            bus.check_recipient(cfg, owner)
        except bus.BusError:
            to, lead = router, f"(for {owner}, who has no mailbox) "
        what = f" ({w['what']})" if w.get("what") else ""
        if not dry:
            bus.send(cfg.db, to, f"{lead}{tag} standing work of yours has stopped{what}: {why}. Start it again, or tell {router} "
                     "what stands in its way. This comes daily until there is a new result.", WHO, at=t)
        out.append(f"   {'WOULD TELL' if dry else 'TOLD'} {to}")
    return [f"standing work: {len(work)} listed, {stopped} stopped", *out]


def main(argv=None, cfg=None) -> int:
    cfg = cfg or cfgmod.load()
    p = argparse.ArgumentParser(prog="factory standing", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dry-run", action="store_true", help="print what would be sent; send nothing")
    a = p.parse_args(argv)
    print("\n".join(check(cfg, a.dry_run)))
    return 0
