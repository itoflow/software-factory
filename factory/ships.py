"""Ship rows: follow a feature from merge to the moment users have it, and after.

Stages: building -> merged -> released (merge commit on the release ref) ->
watching (launched: the step that turns it on was seen working) -> done.
A merged pull request is not a shipped feature. When a feature is released but
not launched, 'check --rows' opens a due row for the Router naming the owed step.

  factory ship add ID --title T --prs 12,13 --after-release "turn on the flag" --watch "daily users > 0"
  factory ship launched ID [--watch-until +7d|YYYY-MM-DD]
  factory ship done ID | list | check [--rows]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys

from . import config as cfgmod
from . import tracker
from .timeutil import fmt, now, parse_when

WHO = "ship-check"
SCHEMA = """CREATE TABLE IF NOT EXISTS ships (
  id TEXT PRIMARY KEY, title TEXT NOT NULL, prs TEXT NOT NULL DEFAULT '',
  after_release TEXT NOT NULL DEFAULT '', watch TEXT NOT NULL DEFAULT '',
  stage TEXT NOT NULL DEFAULT 'building', merged_utc TEXT, released_utc TEXT,
  launched_utc TEXT, watch_until TEXT, updated_utc TEXT)"""


class Git:
    """The two questions ship check asks of the outside world. Tests replace it."""

    def __init__(self, repo: str, release_ref: str):
        self.repo, self.ref = os.path.expanduser(repo), release_ref

    def _run(self, *args):
        r = subprocess.run(args, cwd=self.repo, capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout.strip()

    def fetch(self) -> bool:
        remote, _, branch = self.ref.partition("/")
        return self._run("git", "fetch", "-q", remote, branch)[0] == 0 if branch else True

    def pr(self, number: str) -> tuple[str | None, str | None]:
        rc, out = self._run("gh", "pr", "view", number, "--json", "state,mergeCommit")
        if rc:
            return None, None
        d = json.loads(out)
        return d["state"], (d.get("mergeCommit") or {}).get("oid")

    def released(self, sha: str) -> bool:
        return self._run("git", "merge-base", "--is-ancestor", sha, self.ref)[0] == 0


def connect(db):
    con = tracker.connect(db)
    con.execute(SCHEMA)
    return con


def check(con, git, rows: bool = False, router: str = "router") -> list[str]:
    lines = []
    if not git.fetch():
        lines.append("git fetch failed; the release stage may be stale")
    t = fmt(now())
    for s in con.execute("SELECT * FROM ships WHERE stage != 'done' ORDER BY id").fetchall():
        prs = [p.strip().lstrip("#") for p in s["prs"].split(",") if p.strip()]
        stage = s["stage"]
        if stage in ("building", "merged") and prs:
            states = [git.pr(p) for p in prs]
            if all(st == "MERGED" for st, _ in states):
                if stage == "building":
                    con.execute("UPDATE ships SET stage='merged', merged_utc=?, updated_utc=? WHERE id=?", (t, t, s["id"]))
                    stage = "merged"
                if all(git.released(sha) for _, sha in states if sha):
                    con.execute("UPDATE ships SET stage='released', released_utc=?, updated_utc=? WHERE id=?", (t, t, s["id"]))
                    stage = "released"
        s = con.execute("SELECT * FROM ships WHERE id=?", (s["id"],)).fetchone()
        ended = stage == "watching" and bool(s["watch_until"]) and s["watch_until"] <= t[:10]
        if stage == "merged":
            lines.append(f"MERGED, NOT RELEASED  {s['id']}: {s['title']}")
        elif stage == "released":
            lines.append(f"RELEASED, NOT LAUNCHED  {s['id']}: {s['title']} -> OWED NOW: {s['after_release'] or 'name the launch step'}")
        elif stage == "watching":
            lines.append(f"{'WATCH ENDS' if ended else 'WATCHING'}  {s['id']}: {s['watch']} (until {s['watch_until']})")
        if rows:
            owed_id, end_id = f"ship-owed-{s['id']}", f"ship-watch-end-{s['id']}"
            if stage == "released":
                tracker.ensure_open(con, owed_id, WHO, f"Ship {s['id']} is released but not launched. Do now: "
                                    f"{s['after_release'] or 'name the launch step'}; then 'factory ship launched {s['id']}'",
                                    kind="ask", owner=router, next_check_utc="now")
            else:
                tracker.ensure_closed(con, owed_id, WHO, "ship moved on")
            if ended:
                tracker.ensure_open(con, end_id, WHO, f"Ship {s['id']} watch ended: read the result ({s['watch']}), "
                                    f"then 'factory ship done {s['id']}'", kind="ask", owner=router, next_check_utc="now")
            else:
                tracker.ensure_closed(con, end_id, WHO, "watch still running")
    if rows:
        for d in con.execute("SELECT id FROM ships WHERE stage = 'done'").fetchall():
            tracker.ensure_closed(con, f"ship-owed-{d['id']}", WHO, "ship done")
            tracker.ensure_closed(con, f"ship-watch-end-{d['id']}", WHO, "ship done")
    con.commit()
    return lines or ["ships: nothing owed"]


def main(argv=None, cfg=None, git=None) -> int:
    cfg = cfg or cfgmod.load()
    p = argparse.ArgumentParser(prog="factory ship", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("add"); s.add_argument("id"); s.add_argument("--title", required=True)
    s.add_argument("--prs", default=""); s.add_argument("--after-release", default=""); s.add_argument("--watch", default="")
    s = sub.add_parser("launched"); s.add_argument("id"); s.add_argument("--watch-until")
    s = sub.add_parser("done"); s.add_argument("id")
    sub.add_parser("list")
    s = sub.add_parser("check"); s.add_argument("--rows", action="store_true")
    a = p.parse_args(argv)
    con = connect(cfg.db)
    t = fmt(now())
    if a.cmd == "check":
        git = git or Git(cfg["ships"]["repo"], cfg["ships"]["release_ref"])
        print("\n".join(check(con, git, a.rows, cfg["router"]["name"])))
        return 0
    if a.cmd == "list":
        for s in con.execute("SELECT id, stage, prs, title FROM ships ORDER BY stage, id"):
            print(f"{s['stage']:9} {s['id']:24} {s['prs']:12} {s['title']}")
        return 0
    if a.cmd != "add" and not con.execute("SELECT 1 FROM ships WHERE id=?", (a.id,)).fetchone():
        print(f"no ship {a.id!r}", file=sys.stderr)
        return 1
    with con:
        if a.cmd == "add":
            con.execute("INSERT INTO ships (id,title,prs,after_release,watch,updated_utc) VALUES (?,?,?,?,?,?)",
                        (a.id, a.title, a.prs, a.after_release, a.watch, t))
        elif a.cmd == "launched":
            until = (parse_when(a.watch_until) or "")[:10] or (dt.date.today() + dt.timedelta(days=cfg["ships"]["watch_days"])).isoformat()
            con.execute("UPDATE ships SET stage='watching', launched_utc=?, watch_until=?, updated_utc=? WHERE id=?", (t, until, t, a.id))
        else:
            con.execute("UPDATE ships SET stage='done', updated_utc=? WHERE id=?", (t, a.id))
    print(f"{a.cmd} {a.id}: ok")
    return 0
