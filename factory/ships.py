"""Ship rows: follow a feature from merge to the moment users have it, and after.

Stages: building -> merged -> staged (checked on staging after merge) -> released (merge commit on the release ref)
-> watching (launched: the step that turns it on was seen working) -> done.
A local run before merge never replaces the staging check: its owner runs the change on staging, on the path a user
takes, and records it with 'ship staged ID --note ...'. A ship whose every file is in ships.local_paths ships nothing
and passes to staged by itself. 'check --rows' owes the owner a row while a merged ship is unstaged, and prints
RELEASED WITHOUT STAGING CHECK when one reaches the release ref unstaged. 'ship release-check' exits 1 while any
merged ship is unstaged: run it before asking for a release. ships.staging = false turns the stage off;
ships.staging_since exempts ships merged before that time.
A merged pull request is not a shipped feature. When a feature is released but
not launched, 'check --rows' opens a due row for the ship's owner naming the
owed step, and sends the owner one bus line. Whoever registers a ship owns it
through release, launch and the watch after; the Router is only the default.

'ready N' prints what "merge-ready" must show for pull request N: not a draft,
no unresolved review threads, no failing or running checks, no conflicts. With
ships.agent_text_paths set, it also checks the agent text the PR adds (see agenttext.py). With ships.size set, it prints
the PR's line split and blocks a large one without a subtraction pass (see size.py).

  factory ship add ID --title T --prs 12,13 --owner NAME --after-release "turn on the flag" --watch "daily users > 0"
  factory ship set ID [--prs 12,14] [--after-release ..] [--watch ..] [--title ..] [--owner ..]
  factory ship ready N
  factory ship staged ID --note "what ran on staging and what it showed"
  factory ship release-check
  factory ship launched ID [--watch-until +7d|YYYY-MM-DD]
  factory ship done ID | list | check [--rows]
  factory ship gate      (merge asks on the owner's list: pull the ones whose 'ready' no longer passes, close merged ones)
  factory ship unasked [--notify]   (clean, out-of-draft pull requests of ours that no merge ask covers)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time

from . import agenttext, inherited, proof, size, terms, tracker
from . import config as cfgmod
from .proof import local_only
from .timeutil import fmt, fmt_s, now, parse_ts, parse_when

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

    def slug(self) -> str | None:
        rc, repo = self._run("gh", "repo", "view", "--json", "owner,name", "-q", '.owner.login + "/" + .name')
        return repo if not rc and "/" in repo else None

    def ready(self, number: str, patches: bool = False, reads: int = 4, wait_s: float = 15,
              known: dict | None = None) -> dict | None:
        q = ("query($o:String!,$n:String!,$p:Int!){repository(owner:$o,name:$n){pullRequest(number:$p){"
             "state mergeable headRefOid baseRefName isDraft mergeStateStatus reviewThreads(first:100){nodes{isResolved}}}}}")
        repo = self.slug()
        if not repo:
            return None
        o, n = repo.split("/", 1)
        # GitHub answers UNKNOWN until it has computed mergeability. Read again a few times; the report blocks on a
        # state that stays unknown, never passes it.
        for i in range(max(reads, 1)):
            rc, out = self._run("gh", "api", "graphql", "-f", f"query={q}", "-f", f"o={o}", "-f", f"n={n}", "-F", f"p={number}")
            if rc:
                return None
            pr = json.loads(out)["data"]["repository"]["pullRequest"]
            if "UNKNOWN" not in (pr["mergeStateStatus"], pr.get("mergeable")) or i == reads - 1:
                break
            time.sleep(wait_s)
        _, cj = self._run("gh", "pr", "checks", number, "--json", "name,bucket,link")
        cks = json.loads(cj or "[]")
        checks = json.dumps([c["bucket"] for c in cks])
        _, view = self._run("gh", "pr", "view", number, "--json", "body")
        v = json.loads(view or "{}")
        file_list = self.pr_files(number)
        if file_list is None:
            return None
        pages = []
        if patches:  # the same list with each file's diff, for the agent-text check
            rc, raw = self._run("gh", "api", "--paginate", f"repos/{o}/{n}/pulls/{number}/files")
            if rc:
                return None
            pages = paged_json(raw)
        failing = [c for c in cks if c["bucket"] == "fail"]
        found = inherited.verdicts(failing, self.required(repo, pr["baseRefName"]), set(file_list), known or {},
                                   lambda link: self.job_log(repo, link), lambda name: self.base_run(repo, pr["baseRefName"], name)) if failing else []
        return {"head": pr["headRefOid"][:11], "patches": pages, "base": pr["baseRefName"], "draft": pr["isDraft"], "merge": pr["mergeStateStatus"],
                "state": pr.get("state", "OPEN"), "mergeable": pr.get("mergeable", ""),
                "open_threads": sum(not t["isResolved"] for t in pr["reviewThreads"]["nodes"]),
                "checks": json.loads(checks or "[]"), "inherited": found,
                "files": file_list, "body": v.get("body") or ""}

    def open_prs(self, author: str) -> list[dict] | None:
        rc, out = self._run("gh", "pr", "list", "--state", "open", "--author", author, "--limit", "200", "--json",
                            "number,title,isDraft,mergeStateStatus,autoMergeRequest,headRefOid,files")
        return None if rc else json.loads(out or "[]")

    def open_prs_detail(self, author: str) -> list[dict] | None:
        """Open pull requests by author with what a stall needs: checks rollup, open threads, conflicts, last commit."""
        repo = self.slug()
        if not repo:
            return None
        q = ("query($q:String!){search(query:$q,type:ISSUE,first:100){nodes{... on PullRequest{number title isDraft "
             "mergeable mergeStateStatus headRefOid isInMergeQueue autoMergeRequest{enabledAt} labels(first:20){nodes{name}} "
             "reviewThreads(first:100){nodes{isResolved}} commits(last:1){nodes{commit{committedDate statusCheckRollup{state}}}}}}}}")
        rc, out = self._run("gh", "api", "graphql", "-f", f"query={q}", "-f", f"q=repo:{repo} is:pr is:open author:{author}")
        return None if rc else [x for x in json.loads(out)["data"]["search"]["nodes"] if x]

    def in_queue(self, numbers: list[str]) -> set[str]:
        repo = self.slug()
        if not repo or not numbers:
            return set()
        o, n = repo.split("/", 1)
        parts = " ".join(f"p{x}:pullRequest(number:{x}){{isInMergeQueue}}" for x in numbers)
        rc, out = self._run("gh", "api", "graphql", "-f", f'query=query{{repository(owner:"{o}",name:"{n}"){{{parts}}}}}')
        if rc:
            return set()  # unknown: name them; a false alarm costs one look, a miss is what this catches
        got = (json.loads(out).get("data") or {}).get("repository") or {}
        return {k[1:] for k, v in got.items() if (v or {}).get("isInMergeQueue")}

    def required(self, repo: str, branch: str) -> set[str] | None:
        rc, out = self._run("gh", "api", f"repos/{repo}/rules/branches/{branch}", "-q",
                            '.[] | select(.type=="required_status_checks") | .parameters.required_status_checks[].context')
        return None if rc else set(out.splitlines())

    def job_log(self, repo: str, link: str | None) -> str | None:
        m = re.search(r"/job/(\d+)", link or "")
        if not m:
            return None
        r = subprocess.run(["gh", "api", f"repos/{repo}/actions/jobs/{m.group(1)}/logs"], cwd=self.repo,
                           capture_output=True, text=True, errors="replace", timeout=120)
        return r.stdout if r.returncode == 0 else None

    _base_runs: dict | None = None

    def base_run(self, repo: str, branch: str, check: str) -> tuple[str, str | None] | None:
        """The check's latest finished run in the base branch's last 20 commits, newest commit first."""
        if self._base_runs is None:
            rc, shas = self._run("gh", "api", f"repos/{repo}/commits?sha={branch}&per_page=20", "-q", ".[].sha")
            if rc:
                raise RuntimeError("the base branch's commits could not be read")
            self._base_runs = {s: None for s in shas.split()}
        for sha, runs in self._base_runs.items():
            if runs is None:
                rc, out = self._run("gh", "api", f"repos/{repo}/commits/{sha}/check-runs?per_page=100")
                if rc:
                    raise RuntimeError("the base branch's check runs could not be read")
                runs = self._base_runs[sha] = json.loads(out).get("check_runs", [])
            done = [c for c in runs if c.get("name") == check and c.get("status") == "completed"
                    and c.get("conclusion") not in ("skipped", "neutral", "cancelled")]
            if done:
                latest = max(done, key=lambda c: c.get("completed_at") or "")
                log = self.job_log(repo, f"/job/{latest['id']}") if latest["conclusion"] == "failure" else ""
                return latest["conclusion"], log
        return None


    def fetch(self) -> bool:
        remote, _, branch = self.ref.partition("/")
        return self._run("git", "fetch", "-q", remote, branch)[0] == 0 if branch else True

    def pr(self, number: str) -> tuple[str | None, str | None, str | None]:
        rc, out = self._run("gh", "pr", "view", number, "--json", "state,mergeCommit,mergedAt")
        if rc:
            return None, None, None
        d = json.loads(out)
        return d["state"], (d.get("mergeCommit") or {}).get("oid"), d.get("mergedAt")

    def pr_files(self, number: str) -> list[str] | None:
        """Every file of the pull request: the REST list, paged ('gh pr view --json files' stops at 100)."""
        repo = self.slug()
        if not repo:
            return None
        rc, out = self._run("gh", "api", "--paginate", f"repos/{repo}/pulls/{number}/files", "-q", ".[].filename")
        return None if rc else [f for f in out.splitlines() if f]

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
                 ci_bases: list[str] | None = None, agent_text: dict | None = None,
                 proof_cfg: dict | None = None, shots_dir: str = "") -> tuple[list[str], bool]:
    counts = {b: d["checks"].count(b) for b in sorted(set(d["checks"]))}
    base = f" base={d['base']}" if d.get("base") else ""
    lines = [f"#{number}{base} head={d['head']} draft={str(d['draft']).lower()} merge={d['merge']} "
             f"unresolved_threads={d['open_threads']} checks: " + (" ".join(f"{k}={v}" for k, v in counts.items()) or "none")]
    state = d.get("state", "OPEN")
    if state != "OPEN":
        lines.append("BLOCK: already merged: not a merge ask any more" if state == "MERGED" else f"BLOCK: {state.lower()}, not open")
        return lines, False
    if d["draft"]:
        lines.append("BLOCK: still a draft")
    # CI often runs its test workflows only on pull requests into a few branches. A stacked pull request
    # (based on another feature branch) then shows a short, all-green rollup: its tests never ran.
    if ci_bases and d.get("base") and d["base"] not in ci_bases:
        lines.append(f"BLOCK: base is {d['base']}, not {' or '.join(ci_bases)}: CI does not test pull requests into this base. "
                     "Retarget it once the one below merges")
    if d["open_threads"]:
        lines.append(f"BLOCK: {d['open_threads']} unresolved review thread(s)")
    if counts.get("pending"):
        lines.append("BLOCK: checks still running")
    if counts.get("fail"):
        found = d.get("inherited")
        if not found:  # nothing judged the failures: they are this pull request's
            lines.append("BLOCK: checks failing")
        else:
            lines += [line for _, line in found]
    if d["merge"] == "DIRTY" or d.get("mergeable") == "CONFLICTING":
        lines.append("BLOCK: conflicts with the base branch")
    if "UNKNOWN" in (d["merge"], d.get("mergeable")):
        lines.append("BLOCK: merge state unknown: GitHub has not computed mergeability; run again later")
    lines += pair_blocks(d, pairs or [])
    if proof_cfg:
        lines += (proof.check(d.get("files", []), d.get("body", ""), proof_cfg)
                  + proof.borrowed(number, d.get("body", ""), proof_cfg, shots_dir=shots_dir))
    if proof_cfg and proof_cfg.get("size"):
        lines += size.check(d.get("patches", []), d.get("body", ""), proof_cfg["size"])
    if proof_cfg and proof_cfg.get("terms"):
        lines += terms.check(d.get("patches", []), proof_cfg)
    if agent_text and agent_text.get("agent_text_paths"):
        try:
            lines += agenttext.check(d.get("patches", []), d.get("body", ""), agent_text)
        except Exception as e:  # fail closed: a check that crashed has not passed the pull request
            lines.append(f"BLOCK: the agent-text check could not run ({type(e).__name__}); read the added agent text by hand")
    return lines, not any(x.startswith("BLOCK") for x in lines)


def _ready(git, number: str, ships_cfg: dict, shots_dir: str = "") -> tuple[list[str], bool] | None:
    """One shared ready check for both 'ship ready' and 'ship gate', so both make the same decision."""
    text_cfg = ships_cfg if ships_cfg.get("agent_text_paths") else None
    d = git.ready(number, patches=bool(text_cfg or ships_cfg.get("size") or ships_cfg.get("terms")), known=ships_cfg.get("known_base_failures", {}))
    if d is None:
        return None
    return ready_report(number, d, ships_cfg.get("pairs", []), ships_cfg.get("ci_bases", []), text_cfg, ships_cfg, shots_dir)


def connect(db):
    con = tracker.connect(db)
    con.execute(SCHEMA)
    have = [r[1] for r in con.execute("PRAGMA table_info(ships)")]
    if "owner" not in have:
        con.execute("ALTER TABLE ships ADD COLUMN owner TEXT NOT NULL DEFAULT ''")
    if "staged_utc" not in have:
        con.execute("ALTER TABLE ships ADD COLUMN staged_utc TEXT")
        con.execute("ALTER TABLE ships ADD COLUMN staged_note TEXT NOT NULL DEFAULT ''")
    return con


def owes_staging(s, ships_cfg: dict) -> bool:
    if not ships_cfg.get("staging", True) or not s["merged_utc"] or s["staged_utc"]:
        return False
    since = (ships_cfg.get("staging_since") or "").strip()
    if not since:
        return True
    try:
        return parse_ts(s["merged_utc"]) >= parse_ts(since)
    except ValueError:
        return s["merged_utc"] >= since


def unstaged_ships(con, ships_cfg: dict) -> list:
    """Every active ship that still owes its staging check (including released and watching ships)."""
    return [s for s in con.execute("SELECT * FROM ships WHERE stage != 'done' ORDER BY id").fetchall()
            if owes_staging(s, ships_cfg)]


def _owe(con, rid: str, owner: str, router: str, title: str, notices: list) -> None:
    """Open the row for the ship's owner; on first open or owner handoff, queue one line to a non-Router owner."""
    prev = tracker.find(con, rid)
    status = tracker.ensure_open(con, rid, WHO, title, kind="ask", owner=owner, next_check_utc="now")
    reassigned = status == "kept" and prev is not None and (prev["owner"] or "") != owner
    if reassigned:
        tracker.set_fields(con, rid, WHO, {"owner": owner})
    if (status != "kept" or reassigned) and owner != router:
        notices.append((owner, rid, f"SHIP CHECK: {title}. Yours to do; report to {router} when done."))


def check(con, git, rows: bool = False, router: str = "router", ships_cfg: dict | None = None) -> list[str]:
    ships_cfg = ships_cfg or {}
    lines = []
    if not git.fetch():
        lines.append("git fetch failed; the release stage may be stale")
    t = fmt(now())
    notices: list = []
    for s in con.execute("SELECT * FROM ships WHERE stage != 'done' ORDER BY id").fetchall():
        prs = [p.strip().lstrip("#") for p in s["prs"].split(",") if p.strip()]
        stage = s["stage"]
        refresh_active = (
            stage in ("released", "watching")
            and bool(ships_cfg.get("staging", True))
            and not s["staged_utc"]
            and (not s["merged_utc"] or owes_staging(s, ships_cfg))
        )
        if (stage in ("building", "merged", "staged") or refresh_active) and prs:
            # Read every code-host fact before the first write, so no write lock is held across a network call.
            states = [(x[0], x[1], x[2] if len(x) > 2 else None) for x in (git.pr(p) for p in prs)]
            unread = [p for p, (st, _, _) in zip(prs, states, strict=True) if st is None]
            if unread:
                lines.append(f"?? {s['id']}: could not read {', '.join('#' + p for p in unread)} from the code host")
                con.commit()
                continue
            merged = all(st == "MERGED" for st, _, _ in states)
            files_fn = getattr(git, "pr_files", None)
            files = ([f for p in prs for f in (files_fn(p) or [None])]
                     if merged and not s["staged_utc"] and files_fn and ships_cfg.get("local_paths") else [None])
            released = merged and stage not in ("released", "watching") and all(git.released(sha) for _, sha, _ in states if sha)
            if merged:
                host_merged = max((m for _, _, m in states if m), default="")
                merged_ts = host_merged or t
                cur_stage = stage
                sets, vals = [], []
                if cur_stage == "building":
                    sets += ["stage=?", "merged_utc=?"]; vals += ["merged", merged_ts]; cur_stage = "merged"
                elif not s["merged_utc"] or (host_merged and host_merged != s["merged_utc"]):
                    sets += ["merged_utc=?"]; vals += [host_merged or merged_ts]
                if not s["staged_utc"] and None not in files and local_only(files, ships_cfg["local_paths"]):
                    if cur_stage == "merged":
                        sets += ["stage=?"]; vals += ["staged"]; cur_stage = "staged"
                    sets += ["staged_utc=?", "staged_note=?"]; vals += [t, "exempt: every file is local tooling"]
                if released:
                    sets += ["stage=?", "released_utc=?"]; vals += ["released", t]; cur_stage = "released"
                if sets:
                    cur = con.execute(
                        f"UPDATE ships SET {', '.join(sets)}, updated_utc=? WHERE id=? AND prs=? AND stage=?",
                        [*vals, t, s["id"], s["prs"], stage],
                    )
                    if cur.rowcount == 0:
                        con.commit()
                        continue   # edited concurrently (e.g. ship set --prs); discard stale lookup
                    stage = cur_stage
        s = con.execute("SELECT * FROM ships WHERE id=?", (s["id"],)).fetchone()
        ended = stage == "watching" and bool(s["watch_until"]) and s["watch_until"] <= t[:10]
        unstaged = owes_staging(s, ships_cfg)
        if stage == "merged":
            lines.append(f"MERGED, NOT STAGED  {s['id']}: {s['title']} -> OWED: check it on staging, then 'factory ship staged {s['id']} --note ...'"
                         if unstaged else f"MERGED, NOT RELEASED  {s['id']}: {s['title']}")
        elif stage == "staged":
            lines.append(f"STAGED, NOT RELEASED  {s['id']}: {s['title']} (staging: {s['staged_note']})")
        elif stage == "released":
            lines.append(
                f"RELEASED WITHOUT STAGING CHECK  {s['id']}: {s['title']} -> OWED: check it on staging, then 'factory ship staged {s['id']} --note ...'"
                if unstaged
                else f"RELEASED, NOT LAUNCHED  {s['id']}: {s['title']} -> OWED NOW: {s['after_release'] or 'name the launch step'}"
            )
        elif stage == "watching":
            lines.append(("RELEASED WITHOUT STAGING CHECK  " if unstaged else "")
                         + f"{'WATCH ENDS' if ended else 'WATCHING'}  {s['id']}: {s['watch']} (until {s['watch_until']})")
        if rows:
            owed_id, end_id = f"ship-owed-{s['id']}", f"ship-watch-end-{s['id']}"
            owner = s["owner"] or router
            if unstaged:
                _owe(con, f"ship-staging-{s['id']}", owner, router, f"Ship {s['id']} is merged: check it on staging on the path "
                     f"a user takes (a local run does not count), then 'factory ship staged {s['id']} --note ...'", notices)
            else:
                tracker.ensure_closed(con, f"ship-staging-{s['id']}", WHO, "staged or moved on")
            if stage == "released" and not unstaged:
                _owe(con, owed_id, owner, router, f"Ship {s['id']} is released but not launched. Do now: "
                     f"{s['after_release'] or 'name the launch step'}; then 'factory ship launched {s['id']}'", notices)
            else:
                tracker.ensure_closed(con, owed_id, WHO, "ship moved on or staging check owed first")
            if ended and not unstaged:
                _owe(con, end_id, owner, router, f"Ship {s['id']} watch ended: read the result ({s['watch']}), "
                     f"then 'factory ship done {s['id']}'", notices)
            else:
                tracker.ensure_closed(con, end_id, WHO, "watch still running or staging check owed first")
        con.commit()   # never hold the write lock across the next ship's code-host calls: other writers would wait
    if rows:
        for d in con.execute("SELECT id FROM ships WHERE stage = 'done'").fetchall():
            tracker.ensure_closed(con, f"ship-owed-{d['id']}", WHO, "ship done")
            tracker.ensure_closed(con, f"ship-staging-{d['id']}", WHO, "ship done")
            tracker.ensure_closed(con, f"ship-watch-end-{d['id']}", WHO, "ship done")
    con.commit()
    if notices:
        from . import bus
        db = con.execute("PRAGMA database_list").fetchone()[2]
        for owner, rid, text in notices:
            bus.send(db, owner, text, WHO)
            lines.append(f"told {owner}: {rid}")
    return lines or ["ships: nothing owed"]


MERGE_WORD = re.compile(r"\b(merge|queue)\b", re.IGNORECASE)   # "merged" and "queued" do not match
PR_NUM = re.compile(r"#(\d+)\b")


def merge_prs(row) -> list[str]:
    """The pull requests a tracker row asks the owner to merge: a 'merge-N' id, or a PR number beside 'merge' or
    'queue'. A row that only mentions a merged pull request is not a merge ask."""
    text = f"{row['title']}\n{row['ask'] or ''}"
    nums = PR_NUM.findall(text)
    if row["id"].startswith("merge-"):
        return nums or re.findall(r"^merge-(\d+)", row["id"])
    return nums if MERGE_WORD.search(text) else []


def missing_lines(lines: list[str], text: str) -> list[str]:
    """Each let-through failure line, up to its ' (', must be in the ask: an ask that rests on one never says 'green'."""
    heads = [ln.split(" (")[0] for ln in lines if ln.startswith(inherited.PREFIX)]
    return [h for h in heads if h not in text]


def gate(con, git, cfg) -> list[str]:
    """Merge asks stay on the owner's list only while 'ship ready' passes on the pull request's current head. A new
    push or a new thread takes the row off (tier 0, waiting) and tells its owner; a merged pull request closes it."""
    out, notices = [], []
    s = cfg["ships"]
    for r in con.execute("SELECT * FROM items WHERE tier > 0 AND state IN ('open','waiting')").fetchall():
        prs = merge_prs(r)
        if not prs:
            continue
        states = {p: git.pr(p)[0] for p in prs}
        if all(st in ("MERGED", "CLOSED") for st in states.values()) and "MERGED" in states.values():
            merged = ", ".join(f"#{p}" for p, st in states.items() if st == "MERGED")
            tracker.close(con, r["id"], WHO, "done", f"merged on GitHub: {merged}")
            con.commit()
            out.append(f"DONE {r['id']}: {merged} merged")
            continue
        for p in [p for p, st in states.items() if st not in ("MERGED", "CLOSED")]:
            res = _ready(git, p, s, cfg.get("shots", {}).get("dir", ""))
            if res is None:
                out.append(f"?? {r['id']} #{p}: could not read it with gh; left on the list")
                continue
            lines, ok = res
            missing = missing_lines(lines, f"{r['title']}\n{r['ask'] or ''}")
            if ok and not missing:
                out.append(f"ok   {r['id']} #{p}")
                continue
            why = [x[7:] for x in lines if x.startswith("BLOCK: ")] + [f"the ask does not carry {m!r}" for m in missing]
            tracker.set_fields(con, r["id"], WHO, {"tier": 0, "state": "waiting"},
                               note=f"off the owner's list: 'ship ready {p}' no longer passes: {'; '.join(why)[:600]}")
            con.commit()
            if r["owner"]:
                notices.append((r["owner"], f"MERGE GATE: {r['id']} came off the owner's list: #{p} {'; '.join(why)[:300]}. "
                                            f"Fix it, then put the ask back."))
            out.append(f"PULLED {r['id']} #{p}")
            break
    con.commit()
    if notices:
        from . import bus
        db = con.execute("PRAGMA database_list").fetchone()[2]
        for owner, text in notices:
            bus.send(db, owner, text, WHO)
    return out or ["merge gate: no merge asks on the owner's list"]




def unasked(con, git, cfg, notify: bool = False) -> list[str]:
    """Our open pull requests that are out of draft and clean on the code host (mergeable, required checks passed),
    not set to merge or queued already, and named by no merge ask on the owner's list. A thread marked one ready and
    moved on, its checks passed minutes later, and nothing told the Router: the owner found it by asking. With
    notify, the Router hears once per pull request head, so a new push asks again. ships.handed_off lists pull
    requests someone else now owns ({number = "why"})."""
    s = cfg["ships"]
    prs = git.open_prs(s.get("author") or "@me")
    if prs is None:
        return ["?? could not list open pull requests with gh"]
    asked = {p for r in con.execute("SELECT * FROM items WHERE tier > 0 AND state IN ('open','waiting')") for p in merge_prs(r)}
    skip = {str(k) for k, why in (s.get("handed_off") or {}).items() if str(why).strip()}
    found = [p for p in prs if not p.get("isDraft") and p.get("mergeStateStatus") == "CLEAN" and not p.get("autoMergeRequest")
             and str(p["number"]) not in asked | skip]
    queued = git.in_queue([str(p["number"]) for p in found])
    found = [p for p in found if str(p["number"]) not in queued]
    if not found:
        return ["none: every clean, out-of-draft pull request of ours has a merge ask or is queued"]
    con.execute("CREATE TABLE IF NOT EXISTS unasked_seen (pr TEXT PRIMARY KEY, head TEXT NOT NULL)")
    out, notices = [], []
    for p in found:
        n, head = str(p["number"]), (p.get("headRefOid") or "")[:11]
        out.append(f"!! READY, NOT ASKED: #{n} {p.get('title', '')[:90]} (head {head})")
        seen = con.execute("SELECT head FROM unasked_seen WHERE pr=?", (n,)).fetchone()
        if notify and (not seen or seen[0] != head):
            files = [f.get("path", "") for f in p.get("files") or []]
            spec = ("it is local-dev-only (every file in ships.local_paths), so it needs no spec: if it passes, "
                    if local_only(files, s.get("local_paths") or [])
                    else "if it passes and its spec is approved, " if s.get("ask_waits_for_spec")
                    else "if it passes, with its spec link and state beside the ask (approval is not a precondition), ")
            notices.append(f"READY, NOT ASKED: #{n} is out of draft and clean (head {head}) but no merge ask for it is on the "
                           f"owner's list. Run 'factory ship ready {n}'; " + spec + "put the ask on the list now.")
            con.execute("INSERT OR REPLACE INTO unasked_seen (pr, head) VALUES (?, ?)", (n, head))
    con.commit()
    if notices:
        from . import bus
        db = con.execute("PRAGMA database_list").fetchone()[2]
        for text in notices:
            bus.send(db, cfg["router"]["name"], text, WHO)
    return out


def _stall(p: dict, at, ready_h: float, draft_h: float) -> tuple[str, int] | None:
    commit = ((p.get("commits") or {}).get("nodes") or [{}])[-1].get("commit") or {}
    if not commit.get("committedDate"):
        return None
    quiet = int((at - parse_ts(commit["committedDate"])).total_seconds() // 3600)
    if p.get("isDraft"):
        return ("draft", quiet) if quiet >= draft_h else None
    why = []
    if (commit.get("statusCheckRollup") or {}).get("state") in ("FAILURE", "ERROR"):
        why.append("failing checks")
    threads = sum(1 for t in (p.get("reviewThreads") or {}).get("nodes") or [] if not t.get("isResolved"))
    if threads:
        why.append(f"{threads} unresolved thread(s)")
    if p.get("mergeable") == "CONFLICTING" or p.get("mergeStateStatus") == "DIRTY":
        why.append("conflicts")
    return (", ".join(why), quiet) if why and quiet >= ready_h else None


def pr_owners(con, at: dt.datetime):
    """A function from a pull request number to its owner, over one read of the rows and the bus. In order: the owner of
    the newest open row that asks for its merge (the first number in it); the last thread that sent "MERGE ASK ... #n" or "READY ... #n" in 7
    days, #n being the first number after those words; the owner of the newest open row whose title, then whose notes,
    name it. A thread that only waits for a pull request names it too, so a mention is the weakest sign."""
    rows = con.execute("SELECT * FROM items WHERE state IN ('open','waiting') AND owner IS NOT NULL "
                       "ORDER BY updated_utc DESC").fetchall()
    sent = []
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='messages'").fetchone():
        sent = con.execute("SELECT sender, text FROM messages WHERE at_utc >= ? AND sender != ? ORDER BY id DESC",
                           (fmt_s(at - dt.timedelta(days=7)), WHO)).fetchall()
    asks = [(s, m.group(1)) for s, text in sent if (m := re.search(r"(?:MERGE ASK|READY)\b[^#\n]{0,60}#(\d+)", text))]

    def owner(n: str) -> str | None:
        names = re.compile(rf"#{n}\b")
        return next((r["owner"] for r in rows if (r["tier"] or 0) > 0 and merge_prs(r)[:1] == [n]), None) \
            or next((s for s, asked in asks if asked == n), None) \
            or next((r["owner"] for r in rows if names.search(f"{r['title']} {r['ask'] or ''}")), None) \
            or next((r["owner"] for r in rows if names.search(r["notes"] or "")), None)
    return owner


def stalled(con, git, cfg, notify: bool = False) -> list[str]:
    """Our open pull requests that went quiet: out of draft and blocked (a failing check, an open review thread or a
    conflict) with no commit for ships.stalled_ready_hours, or a draft with none for ships.stalled_draft_hours. The
    merge-ready sweep saw only clean ones, so a blocked pull request dropped off every list until the owner asked
    about it. Hand-offs and pull requests carrying ships.parked_label are left out. With notify the Router gets one
    digest and each owner (see pr_owners) one line, once per pull request head a day."""
    s = cfg["ships"]
    prs = git.open_prs_detail(s.get("author") or "@me")
    if prs is None:
        return ["?? could not list open pull requests with gh"]
    skip = {str(k) for k, why in (s.get("handed_off") or {}).items() if str(why).strip()}
    parked = (s.get("parked_label") or "").lower()
    at = now()
    found = []
    for p in prs:
        labels = {(x.get("name") or "").lower() for x in (p.get("labels") or {}).get("nodes") or []}
        if str(p["number"]) in skip or (parked and parked in labels) or p.get("isInMergeQueue") or p.get("autoMergeRequest"):
            continue
        hit = _stall(p, at, s.get("stalled_ready_hours", 6), s.get("stalled_draft_hours", 24))
        if hit:
            found.append((p, *hit))
    if not found:
        return ["none: no open pull request of ours is blocked and quiet, and no draft is quiet"]
    con.execute("CREATE TABLE IF NOT EXISTS stalled_seen (key TEXT PRIMARY KEY)")
    owner = pr_owners(con, at)
    out, fresh, day = [], {}, f"{at:%Y-%m-%d}"
    for p, why, quiet in found:
        n = str(p["number"])
        who = owner(n)
        line = f"#{n} ({why}, quiet {quiet}h)"
        out.append(f"!! STALLED {line}: {p.get('title', '')[:80]} owner={who or 'unknown'}")
        key = f"{n}:{(p.get('headRefOid') or '')[:11]}:{day}"
        if notify and not con.execute("SELECT 1 FROM stalled_seen WHERE key=?", (key,)).fetchone():
            fresh.setdefault(who, []).append(line)
            con.execute("INSERT INTO stalled_seen (key) VALUES (?)", (key,))
    con.commit()
    if fresh:
        from . import bus
        db = con.execute("PRAGMA database_list").fetchone()[2]
        tail = ("Push the fix, answer the threads, or say on the pull request why it waits; hand it off in ships.handed_off "
                "or label it parked.")
        bus.send(db, cfg["router"]["name"], "STALLED: " + " | ".join(f"{w or 'no owner, assign one'}: " + "; ".join(v)
                                                                       for w, v in fresh.items()) + ". " + tail, WHO)
        for w, v in fresh.items():
            if w:
                bus.send(db, w, "STALLED, yours: " + "; ".join(v) + ". " + tail, WHO)
    return out


def main(argv=None, cfg=None, git=None) -> int:
    cfg = cfg or cfgmod.load()
    p = argparse.ArgumentParser(prog="factory ship", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("add"); s.add_argument("id"); s.add_argument("--title", required=True)
    s.add_argument("--prs", default=""); s.add_argument("--after-release", default=""); s.add_argument("--watch", default="")
    s.add_argument("--owner", default="", help="who follows it to users (default: the Router)")
    s = sub.add_parser("set", help="change an existing ship's fields; an unknown id is refused")
    s.add_argument("id")
    for flag in ("--title", "--prs", "--after-release", "--watch", "--owner"):
        s.add_argument(flag)
    s = sub.add_parser("ready"); s.add_argument("number")
    s = sub.add_parser("staged", help="record the staging check after merge")
    s.add_argument("id"); s.add_argument("--note", required=True, help="what ran on staging and what it showed")
    sub.add_parser("release-check", help="exit 1 while a merged ship has no staging check")
    s = sub.add_parser("launched"); s.add_argument("id"); s.add_argument("--watch-until")
    s = sub.add_parser("done"); s.add_argument("id")
    sub.add_parser("list")
    s = sub.add_parser("check"); s.add_argument("--rows", action="store_true")
    sub.add_parser("gate", help="re-check every merge ask on the owner's list; pull the ones that no longer pass")
    s = sub.add_parser("unasked", help="our clean, out-of-draft pull requests with no merge ask on the owner's list")
    s.add_argument("--notify", action="store_true", help="tell the Router, once per pull request head")
    s = sub.add_parser("stalled", help="our open pull requests that are blocked and quiet, and drafts that are quiet")
    s.add_argument("--notify", action="store_true", help="tell the Router and each owner, once per head a day")
    a = p.parse_args(argv)
    con = connect(cfg.db)
    t = fmt(now())
    if a.cmd == "check":
        git = git or Git(cfg["ships"]["repo"], cfg["ships"]["release_ref"])
        print("\n".join(check(con, git, a.rows, cfg["router"]["name"], cfg["ships"])))
        return 0
    if a.cmd == "release-check":
        git = git or Git(cfg["ships"]["repo"], cfg["ships"]["release_ref"])
        checked = check(con, git, rows=False, router=cfg["router"]["name"], ships_cfg=cfg["ships"])
        unread = [ln for ln in checked if ln.startswith("?? ")]
        bad = unstaged_ships(con, cfg["ships"])
        for ln in unread:
            print(ln)
        for s in bad:
            tag = "RELEASED WITHOUT STAGING CHECK" if s["stage"] in ("released", "watching") else "NOT STAGED"
            print(f"{tag}  {s['id']}: {s['title']}")
        if unread:
            print("release-check: could not read all ship pull requests from the code host")
            return 1
        print("release-check: " + ("name these in the release ask or stage them first" if bad else "every merged ship is staged"))
        return 1 if bad else 0
    if a.cmd == "gate":
        git = git or Git(cfg["ships"]["repo"], cfg["ships"]["release_ref"])
        print("\n".join(gate(con, git, cfg)))
        return 0
    if a.cmd == "unasked":
        git = git or Git(cfg["ships"]["repo"], cfg["ships"]["release_ref"])
        print("\n".join(unasked(con, git, cfg, a.notify)))
        return 0
    if a.cmd == "stalled":
        git = git or Git(cfg["ships"]["repo"], cfg["ships"]["release_ref"])
        print("\n".join(stalled(con, git, cfg, a.notify)))
        return 0
    if a.cmd == "ready":
        git = git or Git(cfg["ships"]["repo"], cfg["ships"]["release_ref"])
        res = _ready(git, a.number.lstrip("#"), cfg["ships"], cfg.get("shots", {}).get("dir", ""))
        if res is None:
            print(f"could not read pull request {a.number} with gh", file=sys.stderr)
            return 2
        lines, ok = res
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
        elif a.cmd == "set":
            changes = {k: v for k, v in (("title", a.title), ("prs", a.prs), ("after_release", a.after_release),
                                         ("watch", a.watch), ("owner", a.owner and a.owner.lower())) if v is not None}
            if not changes:
                print("nothing to set: give --title, --prs, --after-release, --watch or --owner", file=sys.stderr)
                return 2
            if "prs" in changes:
                row = con.execute("SELECT stage, prs FROM ships WHERE id=?", (a.id,)).fetchone()
                old_prs = [x.strip().lstrip("#") for x in row["prs"].split(",") if x.strip()]
                new_prs = [x.strip().lstrip("#") for x in changes["prs"].split(",") if x.strip()]
                if new_prs != old_prs:
                    if row["stage"] in ("released", "watching", "done"):
                        print(f"set {a.id}: ship is already {row['stage']}; register follow-up PRs as a new ship", file=sys.stderr)
                        return 2
                    changes.update({"stage": "building", "merged_utc": None, "staged_utc": None, "staged_note": ""})
            con.execute(f"UPDATE ships SET {', '.join(f'{k}=?' for k in changes)}, updated_utc=? WHERE id=?",
                        [*changes.values(), t, a.id])
        elif a.cmd == "staged":
            row = con.execute("SELECT stage FROM ships WHERE id=?", (a.id,)).fetchone()
            if row["stage"] == "building":
                print(f"staged {a.id}: not merged yet; the staging check comes after merge", file=sys.stderr)
                return 2
            if len(a.note.strip()) < 15:
                print("staged: --note must say what ran on staging and what it showed", file=sys.stderr)
                return 2
            con.execute("UPDATE ships SET stage=?, staged_utc=?, staged_note=?, updated_utc=? WHERE id=?",
                        ("staged" if row["stage"] == "merged" else row["stage"], t, a.note, t, a.id))
        elif a.cmd == "launched":
            until = (parse_when(a.watch_until) or "")[:10] or (dt.date.today() + dt.timedelta(days=cfg["ships"]["watch_days"])).isoformat()
            con.execute("UPDATE ships SET stage='watching', launched_utc=?, watch_until=?, updated_utc=? WHERE id=?", (t, until, t, a.id))
        else:
            con.execute("UPDATE ships SET stage='done', updated_utc=? WHERE id=?", (t, a.id))
    print(f"{a.cmd} {a.id}: ok")
    return 0
