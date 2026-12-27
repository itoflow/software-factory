"""Standing work that stopped: the day of its last real result, read from where the result is kept. No model call.

Work with no end date (a post every two weeks, a daily read of real sessions) stops in silence: no row falls due, and a
report that says it goes on is taken for a result. Each [[standing]] entry in factory.toml names a read-only command that
prints the day of the last result, and how many days may pass without a new one. Past that the owner gets one bus line a
UTC day until there is a new result, not until someone answers. An answer changes nothing; a result does.

The newest YYYY-MM-DD the command prints counts, up to one day ahead of UTC (local days). A command that fails, prints no
date or prints a later one is a fault of its own and is told the same way, never read as "fine". Ask where the result
itself is kept: a clone nobody fetches shows old results for ever. End a pipe with a command that prints nothing when it
is given nothing: the shell reports only the last command's failure.

  factory standing [--dry-run]

examples/factory.example.toml has an entry to copy.
"""
from __future__ import annotations

import argparse
import contextlib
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
        with contextlib.suppress(OSError):   # it may be gone already
            os.killpg(p.pid, signal.SIGKILL)
        with contextlib.suppress(subprocess.TimeoutExpired):   # a child that left the group can keep the pipe open
            p.communicate(timeout=5)
        raise
    return subprocess.CompletedProcess(command, p.returncode, out)


def problem(w: dict, today: dt.date) -> str | None:
    """Why this work counts as stopped, or None while its last result is recent enough. It never repeats what the command
    printed: that can hold anything."""
    if not isinstance(w.get("command"), str) or not w["command"] or not isinstance(w.get("days"), int):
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


def tell(cfg, to: str, tag: str, text: str, t: dt.datetime, dry: bool) -> bool:
    """Send it unless today's line for this work went out. Both under one write lock, so two checks at once send one."""
    con = bus.connect(cfg.db)
    try:
        with con:
            con.execute("BEGIN IMMEDIATE")
            if con.execute("SELECT 1 FROM messages WHERE sender=? AND at_utc >= ? AND instr(text, ?)", (WHO, fmt(t)[:10], tag)).fetchone():
                return False
            if not dry:
                bus.post(con, to, text, WHO, max_chars=cfg["bus"]["max_chars"], at=t)
            return True
    finally:
        con.close()


def check(cfg, dry: bool = False, at: dt.datetime | None = None) -> list[str]:
    t = at or now()
    work = cfg.get("standing") or []
    if not work:
        return ["standing work: none listed"]
    router = cfg["router"]["name"]
    out, stopped = [], 0
    for w in work:
        why = problem(w, t.date())
        if not why:
            continue
        stopped += 1
        name, owner = w.get("name") or "(no name)", w.get("owner") or router
        out.append(f"   STOPPED {name} ({owner}): {why}")
        to, lead = owner, ""
        try:
            bus.check_recipient(cfg, owner)
        except bus.BusError:
            to, lead = router, f"(for {owner}, who has no mailbox) "
        what = f" ({w['what']})" if w.get("what") else ""
        tag = f"[standing:{name}]"
        text = (f"{lead}{tag} standing work of yours has stopped{what}: {why}. Start it again, or tell {router} "
                "what stands in its way. This comes daily until there is a new result.")
        if tell(cfg, to, tag, text, t, dry):
            out.append(f"   {'WOULD TELL' if dry else 'TOLD'} {to}")
    return [f"standing work: {len(work)} listed, {stopped} stopped", *out]


def main(argv=None, cfg=None) -> int:
    cfg = cfg or cfgmod.load()
    p = argparse.ArgumentParser(prog="factory standing", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dry-run", action="store_true", help="print what would be sent; send nothing")
    a = p.parse_args(argv)
    print("\n".join(check(cfg, a.dry_run)))
    return 0
