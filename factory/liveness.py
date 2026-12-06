"""Watch liveness: an overnight watch script that stops is noticed. No model call.

A thread that leaves a script watching something overnight (a loss limit, a retry, a
scheduled read) has no way to know the script died: a reboot or a crash stops it in
silence. Each [[watches]] entry in factory.toml names the script's log and a piece of
its command line. Each pass flags a watch when:

  - its log has not been written for quiet_min minutes (default 45; 0 means the watch
    writes on a schedule, so only the process is judged), or
  - no running process has 'match' in its command line,

unless the log holds a line matching 'done' (it finished on purpose). The owner gets
one bus line per UTC day per watch, and the list is printed for the Router. An entry
past its 'until' time (UTC) is ignored.

  factory liveness [--dry-run]

  [[watches]]
  name = "nightly-limit"
  owner = "alpha"
  log = "~/.factory/logs/nightly-limit.log"
  match = "nightly_limit_watch.py"
  until = "2026-01-02T09:00Z"     # optional
  quiet_min = 45                  # optional
  done = "FINISHED|GAVE UP"       # optional
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import subprocess

from . import bus
from . import config as cfgmod
from .timeutil import fmt, now

WHO = "liveness"


def marker(name: str) -> str:
    return f"[liveness:{name}]"


def commands() -> list[str]:
    r = subprocess.run(["ps", "-axo", "command"], capture_output=True, text=True, timeout=30)
    return r.stdout.splitlines()[1:]


def problems(w: dict, t: dt.datetime, cmds: list[str]) -> list[str]:
    log = os.path.expanduser(w["log"])
    if w.get("done"):
        try:
            with open(log, errors="replace") as fh:
                if re.search(w["done"], fh.read()[-20000:]):
                    return []
        except OSError:
            pass
    out = []
    quiet = int(w.get("quiet_min", 45))
    if quiet:
        try:
            age = (t.timestamp() - os.path.getmtime(log)) / 60
            if age > quiet:
                out.append(f"log not written for {age:.0f} min")
        except OSError:
            out.append("log missing")
    if w.get("match") and not any(w["match"] in c for c in cmds):
        out.append("process gone (a reboot or crash stops it)")
    return out


def check(cfg, dry: bool = False, at: dt.datetime | None = None, cmds: list[str] | None = None) -> list[str]:
    t = at or now()
    stamp = fmt(t)
    watches = [w for w in cfg.get("watches") or [] if not w.get("until") or w["until"] > stamp]
    if not watches:
        return ["watches: none listed"]
    cmds = commands() if cmds is None else cmds
    mcon = bus.connect(cfg.db)
    sent_today = {r[0] for r in mcon.execute("SELECT text FROM messages WHERE sender=? AND at_utc >= ?", (WHO, stamp[:10]))}
    mcon.close()
    out, down = [], 0
    for w in watches:
        probs = problems(w, t, cmds)
        if not probs:
            continue
        down += 1
        owner = w.get("owner") or cfg["router"]["name"]
        out.append(f"   DOWN {w['name']} ({owner}): {'; '.join(probs)}")
        tag = marker(w["name"])
        if any(x.startswith(tag) for x in sent_today):
            continue
        text = (f"{tag} your watch {w['name']}: {'; '.join(probs)}. Log {w['log']}. Restart it, or say it is "
                "finished and remove its [[watches]] entry.")
        if not dry:
            bus.send(cfg.db, owner, text, WHO)
        out.append(f"   {'WOULD TELL' if dry else 'TOLD'} {owner}")
    return [f"watches: {len(watches)} listed, {down} down"] + out


def main(argv=None, cfg=None) -> int:
    cfg = cfg or cfgmod.load()
    p = argparse.ArgumentParser(prog="factory liveness", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dry-run", action="store_true", help="print what would be sent; send nothing")
    a = p.parse_args(argv)
    print("\n".join(check(cfg, a.dry_run)))
    return 0
