"""The board: work that threads pull when they are free, instead of messages pushed into their panes.

A task belongs to a lane (a thread's name). A free thread claims the oldest ready task of its lane and holds a lease
on it. The lease runs out unless renewed, and then any thread of that lane may claim the task again. A task can wait
on other tasks; it is ready only once they are done. The bus stays for interrupts (pause, resume, stop, an incident,
the owner's own answers); work goes on the board.

  factory board post --lane L --title T [--brief TEXT | --brief-file P] [--after ID,ID] [--id ID]
  factory board claim --lane L [--wait 10m] [--lease 30m]   one task, with its brief; exit 3 when none is ready
  factory board renew ID [--lease 30m] | renew --mine        keep a lease alive while the work runs
  factory board done ID TEXT | release ID TEXT                finish, or hand back to the lane
  factory board ready [--lane L] [--count]                    what a free thread of that lane could claim
  factory board who                                           live leases per lane, and lapsed ones
  factory board lapsed                                        tasks whose lease ran out, once each, for the poster
  factory board list [--lane L] [--all] | show ID

Write commands need --who NAME or FACTORY_WHO. The board lives in the tracker database (FACTORY_DB).
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import sqlite3
import sys
import time

# Python 3.9 compatible on purpose: an owner's cron may run an older system Python, and the board is read from there.
UTC = dt.timezone.utc  # noqa: UP017 - dt.UTC needs Python 3.11; the board is also read from 3.9

LEASE = "30m"
SCHEMA = """
CREATE TABLE IF NOT EXISTS board (
  id TEXT PRIMARY KEY, lane TEXT NOT NULL, title TEXT NOT NULL, brief TEXT, poster TEXT,
  state TEXT NOT NULL DEFAULT 'ready', after TEXT, lease_owner TEXT, lease_until TEXT,
  claims INTEGER NOT NULL DEFAULT 0, lapses INTEGER NOT NULL DEFAULT 0, lapse_told INTEGER NOT NULL DEFAULT 0,
  result TEXT, created_utc TEXT NOT NULL, updated_utc TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_board_lane ON board(lane, state, created_utc);
CREATE TABLE IF NOT EXISTS board_events (
  n INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL, at_utc TEXT NOT NULL, who TEXT, text TEXT NOT NULL);
"""
STATES = ("ready", "claimed", "done", "dropped")


class BoardError(Exception):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.message, self.code = message, code


def now() -> dt.datetime:
    return dt.datetime.now(UTC).replace(microsecond=0)


def fmt_s(t: dt.datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def span(text: str) -> dt.timedelta:
    m = re.fullmatch(r"(\d+)([smhd])", (text or "").strip())
    if not m:
        raise BoardError(f"bad duration {text!r}: use 90s, 30m, 2h or 1d", 2)
    return dt.timedelta(**{{"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}[m.group(2)]: int(m.group(1))})


def connect(db_path) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    con = sqlite3.connect(str(db_path), timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    return con


def _log(con, task_id: str, who: str, text: str, at: dt.datetime) -> None:
    con.execute("INSERT INTO board_events(task_id, at_utc, who, text) VALUES (?,?,?,?)", (task_id, fmt_s(at), who, text))


def _get(con, task_id: str):
    row = con.execute("SELECT * FROM board WHERE id=?", (task_id,)).fetchone()
    if row is None:
        raise BoardError(f"no task {task_id!r}")
    return row


def post(con, who: str, lane: str, title: str, brief: str | None = None, after: list[str] | None = None,
         task_id: str | None = None, at: dt.datetime | None = None) -> str:
    at = at or now()
    after = [a for a in (after or []) if a]
    con.execute("BEGIN IMMEDIATE")
    try:
        for a in after:
            _get(con, a)
        if task_id is None:
            n = con.execute("SELECT count(*) FROM board").fetchone()[0] + 1
            while con.execute("SELECT 1 FROM board WHERE id=?", (f"b{n}",)).fetchone():
                n += 1
            task_id = f"b{n}"
        elif con.execute("SELECT 1 FROM board WHERE id=?", (task_id,)).fetchone():
            raise BoardError(f"{task_id} exists")
        con.execute("INSERT INTO board(id, lane, title, brief, poster, after, created_utc, updated_utc) VALUES (?,?,?,?,?,?,?,?)",
                    (task_id, lane, title, brief, who, ",".join(after) or None, fmt_s(at), fmt_s(at)))
        _log(con, task_id, who, f"posted to {lane}: {title}", at)
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return task_id


# Claimable: ready, or claimed with a lapsed lease; and every task it waits on is done.
_CLAIMABLE = """lane=? AND (state='ready' OR (state='claimed' AND lease_until < ?))
  AND NOT EXISTS (SELECT 1 FROM board d WHERE instr(',' || board.after || ',', ',' || d.id || ',') > 0 AND d.state != 'done')"""


def claim(con, who: str, lane: str, lease: str = LEASE, at: dt.datetime | None = None):
    """One task for this lane, leased to who, or None. One statement, so two threads never get the same task."""
    at = at or now()
    t = fmt_s(at)
    row = con.execute(f"""UPDATE board SET state='claimed', lease_owner=?, lease_until=?, claims=claims+1,
        lapses=lapses + (state='claimed'), lapse_told=CASE WHEN state='claimed' THEN lapse_told ELSE 0 END, updated_utc=?
        WHERE id = (SELECT id FROM board WHERE {_CLAIMABLE} ORDER BY created_utc, id LIMIT 1)
        RETURNING *""", (who, fmt_s(at + span(lease)), t, lane, t)).fetchone()
    if row:
        _log(con, row["id"], who, f"claimed until {row['lease_until']}", at)
    return row


def renew(con, who: str, task_id: str | None = None, lease: str = LEASE, at: dt.datetime | None = None) -> list[str]:
    """Extend who's lease on one task, or on every task who holds (task_id None)."""
    at = at or now()
    until = fmt_s(at + span(lease))
    if task_id:
        row = _get(con, task_id)
        if row["state"] != "claimed" or row["lease_owner"] != who:
            raise BoardError(f"{task_id} is not leased to {who}")
        ids = [task_id]
    else:
        ids = [r[0] for r in con.execute("SELECT id FROM board WHERE state='claimed' AND lease_owner=?", (who,))]
    for i in ids:
        con.execute("UPDATE board SET lease_until=?, updated_utc=? WHERE id=?", (until, fmt_s(at), i))
    return ids


def _finish(con, who: str, task_id: str, state: str, text: str, at: dt.datetime | None) -> None:
    at = at or now()
    row = _get(con, task_id)
    if row["state"] in ("done", "dropped"):
        raise BoardError(f"{task_id} is already {row['state']}")
    if row["state"] == "claimed" and row["lease_owner"] not in (who, None) and row["poster"] != who \
            and (row["lease_until"] or "") >= fmt_s(at):
        raise BoardError(f"{task_id} is leased to {row['lease_owner']} until {row['lease_until']}")
    con.execute("UPDATE board SET state=?, result=?, lease_owner=CASE WHEN ?='ready' THEN NULL ELSE lease_owner END, "
                "lease_until=CASE WHEN ?='ready' THEN NULL ELSE lease_until END, updated_utc=? WHERE id=?",
                (state, text, state, state, fmt_s(at), task_id))
    _log(con, task_id, who, f"{'released' if state == 'ready' else state}: {text}", at)


def done(con, who: str, task_id: str, text: str, at: dt.datetime | None = None) -> None:
    _finish(con, who, task_id, "done", text, at)


def release(con, who: str, task_id: str, text: str, at: dt.datetime | None = None) -> None:
    _finish(con, who, task_id, "ready", text, at)


def ready(con, lane: str | None = None, at: dt.datetime | None = None) -> list:
    t = fmt_s(at or now())
    if lane:
        return con.execute(f"SELECT * FROM board WHERE {_CLAIMABLE} ORDER BY created_utc, id", (lane, t)).fetchall()
    return [r for ln in [x[0] for x in con.execute("SELECT DISTINCT lane FROM board")] for r in ready(con, ln, at)]


def lapsed(con, at: dt.datetime | None = None, mark: bool = True) -> list:
    """Claimed tasks whose lease ran out and nobody has been told about yet; marks them told."""
    t = fmt_s(at or now())
    rows = con.execute("SELECT * FROM board WHERE state='claimed' AND lease_until < ? AND lapse_told=0 ORDER BY lease_until",
                       (t,)).fetchall()
    if mark:
        for r in rows:
            con.execute("UPDATE board SET lapse_told=1 WHERE id=?", (r["id"],))
    return rows


def _line(r) -> str:
    lease = f" {r['lease_owner']} until {r['lease_until'][11:16]}Z" if r["state"] == "claimed" else ""
    wait = f" after {r['after']}" if r["after"] else ""
    return f"{r['id']} [{r['lane']}] {r['state']}{lease}{wait}: {r['title']}"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="factory board", description=__doc__.split("\n\n")[0])
    p.add_argument("--who", default=os.environ.get("FACTORY_WHO"))
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("post")
    s.add_argument("--lane", required=True)
    s.add_argument("--title", required=True)
    s.add_argument("--brief")
    s.add_argument("--brief-file")
    s.add_argument("--after", default="")
    s.add_argument("--id")
    s = sub.add_parser("claim")
    s.add_argument("--lane", required=True)
    s.add_argument("--wait", default="0s")
    s.add_argument("--lease", default=LEASE)
    s = sub.add_parser("renew")
    s.add_argument("id", nargs="?")
    s.add_argument("--mine", action="store_true")
    s.add_argument("--lease", default=LEASE)
    s.add_argument("--quiet", action="store_true")
    for name in ("done", "release"):
        s = sub.add_parser(name)
        s.add_argument("id")
        s.add_argument("text")
    s = sub.add_parser("ready")
    s.add_argument("--lane")
    s.add_argument("--count", action="store_true")
    sub.add_parser("who")
    sub.add_parser("lapsed")
    s = sub.add_parser("list")
    s.add_argument("--lane")
    s.add_argument("--all", action="store_true")
    s = sub.add_parser("show")
    s.add_argument("id")
    a = p.parse_args(argv)
    db = os.environ.get("FACTORY_DB")
    if not db:
        from . import config as cfgmod
        db = cfgmod.load().db
    con = connect(db)
    try:
        return _run(con, a)
    except BoardError as e:
        print(f"board: {e.message}", file=sys.stderr)
        return e.code


def _who(a) -> str:
    if not a.who:
        raise BoardError("set --who NAME or FACTORY_WHO", 2)
    return a.who


def _run(con, a) -> int:
    if a.cmd == "post":
        brief = open(a.brief_file).read() if a.brief_file else a.brief
        print(post(con, _who(a), a.lane, a.title, brief, a.after.split(",") if a.after else [], a.id))
    elif a.cmd == "claim":
        who, end = _who(a), time.monotonic() + span(a.wait).total_seconds()
        while (row := claim(con, who, a.lane, a.lease)) is None:
            if time.monotonic() >= end:
                print(f"board: nothing ready for {a.lane}", file=sys.stderr)
                return 3
            time.sleep(5)
        print(f"{row['id']} leased to {who} until {row['lease_until']} (renew: factory board renew {row['id']})")
        print(f"title: {row['title']}  posted by {row['poster']}")
        if row["brief"]:
            print(row["brief"])
    elif a.cmd == "renew":
        if not a.id and not a.mine:
            raise BoardError("renew ID, or renew --mine", 2)
        ids = renew(con, _who(a), a.id, a.lease)
        if not a.quiet:
            print("renewed: " + (", ".join(ids) or "nothing leased"))
    elif a.cmd in ("done", "release"):
        (done if a.cmd == "done" else release)(con, _who(a), a.id, a.text)
        print(f"{a.id} {'done' if a.cmd == 'done' else 'back to ready'}")
    elif a.cmd == "ready":
        rows = ready(con, a.lane)
        print(len(rows) if a.count else "\n".join(_line(r) for r in rows) or "nothing ready")
    elif a.cmd == "who":
        t = fmt_s(now())
        rows = con.execute("SELECT * FROM board WHERE state='claimed' ORDER BY lane, lease_until").fetchall()
        print("\n".join(_line(r) + (" LAPSED" if r["lease_until"] < t else "") for r in rows) or "no leases")
    elif a.cmd == "lapsed":
        for r in lapsed(con):
            print(f"{r['id']}\t{r['lane']}\t{r['lease_owner']}\t{r['poster']}\t{r['title']}")
    elif a.cmd == "list":
        q, args = "SELECT * FROM board", []
        conds = [] if a.all else ["state IN ('ready','claimed')"]
        if a.lane:
            conds.append("lane=?")
            args.append(a.lane)
        rows = con.execute(q + (" WHERE " + " AND ".join(conds) if conds else "") + " ORDER BY created_utc", args).fetchall()
        print("\n".join(_line(r) for r in rows) or "board is empty")
    elif a.cmd == "show":
        r = _get(con, a.id)
        print(_line(r))
        if r["brief"]:
            print(r["brief"])
        for e in con.execute("SELECT * FROM board_events WHERE task_id=? ORDER BY n", (a.id,)):
            print(f"  {e['at_utc']} {e['who']}: {e['text']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
