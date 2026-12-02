"""Promise check: a dated row past due tells its owner, once a day. No model call.

A promise is a row whose result goes to the owner or to someone outside: it has
a due time (due_utc) and an owner who delivers it. Nobody should have to
remember a date. Each pass:

  - every open or waiting row past its due time gets one bus line per UTC day
    to its owner (the Router when the owner is empty or is the factory owner);
  - rows overdue by promise.overdue_list_hours or more are printed for the Router;
  - rows of kind 'promise' with no due time are printed: a promise with no date is a bug.

  factory promise [--dry-run] [--list]

Run it from the Router's hourly scan or from cron. Safe to run often: the
once-a-day marker lives in the message text, so a second pass sends nothing.
"""
from __future__ import annotations

import argparse
import datetime as dt

from . import bus, tracker
from . import config as cfgmod
from .timeutil import fmt, now, parse_ts

WHO = "promise"


def marker(row_id: str) -> str:
    return f"[promise:{row_id}]"


def check(cfg, dry: bool = False, at: dt.datetime | None = None) -> list[str]:
    t = at or now()
    tnow, today = fmt(t), fmt(t)[:10]
    router, owner_name = cfg["router"]["name"].lower(), cfg["owner"]["name"].lower()
    con = tracker.connect(cfg.db)
    rows = con.execute("SELECT * FROM items WHERE state IN ('open','waiting') AND due_utc IS NOT NULL AND due_utc <= ? "
                       "ORDER BY due_utc, id", (tnow,)).fetchall()
    undated = con.execute("SELECT id, title FROM items WHERE state IN ('open','waiting') AND kind='promise' "
                          "AND (due_utc IS NULL OR due_utc='') ORDER BY id").fetchall()
    con.close()
    mcon = bus.connect(cfg.db)
    sent_today = {r[0] for r in mcon.execute("SELECT text FROM messages WHERE sender=? AND at_utc >= ?", (WHO, today))}
    mcon.close()
    out, late = [], []
    for r in rows:
        to = (r["owner"] or "").lower()
        if not to or to == owner_name:
            to = router
        hours = (t - parse_ts(r["due_utc"])).total_seconds() / 3600
        tag = marker(r["id"])
        if not any(x.startswith(tag) for x in sent_today):
            text = (f"{tag} {r['title']} was due {r['due_utc']} ({hours:.0f} h ago). Deliver it, or re-date it "
                    f"with a reason: factory track set {r['id']} due_utc=... --note \"why\".")
            if not dry:
                bus.send(cfg.db, to, text, WHO)
            out.append(f"{'WOULD TELL' if dry else 'TOLD'} {to}: {r['id']} due {r['due_utc']}")
        if hours >= cfg["promise"]["overdue_list_hours"]:
            late.append(f"   {r['id']} ({to}) due {r['due_utc']}, {hours:.0f} h late: {r['title']}")
    if late:
        out.append(f"!! {len(late)} promise(s) {cfg['promise']['overdue_list_hours']} h or more past due:")
        out += late
    if undated:
        out.append(f"!! {len(undated)} promise(s) with no due time (set one):")
        out += [f"   {u['id']}: {u['title']}" for u in undated]
    return out or ["promises: none past due"]


def dated(cfg) -> list[str]:
    con = tracker.connect(cfg.db)
    rows = con.execute("SELECT id, owner, due_utc, title FROM items WHERE state IN ('open','waiting') "
                       "AND due_utc IS NOT NULL ORDER BY due_utc, id").fetchall()
    con.close()
    return [f"{r['due_utc']}  {r['id']:24} {r['owner'] or '-':10} {r['title']}" for r in rows] or ["no dated rows"]


def main(argv=None, cfg=None) -> int:
    cfg = cfg or cfgmod.load()
    p = argparse.ArgumentParser(prog="factory promise", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dry-run", action="store_true", help="print what would be sent; send nothing")
    p.add_argument("--list", action="store_true", help="list every open dated row by due time")
    a = p.parse_args(argv)
    print("\n".join(dated(cfg) if a.list else check(cfg, a.dry_run)))
    return 0
