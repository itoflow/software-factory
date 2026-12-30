"""Proof on real data: a 'Real run:' line on every pull request that changes production code.

Checks that look for admissions ("no real data locally") miss rewordings: an author can blame the setup in plain prose
and still pass. Asking for one positive line instead stops self-exemption, and prints the claim beside the pull request
summary for whoever takes the merge ask:

  Real run: <where, on which real data>, <what was run>, <what came out>
  Real run: none, cleared by router #N      (a message from an allowed clearer on the bus that names #PR)

Only pull requests that change production code (not tests, docs, generated files or migrations alone, using size.kind)
need the line. Whether the run shows what the title promises is for the reviewer and the owner to judge.
"""
from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path

from . import size

SAID = re.compile(r"(?im)^[ \t]*(?:[-*+>]?[ \t]*)[*_]*Real run[*_]*:[*_]*[ \t]*(\S.*)$")
NONE = re.compile(r"(?i)\W*(none|no|not|n/a|nothing|pending|after|later|tbd|skipped|deferred|waived|untested)\b")
CLEARED = re.compile(r"(?i)\bcleared by\b\W*([A-Za-z0-9_-]+)\W*#(\d+)\b")
MIN_LEN = 40


def _clearers(cfg: dict, router: str = "router") -> list[str]:
    raw = cfg.get("real_run_clearers")
    if isinstance(raw, str):
        names = [x.strip() for x in raw.split(",") if x.strip()]
    elif raw:
        names = [str(x).strip() for x in raw if str(x).strip()]
    else:
        names = [router.strip()] if router and router.strip() else []
    out, seen = [], set()
    for n in names:
        key = n.lower()
        if key not in seen:
            seen.add(key)
            out.append(n)
    return out


def _ask(clearers: list[str]) -> str:
    tail = (f"Only {' or '.join(clearers)} can let it go: "
            f"'Real run: none, cleared by {clearers[0]} #<their message about this pull request>'"
            if clearers else "No bus clearer is configured to waive a real run.")
    return ("Say where the thing the title promises was seen working on real data: a line "
            "'Real run: <where, on which data>, <what was run>, <what came out>'. "
            "Data that the local setup lacks is no reason: load it, fetch it from its public source, "
            f"or run it on staging. {tail}")


def _message_text(msg_id: int, sender: str, *, con=None, db=None) -> str | None:
    """Read one bus message without writing to the database. Opening a WAL database with mode=ro fails on macOS when no
    process holds the -wal/-shm files, so when given a path we open rw and immediately set query_only=1."""
    sql = "SELECT text FROM messages WHERE id=? AND lower(sender)=?"
    if con is not None:
        try:
            row = con.execute(sql, (msg_id, sender)).fetchone()
        except sqlite3.OperationalError:
            return None
        return row[0] if row else None
    if db is None:
        return None
    path = Path(os.fspath(db))
    if not path.exists():
        return None
    uri = path.resolve().as_uri()
    conn = None
    try:
        try:
            conn = sqlite3.connect(f"{uri}?mode=rw", uri=True, timeout=10)
            conn.execute("PRAGMA query_only=1")
        except sqlite3.OperationalError:
            conn = sqlite3.connect(f"{uri}?mode=ro", uri=True, timeout=10)
        row = conn.execute(sql, (msg_id, sender)).fetchone()
        return row[0] if row else None
    except sqlite3.OperationalError:
        return None
    finally:
        if conn is not None:
            conn.close()


def cleared(line: str, number: str, clearers: list[str] | tuple[str, ...] = ("router",),
            *, con=None, db=None) -> bool:
    """Whether the message named by 'cleared by <who> #<id>' exists on the bus, comes from an allowed clearer, and
    names this pull request (#N)."""
    m = CLEARED.search(line or "")
    if not m:
        return False
    who = m.group(1).lower()
    allowed = {c.strip().lower() for c in clearers if c and c.strip()}
    if who not in allowed:
        return False
    text = _message_text(int(m.group(2)), who, con=con, db=db)
    num = str(number).lstrip("#")
    return bool(text and re.search(rf"(?<!\w)#{re.escape(num)}\b", text))


def check(number: str, files: list[str], body: str, cfg: dict,
          *, con=None, db=None, router: str = "router") -> list[str]:
    """Return display and BLOCK lines for 'ship ready'. Off unless cfg['real_run'] is truthy."""
    if not cfg.get("real_run"):
        return []
    size_cfg = cfg.get("size") if isinstance(cfg.get("size"), dict) else None
    if not any(size.kind(p, size_cfg) == "prod" for p in files):
        return []
    clearers = _clearers(cfg, router)
    ask = _ask(clearers)
    m = SAID.search(body or "")
    if not m:
        return [f"BLOCK: no 'Real run:' line. {ask}"]
    line = m.group(1).strip()
    out = [f"REAL RUN, does it show what the title promises? {line}"]
    if NONE.match(line) or CLEARED.search(line):
        if not cleared(line, number, clearers, con=con, db=db):
            out.append(f"BLOCK: nobody who may has let this go without a real run. {ask}")
    elif len(line) < MIN_LEN:
        out.append(f"BLOCK: the 'Real run:' line is too short to tell what ran and what came out. {ask}")
    return out
