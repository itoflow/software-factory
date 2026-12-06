"""Lane check: every open objective keeps moving on its own mandate. No model call.

An objective (a row of kind 'objective') belongs to one thread. A thread busy with other
work can let its objective sit for days while every other check stays green. Each pass:

  - for every open objective, the hours since its OWNER last reported on it: a
    'track heard' line, or a 'track set' with a note. Someone else's edits, bare field
    changes, 'checked' and bus mail do not count;
  - silent longer than lanes.weekday_hours (lanes.weekend_hours on Saturday and Sunday,
    UTC): one bus line per UTC day to the owner, asking what moved on the objective
    itself and what is next; the list is printed for the Router;
  - an objective in state 'waiting' (held by an outside blocker) is listed, not nudged.

  factory lanes [--dry-run]

Run it from the Router's hourly scan; 'factory sweep' does. Safe to run often: the
once-a-day marker lives in the message text.
"""
from __future__ import annotations

import argparse
import datetime as dt
import re

from . import bus, tracker
from . import config as cfgmod
from .timeutil import fmt, now, parse_ts

WHO = "lanes"
FIELD_ONLY = re.compile(r"^(?:[a-z_]+=[^|]*;?\s*)+$")


def marker(row_id: str) -> str:
    return f"[lane:{row_id}]"


def is_report(text: str | None) -> bool:
    """A progress report: heard text, or a set that carries a note. Not 'checked', 'added' or bare field edits."""
    t = (text or "").strip()
    if not t or t.startswith(("checked", "added:", "touched")):
        return False
    return not FIELD_ONLY.match(t)


def last_report(con, row_id: str, owner: str):
    for r in con.execute("SELECT at_utc, who, text FROM events WHERE item_id=? ORDER BY n DESC", (row_id,)):
        if (r["who"] or "").lower() == owner.lower() and is_report(r["text"]):
            return parse_ts(r["at_utc"])
    return None


def check(cfg, dry: bool = False, at: dt.datetime | None = None) -> list[str]:
    t = at or now()
    today = fmt(t)[:10]
    limit = cfg["lanes"]["weekend_hours"] if t.weekday() >= 5 else cfg["lanes"]["weekday_hours"]
    router, owner_name = cfg["router"]["name"].lower(), cfg["owner"]["name"].lower()
    con = tracker.connect(cfg.db)
    rows = tracker.open_rows(con, "kind = 'objective'")
    mcon = bus.connect(cfg.db)
    sent_today = {r[0] for r in mcon.execute("SELECT text FROM messages WHERE sender=? AND at_utc >= ?", (WHO, today))}
    mcon.close()
    out, stale = [], 0
    for r in rows:
        owner = (r["owner"] or "").lower()
        last = last_report(con, r["id"], owner) if owner else None
        base = last or parse_ts(r["created_utc"])
        hours = (t - base).total_seconds() / 3600
        if hours <= limit:
            continue
        stale += 1
        never = "" if last else " (owner never reported)"
        if r["state"] == "waiting":
            out.append(f"   wait  {r['id']} ({owner or '-'}) {hours:.0f} h{never}: waiting on an outside blocker, not nudged")
            continue
        out.append(f"   STALE {r['id']} ({owner or '-'}) {hours:.0f} h since its owner reported{never}")
        to = owner if owner and owner != owner_name else router
        tag = marker(r["id"])
        if any(x.startswith(tag) for x in sent_today):
            continue
        text = (f"{tag} your objective '{r['title']}': what moved on the objective itself since {fmt(base)}, and what "
                f"is next? Answer with: factory track heard {r['id']} \"what moved\", then set waits_on and pick. "
                "Other work you did is not progress on it.")
        if not dry:
            bus.send(cfg.db, to, text, WHO)
        out.append(f"   {'WOULD TELL' if dry else 'TOLD'} {to}")
    con.close()
    head = f"objectives: {len(rows)} open, {stale} with no owner report in {limit} h"
    return [head] + out


def main(argv=None, cfg=None) -> int:
    cfg = cfg or cfgmod.load()
    p = argparse.ArgumentParser(prog="factory lanes", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dry-run", action="store_true", help="print what would be sent; send nothing")
    a = p.parse_args(argv)
    print("\n".join(check(cfg, a.dry_run)))
    return 0
