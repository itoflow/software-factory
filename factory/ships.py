"""Ship rows: follow a feature from merge to the moment users have it, and after.

Stages: building -> merged -> released (merge commit on the release ref) ->
watching (launched: the step that turns it on was seen working) -> done.
A merged pull request is not a shipped feature. When a feature is released but
not launched, 'check --rows' opens a due row for the ship's owner naming the
owed step, and sends the owner one bus line. Whoever registers a ship owns it
through release, launch and the watch after; the Router is only the default.

'ready N' prints what "merge-ready" must show for pull request N: not a draft,
no unresolved review threads, no failing or running checks, no conflicts. With
ships.agent_text_paths set, it also checks the agent text the PR adds (see agenttext.py).

  factory ship add ID --title T --prs 12,13 --owner NAME --after-release "turn on the flag" --watch "daily users > 0"
  factory ship ready N
  factory ship launched ID [--watch-until +7d|YYYY-MM-DD]
  factory ship done ID | list | check [--rows]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys

from . import agenttext, tracker
from . import config as cfgmod
from .timeutil import fmt, now, parse_when

WHO = "ship-check"
SCHEMA = """CREATE TABLE IF NOT EXISTS ships (
  id TEXT PRIMARY KEY, title TEXT NOT NULL, prs TEXT NOT NULL DEFAULT '',
  after_release TEXT NOT NULL DEFAULT '', watch TEXT NOT NULL DEFAULT '',
  stage TEXT NOT NULL DEFAULT 'building', merged_utc TEXT, released_utc TEXT,
  launched_utc TEXT, watch_until TEXT, updated_utc TEXT)"""


def paged_json(text: str) -> list:
    """The items of 'gh api --paginate' output: one JSON array per page, back to back. Walk them with raw_decode.
    Splitting on '][' with a regex cut inside patch text that holds those two characters."""
    items, dec, i = [], json.JSONDecoder(), 0
    while True:
        while i < len(text) and text[i].isspace():
            i += 1
        if i >= len(text):
            return items
        page, i = dec.raw_decode(text, i)
        items.extend(page)


class Git:
    """The two questions ship check asks of the outside world. Tests replace it."""

    def __init__(self, repo: str, release_ref: str):
        self.repo, self.ref = os.path.expanduser(repo), release_ref

    def _run(self, *args):
        r = subprocess.run(args, cwd=self.repo, capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout.strip()

    def ready(self, number: str, patches: bool = False) -> dict | None:
        q = ("query($o:String!,$n:String!,$p:Int!){repository(owner:$o,name:$n){pullRequest(number:$p){"
             "headRefOid baseRefName isDraft mergeStateStatus reviewThreads(first:100){nodes{isResolved}}}}}")
        rc, repo = self._run("gh", "repo", "view", "--json", "owner,name", "-q", '.owner.login + "/" + .name')
        if rc or "/" not in repo:
            return None
        o, n = repo.split("/", 1)
        rc, out = self._run("gh", "api", "graphql", "-f", f"query={q}", "-f", f"o={o}", "-f", f"n={n}", "-F", f"p={number}")
        if rc:
            return None
        pr = json.loads(out)["data"]["repository"]["pullRequest"]
        _, checks = self._run("gh", "pr", "checks", number, "--json", "bucket", "-q", "[.[].bucket]")
        _, view = self._run("gh", "pr", "view", number, "--json", "body")
        v = json.loads(view or "{}")
        # 'gh pr view --json files' stops at 100 files; the REST list, paged, has them all.
        rc, files = self._run("gh", "api", "--paginate", f"repos/{o}/{n}/pulls/{number}/files", "-q", ".[].filename")
        if rc:
            return None
        pages = []
        if patches:  # the same list with each file's diff, for the agent-text check
            rc, raw = self._run("gh", "api", "--paginate", f"repos/{o}/{n}/pulls/{number}/files")
            if rc:
                return None
            pages = paged_json(raw)
        return {"head": pr["headRefOid"][:11], "patches": pages, "base": pr["baseRefName"], "draft": pr["isDraft"], "merge": pr["mergeStateStatus"],
                "open_threads": sum(not t["isResolved"] for t in pr["reviewThreads"]["nodes"]),
                "checks": json.loads(checks or "[]"),
                "files": [f for f in files.splitlines() if f], "body": v.get("body") or ""}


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


def pair_blocks(d: dict, pairs: list[dict]) -> list[str]:
    """ships.pairs: a change to paths matching 'touch' must also change a path matching 'need',
    or say why not in a PR-body line starting with 'line' (for example "Runtime B:")."""
    out = []
    for p in pairs:
        hit = [f for f in d.get("files", []) if re.search(p["touch"], f)]
        if not hit or any(re.search(p["need"], f) for f in d.get("files", [])):
            continue
        tag = p["line"].rstrip(":") + ":"
        if re.search(rf"^\W*{re.escape(tag)}", d.get("body", ""), re.IGNORECASE | re.MULTILINE):
            continue
        out.append(f"BLOCK: changes {len(hit)} file(s) matching {p['touch']!r} and none matching {p['need']!r}. "
                   f"Change both, or add a PR-body line '{tag} <why it needs no change>'")
    return out


def ready_report(number: str, d: dict, pairs: list[dict] | None = None,
                 ci_bases: list[str] | None = None, agent_text: dict | None = None) -> tuple[list[str], bool]:
    counts = {b: d["checks"].count(b) for b in sorted(set(d["checks"]))}
    base = f" base={d['base']}" if d.get("base") else ""
    lines = [f"#{number}{base} head={d['head']} draft={str(d['draft']).lower()} merge={d['merge']} "
             f"unresolved_threads={d['open_threads']} checks: " + (" ".join(f"{k}={v}" for k, v in counts.items()) or "none")]
    if d["draft"]:
        lines.append("BLOCK: still a draft")
    # CI often runs its test workflows only on pull requests into a few branches. A stacked pull request
    # (based on another feature branch) then shows a short, all-green rollup: its tests never ran.
    if ci_bases and d.get("base") and d["base"] not in ci_bases:
        lines.append(f"BLOCK: base is {d['base']}, not {' or '.join(ci_bases)}: CI does not test pull requests into this base. "
                     "Retarget it once the one below merges")
    if d["open_threads"]:
        lines.append(f"BLOCK: {d['open_threads']} unresolved review thread(s)")
    if counts.get("fail") or counts.get("pending"):
        lines.append("BLOCK: checks failing or still running")
    if d["merge"] == "DIRTY":
        lines.append("BLOCK: conflicts with the base branch")
    lines += pair_blocks(d, pairs or [])
    if agent_text and agent_text.get("agent_text_paths"):
        try:
            lines += agenttext.check(d.get("patches", []), d.get("body", ""), agent_text)
        except Exception as e:  # fail closed: a check that crashed has not passed the pull request
            lines.append(f"BLOCK: the agent-text check could not run ({type(e).__name__}); read the added agent text by hand")
    if d["merge"] == "UNKNOWN":
        lines.append("NOTE: mergeability not computed yet; run again in a minute")
    return lines, not any(x.startswith("BLOCK") for x in lines)


def connect(db):
    con = tracker.connect(db)
    con.execute(SCHEMA)
    if "owner" not in [r[1] for r in con.execute("PRAGMA table_info(ships)")]:
        con.execute("ALTER TABLE ships ADD COLUMN owner TEXT NOT NULL DEFAULT ''")
    return con


def _owe(con, rid: str, owner: str, router: str, title: str, notices: list) -> None:
    """Open the row for the ship's owner; on first open, queue one line to an owner who is not the Router."""
    if tracker.ensure_open(con, rid, WHO, title, kind="ask", owner=owner, next_check_utc="now") != "kept" and owner != router:
        notices.append((owner, rid, f"SHIP CHECK: {title}. Yours to do; report to {router} when done."))


def check(con, git, rows: bool = False, router: str = "router") -> list[str]:
    lines = []
    if not git.fetch():
        lines.append("git fetch failed; the release stage may be stale")
    t = fmt(now())
    notices: list = []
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
            owner = s["owner"] or router
            if stage == "released":
                _owe(con, owed_id, owner, router, f"Ship {s['id']} is released but not launched. Do now: "
                     f"{s['after_release'] or 'name the launch step'}; then 'factory ship launched {s['id']}'", notices)
            else:
                tracker.ensure_closed(con, owed_id, WHO, "ship moved on")
            if ended:
                _owe(con, end_id, owner, router, f"Ship {s['id']} watch ended: read the result ({s['watch']}), "
                     f"then 'factory ship done {s['id']}'", notices)
            else:
                tracker.ensure_closed(con, end_id, WHO, "watch still running")
    if rows:
        for d in con.execute("SELECT id FROM ships WHERE stage = 'done'").fetchall():
            tracker.ensure_closed(con, f"ship-owed-{d['id']}", WHO, "ship done")
            tracker.ensure_closed(con, f"ship-watch-end-{d['id']}", WHO, "ship done")
    con.commit()
    if notices:
        from . import bus
        db = con.execute("PRAGMA database_list").fetchone()[2]
        for owner, rid, text in notices:
            bus.send(db, owner, text, WHO)
            lines.append(f"told {owner}: {rid}")
    return lines or ["ships: nothing owed"]


def main(argv=None, cfg=None, git=None) -> int:
    cfg = cfg or cfgmod.load()
    p = argparse.ArgumentParser(prog="factory ship", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("add"); s.add_argument("id"); s.add_argument("--title", required=True)
    s.add_argument("--prs", default=""); s.add_argument("--after-release", default=""); s.add_argument("--watch", default="")
    s.add_argument("--owner", default="", help="who follows it to users (default: the Router)")
    s = sub.add_parser("ready"); s.add_argument("number")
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
    if a.cmd == "ready":
        git = git or Git(cfg["ships"]["repo"], cfg["ships"]["release_ref"])
        text_cfg = cfg["ships"] if cfg["ships"].get("agent_text_paths") else None
        d = git.ready(a.number.lstrip("#"), patches=bool(text_cfg))
        if d is None:
            print(f"could not read pull request {a.number} with gh", file=sys.stderr)
            return 2
        lines, ok = ready_report(a.number.lstrip("#"), d, cfg["ships"].get("pairs", []), cfg["ships"].get("ci_bases", []), text_cfg)
        print("\n".join(lines))
        return 0 if ok else 1
    if a.cmd == "list":
        for s in con.execute("SELECT id, stage, prs, owner, title FROM ships ORDER BY stage, id"):
            print(f"{s['stage']:9} {s['id']:24} {s['prs']:12} {s['owner'] or cfg['router']['name']:10} {s['title']}")
        return 0
    if a.cmd != "add" and not con.execute("SELECT 1 FROM ships WHERE id=?", (a.id,)).fetchone():
        print(f"no ship {a.id!r}", file=sys.stderr)
        return 1
    with con:
        if a.cmd == "add":
            con.execute("INSERT INTO ships (id,title,prs,after_release,watch,owner,updated_utc) VALUES (?,?,?,?,?,?,?)",
                        (a.id, a.title, a.prs, a.after_release, a.watch, a.owner.lower(), t))
        elif a.cmd == "launched":
            until = (parse_when(a.watch_until) or "")[:10] or (dt.date.today() + dt.timedelta(days=cfg["ships"]["watch_days"])).isoformat()
            con.execute("UPDATE ships SET stage='watching', launched_utc=?, watch_until=?, updated_utc=? WHERE id=?", (t, until, t, a.id))
        else:
            con.execute("UPDATE ships SET stage='done', updated_utc=? WHERE id=?", (t, a.id))
    print(f"{a.cmd} {a.id}: ok")
    return 0
