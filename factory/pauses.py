"""A pause names what ends it and when to look again, and ending it opens the work it stopped. No model call.

A pause that is over but not recorded leaves its rows stopped. So the end is written down when the pause starts.
One row on its own: factory track set ID state=parked waits_on="what ends it" next=+7d
A pause over several rows is one record, and its rows wait on "pause:NAME".

  factory pauses start NAME --stops WHAT --ends WHEN --by T    T: +2d, YYYY-MM-DD, ...; at most pauses.max_days ahead
  factory pauses end NAME        its waiting and parked rows open again and their owners are told, all or nothing
  factory pauses list            pauses still on, and parked rows past their date
  factory pauses tell [--dry-run]
                                 an owner hears once when a parked row's date passes; the Router hears once a day of
                                 pauses past their date and of rows 3 days or more past theirs

With pauses.enforce on, the tracker refuses a parked row without a reason and a date, and a waiting or parked row that
names a pause that is not on; 'factory sweep' runs 'tell'.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import sys

from . import bus, tracker
from . import config as cfgmod
from .timeutil import fmt, now, parse_ts, parse_when

WHO = "pauses"
LATE = dt.timedelta(days=3)


def running(con):
    return con.execute("SELECT * FROM pauses WHERE ended_utc IS NULL ORDER BY n").fetchall()


def past_date(con, t: dt.datetime):
    return [r for r in tracker.open_rows(con, "state = 'parked'") if parse_ts(r["next_check_utc"]) <= t]


def mailbox(cfg, owner: str | None) -> tuple[str, str]:
    """Who to tell about a row of this owner, and what to put before the text."""
    router, to = cfg["router"]["name"].lower(), (owner or "").strip().lower()
    if not to or to == cfg["owner"]["name"].lower():
        return router, ""
    try:
        bus.check_recipient(cfg, to)
    except bus.BusError:
        return router, f"(for {to}, who has no mailbox) "
    return to, ""


def by_mailbox(cfg, rows) -> dict[tuple[str, str], list]:
    boxes = {owner: mailbox(cfg, owner) for owner in {r["owner"] for r in rows}}
    out: dict[tuple[str, str], list] = {}
    for r in rows:
        out.setdefault(boxes[r["owner"]], []).append(r)
    return out


def post(con, cfg, to: str, head: str, parts: list[str], sep: str, tail: str = "", at: dt.datetime | None = None) -> None:
    """Write head, parts and tail on the caller's transaction, in as many messages as whole parts need. A part is never
    cut: one too long for the bus raises, and the caller's transaction rolls back."""
    limit = cfg["bus"]["max_chars"]
    groups: list[list[str]] = []
    for part in parts:
        if groups and len(head + sep.join([*groups[-1], part]) + tail) <= limit:
            groups[-1].append(part)
        else:
            groups.append([part])
    for group in groups:
        bus.post(con, to, head + sep.join(group) + tail, WHO, max_chars=limit, at=at)


def start(cfg, name: str, stops: str, ends: str, by: str) -> str:
    """Record a pause. Returns the time to look at it again."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,39}", name):
        raise tracker.TrackerError("name a pause with letters, digits and dashes, 40 at most", 2)
    stops, ends = " ".join(stops.split()), " ".join(ends.split())
    if not stops or not ends:
        raise tracker.TrackerError("say what the pause stops (--stops) and what ends it (--ends)", 2)
    t, days = now(), cfg["pauses"]["max_days"]
    try:
        when = parse_when(by)
    except ValueError as e:
        raise tracker.TrackerError(str(e), 2) from None
    if not when or not t < parse_ts(when) <= t + dt.timedelta(days=days):
        raise tracker.TrackerError(f"--by is when to look again: a time ahead, at most {days} days away", 2)
    con = bus.connect(cfg.db)
    try:
        with con:
            con.execute("BEGIN IMMEDIATE")   # two starts of one name: the second sees the first
            if any(p["name"] == name for p in running(con)):
                raise tracker.TrackerError(f"the pause {name} is already on")
            con.execute("INSERT INTO pauses(name, since_utc, stops, ends, by_utc) VALUES (?,?,?,?,?)",
                        (name, fmt(t), stops, ends, when))
    finally:
        con.close()
    return when


def end(cfg, name: str, who: str) -> list[str]:
    """End a pause, open the rows that wait on it and tell their owners, all or nothing. Returns the rows' ids."""
    con = bus.connect(cfg.db)
    try:
        with con:
            con.execute("BEGIN IMMEDIATE")
            if not any(p["name"] == name for p in running(con)):
                raise tracker.TrackerError(f"no pause {name!r} is on")
            rows = [r for r in tracker.open_rows(con, "state IN ('waiting','parked')")
                    if name in tracker.PAUSE_REF.findall(r["waits_on"] or "")]
            for r in rows:
                tracker.set_fields(con, r["id"], who, {"state": "open", "waits_on": "", "next": "now"},
                                   note=f"the pause {name} is over; it waited on: {r['waits_on']}")
            con.execute("UPDATE pauses SET ended_utc=? WHERE name=? AND ended_utc IS NULL", (fmt(now()), name))
            for (to, pre), theirs in by_mailbox(cfg, rows).items():
                post(con, cfg, to, f"{pre}The pause {name} is over. Open again and yours: ", [r["id"] for r in theirs], ", ",
                     ". Start them, or drop a row with the reason.")
    finally:
        con.close()
    return [r["id"] for r in rows]


def check(cfg, dry: bool = False, at: dt.datetime | None = None) -> list[str]:
    t = at or now()
    router = cfg["router"]["name"].lower()
    con = bus.connect(cfg.db)
    try:
        with con:
            con.execute("BEGIN IMMEDIATE")   # what was told is read and written here, so two passes cannot both send
            rows = past_date(con, t)
            # An owner hears once for each date: the row's history holds what was told.
            new = [r for r in rows if not con.execute("SELECT 1 FROM events WHERE item_id=? AND who=? AND text=?",
                                                      (r["id"], WHO, told(r))).fetchone()]
            out = []
            for (to, pre), theirs in by_mailbox(cfg, new).items():
                ids = [r["id"] for r in theirs]
                if not dry:
                    post(con, cfg, to, f"{pre}Parked rows whose date has passed: ", ids, ", ", ". For each: if what it waits for "
                         "has happened, start it. If not, set a new date. If nobody wants it, drop it.", at)
                    for r in theirs:
                        tracker.log(con, r["id"], WHO, told(r))
                out.append(f"{'WOULD TELL' if dry else 'TOLD'} {to}: {', '.join(ids)}")

            # The Router's reminders, once a day for each key: (lead, parts). A pause name has no colon, so no name makes
            # a pause's key equal to the late rows' key. What ends a pause can be long, so the list says it, not the mail.
            daily = {f"[pauses:pause:{p['name']}]": ("", [
                f"to be looked at by {p['by_utc']}. What ends it: factory pauses list. Over? factory pauses end {p['name']}"])
                for p in running(con) if parse_ts(p["by_utc"]) <= t}
            late = [r for r in rows if t - parse_ts(r["next_check_utc"]) >= LATE]
            if late:
                daily["[pauses:late]"] = (f"{len(late)} parked row(s) {LATE.days} days or more past their date: ",
                                          [f"{r['id']} ({r['owner'] or '-'})" for r in late])
            sent = [m[0] for m in con.execute("SELECT text FROM messages WHERE sender=? AND at_utc >= ?", (WHO, fmt(t)[:10]))]
            for key, (lead, parts) in daily.items():
                if not dry and not any(x.startswith(key) for x in sent):
                    post(con, cfg, router, f"{key} {lead}", parts, "; ", at=at)
                out.append(f"!! {key} {lead}{'; '.join(parts)}")
    finally:
        con.close()
    return out


def told(row) -> str:
    return f"told {row['owner'] or 'the Router'} that the date {row['next_check_utc']} passed"


def listing(cfg) -> list[str]:
    con = bus.connect(cfg.db)
    try:
        out = [f"{p['name']}: since {p['since_utc']}, stops {p['stops']}; over when {p['ends']}; look again {p['by_utc']}"
               for p in running(con)]
        out += [f"past its date: {tracker.line(r)}" for r in past_date(con, now())]
    finally:
        con.close()
    return out or ["no pause is on and no parked row is past its date"]


def main(argv=None, cfg=None) -> int:
    cfg = cfg or cfgmod.load()
    p = argparse.ArgumentParser(prog="factory pauses", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("name")
    for flag in ("--stops", "--ends", "--by"):
        s.add_argument(flag, required=True)
    sub.add_parser("end").add_argument("name")
    sub.add_parser("list")
    sub.add_parser("tell").add_argument("--dry-run", action="store_true", help="print what would be sent; send nothing")
    a = p.parse_args(argv)
    try:
        if a.cmd == "start":
            by = start(cfg, a.name, a.stops, a.ends, a.by)
            print(f'the pause {a.name} is on. For each row it stops: factory track set ID state=parked '
                  f'waits_on="pause:{a.name}" next={by}')
        elif a.cmd == "end":
            ids = end(cfg, a.name, os.environ.get("FACTORY_WHO") or WHO)
            print(f"the pause {a.name} is over; {len(ids)} row(s) open again" + (f": {', '.join(ids)}" if ids else ""))
        elif a.cmd == "tell":
            print("\n".join(check(cfg, a.dry_run)) or "ok")
        else:
            print("\n".join(listing(cfg)))
    except (tracker.TrackerError, bus.BusError) as e:
        print(e.message, file=sys.stderr)
        return e.code
    return 0
