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
the PR's line split and blocks a large one without a subtraction pass (see size.py). With ships.description set, it
blocks a description a person cannot read (see prtext.py). With ships.real_run on, every pull request that changes
production code needs a 'Real run:' line, shown beside the title (see realrun.py). With ships.outside_read on, a model
from another lab than the builder's reads the exact code and must pass before merge (see outsideread.py).

  factory ship add ID --title T --prs 12,13 --owner NAME --after-release "turn on the flag" --watch "daily users > 0"
  factory ship set ID [--prs 12,14] [--after-release ..] [--watch ..] [--title ..] [--owner ..]
  factory ship ready N [--reread]
  factory ship stack N        (needs ships.stacks = true: check every open layer of stack N bottom first, one ask up to the highest ready)
  factory ship hold N "why"   (a ready pull request waits: good for its head, ships.hold_days at most)
  factory ship staged ID --note "what ran on staging and what it showed"
  factory ship release-check
  factory ship launched ID [--watch-until +7d|YYYY-MM-DD]
  factory ship done ID | list | check [--rows]
  factory ship gate      (merge asks on the owner's list: pull the ones whose 'ready' no longer passes, close merged ones)
  factory ship unasked [--notify]   (clean, out-of-draft pull requests of ours that no merge ask covers)

With ships.try_merge, 'ready' also merges the head with today's base and runs ships.try_merge_command there. With
ships.required_checks_ran, it blocks a required check that was skipped, cancelled or never started. With
ships.open_unasked_after_hours, 'unasked' keeps naming each pull request until a merge ask or a hold decides it, and
puts a thread's unanswered ask on the owner's list itself.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import time

from . import agenttext, inherited, outsideread, proof, prtext, realrun, size, terms, tracker
from . import config as cfgmod
from .preready import findings
from .proof import local_only
from .timeutil import fmt, fmt_s, now, parse_ts, parse_when

WHO = "ship-check"
# How a thread's message that asks for a merge begins. A bare READY is a status word ("READY for review").
ASK_WORDS = r"\s*(?:MERGE ASK\b|READY(?=\s+to\s+merge\b|:|\s*#\d))"
PR_REF = re.compile(r"(?:#|/pull/)(\d+)\b")
HOLD_WORDS = r"\b(?:hold(?:s|ing)?|held|park(?:ed|ing)?|(?:sent|send|sending) back|not yet|do not merge|don't merge|withdr(?:aw|awn|awing|ew))\b"
NEAR = 60   # a hold word counts this close to the pull request's number; further off it is about something else
TRY_TIMEOUT_S = 900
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
        if not isinstance(page, list):
            raise ValueError("expected a JSON array page")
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

    def stacks(self) -> list[dict] | None:
        repo = self.slug()
        if not repo:
            return None
        rc, raw = self._run("gh", "api", "--paginate", f"repos/{repo}/stacks")
        if rc or not raw.strip():
            return None
        try:
            items = paged_json(raw)
        except (ValueError, TypeError):
            return None
        return items if all(isinstance(s, dict) for s in items) else None

    def _checks(self, number: str) -> list[dict] | None:
        args = ("gh", "pr", "checks", number, "--json", "name,bucket,link")
        if type(self)._run is Git._run:
            r = subprocess.run(args, cwd=self.repo, capture_output=True, text=True, timeout=60)
            rc, out, err = r.returncode, r.stdout.strip(), r.stderr
        else:
            rc, out = self._run(*args)
            err = ""
        if not out:
            return [] if (rc == 0 or "no checks reported" in err.lower()) else None
        try:
            cks = json.loads(out)
        except ValueError:
            return None
        return cks if isinstance(cks, list) else None

    def ready(self, number: str, patches: bool = False, reads: int = 4, wait_s: float = 15,
              known: dict | None = None, stack_bases: list[str] | None = None, stack: dict | None = None) -> dict | None:
        q = ("query($o:String!,$n:String!,$p:Int!){repository(owner:$o,name:$n){pullRequest(number:$p){"
             "state title body bodyHTML mergeable headRefOid baseRefName isDraft mergeStateStatus reviewThreads(first:100){nodes{isResolved}}}}}")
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
        cks = self._checks(number)
        if cks is None:
            return None
        checks = json.dumps([c["bucket"] for c in cks])
        file_list = self.pr_files(number)
        if file_list is None:
            return None
        pages = []
        if patches:  # the same list with each file's diff, for the agent-text check
            rc, raw = self._run("gh", "api", "--paginate", f"repos/{o}/{n}/pulls/{number}/files")
            if rc:
                return None
            pages = paged_json(raw)
        base, tested, extra = pr["baseRefName"], pr["baseRefName"], {}
        if pr.get("state", "OPEN") == "OPEN" and (stack is not None or (stack_bases is not None and base not in stack_bases)):
            found = stack if stack is not None else (None if (got := self.stacks()) is None else find_stack(got, number, stack_bases))
            extra = {"stack": found}
            tested = (found["base"] if number in found["prs"] else "") if found else ("" if (stack_bases and base not in stack_bases) or found is None else base)
        failing = [c for c in cks if c["bucket"] == "fail"]
        found_inh = inherited.verdicts(failing, self.required(repo, tested), set(file_list), known or {},
                                       lambda link: self.job_log(repo, link), lambda name: self.base_run(repo, tested, name)) if failing and tested else []
        return {"head": pr["headRefOid"][:11], "head_oid": pr["headRefOid"], "patches": pages, "base": base, "tested_on": tested, "draft": pr["isDraft"], "merge": pr["mergeStateStatus"],
                "state": pr.get("state", "OPEN"), "mergeable": pr.get("mergeable", ""),
                "open_threads": sum(not t["isResolved"] for t in pr["reviewThreads"]["nodes"]),
                "checks": json.loads(checks or "[]"), "runs": cks, "inherited": found_inh,
                "files": file_list, "title": pr.get("title") or "", "body": pr.get("body") or "", "body_html": pr.get("bodyHTML") or "", **extra}

    def _remote(self) -> str:
        first = self.ref.partition("/")[0]   # a remote's name, or the start of a local branch's
        return first if first in self._run("git", "remote")[1].split() else "origin"

    def pr_diff(self, number: str, base: str) -> dict | None:
        """Fetch the pull request and its base without touching any checkout; return head, base, files, diff, stat."""
        ns = f"refs/factory-read/{number}"
        try:
            if self._run("git", "fetch", "-q", "--no-tags", self._remote(),
                         f"+refs/heads/{base}:{ns}/base", f"+refs/pull/{number}/head:{ns}/head")[0]:
                return None
            rc_h, head = self._run("git", "rev-parse", f"{ns}/head")
            rc_b, merge_base = self._run("git", "merge-base", f"{ns}/head", f"{ns}/base")
            if rc_h or rc_b or not head or not merge_base:
                return None
            def run(*a):
                return subprocess.run(["git", *a], cwd=self.repo, capture_output=True, text=True, errors="replace", timeout=60)
            # diff-tree, not diff: a display setting (textconv, an ignored submodule) must not hide a change from the reader
            tree = lambda *a: run("diff-tree", "-r", "--ignore-submodules=none", *a, merge_base, head)
            f, d, s = tree("--name-only", "--no-renames", "-z"), tree("-M", "-p"), tree("-M", "--stat")
            return None if f.returncode or d.returncode or s.returncode else {
                "head": head, "base": merge_base, "files": [p for p in f.stdout.split("\0") if p], "diff": d.stdout, "stat": s.stdout}
        except (OSError, subprocess.SubprocessError):
            return None

    def try_merge(self, number: str, base: str, command: str, strip: str = "") -> list[str]:
        """Merge the pull request's head with today's base, apart from any checkout, and run command in the merged
        tree. The code host judged the pull request before the base moved. Lines for 'ship ready': a BLOCK when the
        two do not fit, a NOTE when that could not be tried, nothing when they fit. strip: see run_in."""
        ns = f"refs/factory-try/{os.getpid()}-{secrets.token_hex(4)}"   # this run's own, so two runs never clash

        def unchecked(why: str) -> list[str]:
            return [f"NOTE: not checked against today's {base}: {why}"]

        try:
            with tempfile.TemporaryDirectory(prefix="factory-try-") as tmp:
                tree = os.path.join(tmp, "merged")
                try:
                    if self._run("git", "fetch", "-q", "--no-tags", self._remote(), f"+refs/heads/{base}:{ns}/base",
                                 f"+refs/pull/{number}/head:{ns}/head")[0]:
                        return unchecked("git fetch failed")
                    rc, out = self._run("git", "merge-tree", "--write-tree", "--name-only", "--no-messages",
                                        f"{ns}/base", f"{ns}/head")
                    if rc == 1 and out:
                        files = out.splitlines()[1:]
                        return [f"BLOCK: conflicts with today's {base}: {', '.join(files[:5])}"]
                    if rc:
                        return unchecked("git could not merge them")
                    if not command:
                        return []
                    rc, commit = self._run("git", "-c", "user.name=factory", "-c", "user.email=factory@localhost",
                                           "commit-tree", out, "-p", f"{ns}/base", "-m", "try the merge")
                    if rc or self._run("git", "worktree", "add", "-q", "--detach", tree, commit)[0]:
                        return unchecked("git could not check out the merged tree")
                    rc, output = run_in(tree, command, os.path.join(tmp, "output"), strip)
                    if rc == 0:
                        return []
                    shown = [f"  {ln}" for ln in findings(output)]
                    if rc == 1:
                        return [f"BLOCK: does not fit today's {base}: ships.try_merge_command failed on the merged tree", *shown]
                    why = f"ran over {TRY_TIMEOUT_S} s" if rc is None else f"exited {rc}"
                    return unchecked(f"ships.try_merge_command {why}") + shown
                finally:
                    if os.path.exists(tree):
                        self._run("git", "worktree", "remove", "--force", tree)
                    for ref in (f"{ns}/base", f"{ns}/head"):
                        self._run("git", "update-ref", "-d", ref)
        except (OSError, subprocess.SubprocessError) as e:
            return unchecked(type(e).__name__)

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


def run_in(folder: str, command: str, log: str, strip: str = "") -> tuple[int | None, str]:
    """(exit code, output) of a shell command run in folder; the code is None when it ran over the time limit. Its
    whole process group ends with it, so nothing keeps running in a folder about to be removed. It does not get the
    variables whose names match strip, nor those that point git at another repository."""
    drop = re.compile(r"^GIT_(DIR|WORK_TREE|INDEX_FILE)$" + (f"|{strip}" if strip else ""))
    env = {k: v for k, v in os.environ.items() if not drop.search(k)}
    with open(log, "w+", encoding="utf-8", errors="replace") as out:
        p = subprocess.Popen(["bash", "-c", command], cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=out,
                             stderr=subprocess.STDOUT, start_new_session=True)
        try:
            rc = p.wait(TRY_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            rc = None
        finally:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass   # nothing of it is left
            p.wait()
        out.seek(0)
        return rc, out.read()


def not_run(runs: list[dict], required: set[str] | None, base: str) -> list[str]:
    """Checks that did not run on this head: a required one that was skipped, cancelled or never started, and any
    cancelled one that no other run of the same check passed. A push in the same moment as 'mark ready' can leave a pull request like this and still clean."""
    if required is None:
        return [f"BLOCK: not checked: {base}'s required checks could not be read; run again later"]
    passed = {c["name"] for c in runs if c["bucket"] == "pass"}
    missed = {f"{c['name']} (cancel)" for c in runs if c["bucket"] == "cancel" and c["name"] not in passed}
    for name in required:
        buckets = [c["bucket"] for c in runs if c["name"] == name] or ["never started"]
        if all(b in ("skipping", "cancel", "never started") for b in buckets):
            missed.add(f"{name} ({buckets[0]})")
    lines = [] if required else [f"NOTE: not checked: no ruleset on {base} names a required check; only cancelled ones are judged"]
    if required and not runs:   # an empty answer may also be a failed read, so do not say the checks were skipped
        return [f"BLOCK: not checked: the code host reports no check on this head; {base} requires {', '.join(sorted(required))}"]
    if missed:
        lines.append(f"BLOCK: checks that did not run on this head: {', '.join(sorted(missed))}. Skipped is not passed: "
                     "run them again and wait")
    return lines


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


def find_stack(stacks: list[dict], key: str, ci_bases: list[str], by_stack: bool = False) -> dict:
    """The open stack on one of ci_bases (any base when ci_bases is empty) that holds unmerged PR KEY, or with by_stack
    has number KEY itself; {} when there is none. Only landed layers (merged_at set) are skipped; a layer closed without
    merging ends prs and sets closed so it and every layer above it stay blocked."""
    for s in stacks:
        if not s["open"] or (ci_bases and s["base"]["ref"] not in ci_bases):
            continue
        unmerged = [p for p in s["pull_requests"] if not p.get("merged_at")]
        nums = [str(p["number"]) for p in unmerged]
        if (by_stack and str(s["number"]) == key and nums) or (not by_stack and key in nums):
            stop = next((i for i, p in enumerate(unmerged) if p["state"] != "open"), len(unmerged))
            return {"number": str(s["number"]), "base": s["base"]["ref"], "prs": nums[:stop],
                    "rest": nums[stop:], "closed": nums[stop] if stop < len(unmerged) else ""}
    return {}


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
    # CI often runs its test workflows only on pull requests into a few branches. A pull request on another feature branch then
    # shows a short, all-green rollup: its tests never ran. In a stack the code host tests every layer as if it went into the
    # stack's base (docs.github.com, stacked pull requests).
    st = d.get("stack", {})
    if st is None:
        lines.append("BLOCK: not checked: the code host's stacks could not be read; run again later")
    elif st and st.get("closed") and number not in st["prs"]:
        lines.append(f"BLOCK: stack {st['number']} has #{st['closed']} closed without merging below #{number}; reopen or rebase it")
    elif (ci_bases and d.get("base") and d["base"] not in ci_bases) or (st and d.get("base") and d["base"] != st["base"]):
        if st:
            lines.append(f"STACK {st['number']}, bottom first: {' '.join('#' + p for p in st['prs'])}, into {st['base']}. "
                         f"One ask for all of them: 'factory ship stack {st['number']}'")
        else:
            lines.append(f"BLOCK: base is {d['base']}, not {' or '.join(ci_bases)}: CI does not test pull requests into this base. "
                         "Retarget it once the one below merges" + (", or link the two as a stack" if "stack" in d else ""))
    if d["open_threads"]:
        lines.append(f"BLOCK: {d['open_threads']} unresolved review thread(s)")
    if counts.get("pending"):
        lines.append("BLOCK: checks still running")
    if counts.get("fail"):
        found = d.get("inherited")
        if not found:  # nothing judged the failures: they are this pull request's
            if not (st is None and not d.get("tested_on")):
                lines.append("BLOCK: checks failing")
        else:
            lines += [line for _, line in found]
    if d["merge"] == "DIRTY" or d.get("mergeable") == "CONFLICTING":
        lines.append("BLOCK: conflicts with the base branch")
    if "UNKNOWN" in (d["merge"], d.get("mergeable")):
        lines.append("BLOCK: merge state unknown: GitHub has not computed mergeability; run again later")
    if "required" in d and not d["draft"]:
        lines += not_run(d.get("runs", []), d["required"], d.get("tested_on") or d.get("base") or "the base")
    lines += d.get("try_merge", [])
    lines += pair_blocks(d, pairs or [])
    if proof_cfg:
        lines += (proof.check(d.get("files", []), d.get("body", ""), proof_cfg)
                  + proof.borrowed(number, d.get("body", ""), proof_cfg, shots_dir=shots_dir))
    if proof_cfg and proof_cfg.get("real_run"):
        lines += realrun.check(d.get("files") or [], d.get("body") or "", proof_cfg, title=d.get("title") or "")
    if proof_cfg and proof_cfg.get("description"):
        lines += prtext.check(d.get("title", ""), d.get("body_html", ""), proof_cfg["description"])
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


def _ready(git, number: str, ships_cfg: dict, shots_dir: str = "", strip: str = "",
           cfg=None, start_read: bool = False, reread: bool = False, stack: dict | None = None) -> tuple[list[str], bool] | None:
    """One shared ready check for both 'ship ready' and 'ship gate', so both make the same decision."""
    text_cfg = ships_cfg if ships_cfg.get("agent_text_paths") else None
    extra = {"stack": stack} if stack is not None else {}
    if ships_cfg.get("stacks"):
        extra["stack_bases"] = ships_cfg.get("ci_bases", [])
    d = git.ready(number, patches=bool(text_cfg or ships_cfg.get("size") or ships_cfg.get("terms")),
                  known=ships_cfg.get("known_base_failures", {}), **extra)
    if d is None:
        return None
    target = d.get("tested_on", d.get("base"))
    if not d["draft"] and d.get("state", "OPEN") == "OPEN" and target:
        if ships_cfg.get("required_checks_ran"):
            d["required"] = git.required(git.slug(), target)
        if ships_cfg.get("try_merge") and d["merge"] != "DIRTY" and d.get("mergeable") != "CONFLICTING":
            d["try_merge"] = git.try_merge(number, target, ships_cfg.get("try_merge_command", ""), strip)
    lines, ok = ready_report(number, d, ships_cfg.get("pairs", []), ships_cfg.get("ci_bases", []), text_cfg, ships_cfg, shots_dir)
    if ships_cfg.get("outside_read") and cfg is not None and d.get("state", "OPEN") == "OPEN":
        lines += outsideread.check(cfg, number, d, git, start=bool(start_read and ok), reread=reread)
        ok = not any(x.startswith("BLOCK") for x in lines)
    return lines, ok


def stack_ready(git, key: str, cfg) -> tuple[list[str], int]:
    """The layers of an open stack, bottom first, by the bar of 'ship ready', up to the first that fails; one ask for those that pass."""
    s = cfg["ships"]
    if not s.get("stacks"):
        return ["stacks are off (ships.stacks)"], 2
    stacks = git.stacks()
    if stacks is None:
        return ["the code host's stacks could not be read"], 2
    stack = find_stack(stacks, key, s.get("ci_bases", []), by_stack=True)
    if not stack:
        return [f"no open stack #{key} on {' or '.join(s.get('ci_bases', [])) or 'any base'}"], 2
    head = f"STACK {stack['number']}, bottom first: {' '.join('#' + p for p in stack['prs'] + stack['rest'])}, into {stack['base']}."
    out, ready, carried, code = [head], [], [], 0
    for p in stack["prs"]:
        res = _ready(git, p, s, cfg.get("shots", {}).get("dir", ""), cfg["runs"]["strip_env"], cfg=cfg, start_read=True, stack=stack)
        lines, ok = res or ([f"BLOCK: could not read pull request {p} with gh"], False)
        lines = [ln for ln in lines if not ln.startswith("STACK ")]
        out += [f"== #{p}", *lines]
        if not ok:
            code = 1 if res else 2
            break
        ready.append(p)
        for ln in lines:
            if ln.startswith(inherited.PREFIX) and (h := ln.split(" (")[0]) not in carried:
                carried.append(h)
    rest = stack["prs"][len(ready):] + stack["rest"]
    if rest:
        why = f" (#{stack['closed']} closed without merging)" if stack["closed"] and len(ready) == len(stack["prs"]) else ""
        if stack["closed"] and not stack["prs"]:
            out.append(f"BLOCK: stack {stack['number']} has #{stack['closed']} closed without merging; reopen or rebase it")
        out.append("NOT YET: " + " ".join(f"#{x}" for x in rest) + why)
        code = code or 1
    if ready:
        tail = "".join(f" {h}." for h in carried)
        out.append(f"MERGE ASK stack {stack['number']}: {', '.join('#' + p for p in ready)}. Merge the top one, #{ready[-1]}; the ones below land with it, in order.{tail}")
    return out, code


def connect(db):
    con = tracker.connect(db)
    con.execute(SCHEMA)
    have = [r[1] for r in con.execute("PRAGMA table_info(ships)")]
    if "owner" not in have:
        con.execute("ALTER TABLE ships ADD COLUMN owner TEXT NOT NULL DEFAULT ''")
    if "staged_utc" not in have:
        con.execute("ALTER TABLE ships ADD COLUMN staged_utc TEXT")
        con.execute("ALTER TABLE ships ADD COLUMN staged_note TEXT NOT NULL DEFAULT ''")
    con.execute("CREATE TABLE IF NOT EXISTS ship_holds (pr TEXT PRIMARY KEY, head TEXT NOT NULL, at_utc TEXT NOT NULL, why TEXT NOT NULL)")
    con.execute("CREATE TABLE IF NOT EXISTS ship_state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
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
STACK_ASK = re.compile(r"\bMERGE ASK stack (\d+):([^\n.]*)")


def merge_prs(row) -> list[str]:
    """The pull requests a tracker row asks the owner to merge: a 'merge-N' id, or a PR number beside 'merge' or
    'queue'. A row that only mentions a merged pull request is not a merge ask."""
    text = f"{row['title']}\n{row['ask'] or ''}"
    nums = PR_NUM.findall(text)
    if row["id"].startswith("merge-"):
        return nums or re.findall(r"^merge-(\d+)", row["id"])
    return nums if MERGE_WORD.search(text) else []


OPENED = "this row opened by itself after"


def missing_lines(lines: list[str], text: str) -> list[str]:
    """Each let-through failure line, up to its ' (', must be in the ask: an ask that rests on one never says 'green'."""
    heads = [ln.split(" (")[0] for ln in lines if ln.startswith(inherited.PREFIX)]
    missing = [h for h in heads if h not in text]
    if OPENED in text:   # we copied the proof into this ask: when the description now says something else, the owner must not read the old one

        def plain(words: str) -> str:
            return " ".join(re.sub(r"#(?=\d)", "", words).split())

        missing += [ln for ln in lines if ln.startswith(realrun.PREFIX)
                    and not re.search(re.escape(plain(ln).rstrip(".")) + r"\. \S+ asked on \d{4}-", plain(text))]
    return missing


def gate(con, git, cfg) -> list[str]:
    """Merge asks stay on the owner's list only while 'ship ready' passes on the pull request's current head. A new
    push or a new thread takes the row off (tier 0, waiting) and tells its owner; a merged pull request closes it."""
    out, notices = [], []
    s = cfg["ships"]
    all_stacks, stacks_read = None, False
    orig_stacks = getattr(git, "stacks", None)

    def cached_stacks():
        nonlocal all_stacks, stacks_read
        if not stacks_read:
            all_stacks, stacks_read = orig_stacks(), True
        return all_stacks

    if s.get("stacks") and orig_stacks is not None:
        git.stacks = cached_stacks
    try:
        for r in con.execute("SELECT * FROM items WHERE tier > 0 AND state IN ('open','waiting')").fetchall():
            prs = merge_prs(r)
            if not prs:
                continue
            states = {p: git.pr(p)[0] for p in prs}
            text = f"{r['title']}\n{r['ask'] or ''}"
            stack_match = STACK_ASK.search(text)
            named_list = PR_NUM.findall(stack_match.group(2)) if stack_match else []
            named = set(named_list)
            closed_prs = [p for p, st in states.items() if st == "CLOSED" and p in named]
            if not closed_prs and all(st in ("MERGED", "CLOSED") for st in states.values()) and "MERGED" in states.values():
                merged = ", ".join(f"#{p}" for p, st in states.items() if st == "MERGED")
                tracker.close(con, r["id"], WHO, "done", f"merged on GitHub: {merged}")
                con.commit()
                out.append(f"DONE {r['id']}: {merged} merged")
                continue
            open_prs = [p for p, st in states.items() if st not in ("MERGED", "CLOSED")]
            stale_why = ""
            stacks_unreadable_label = ""
            if s.get("stacks") and stack_match and open_prs and not closed_prs:
                got = cached_stacks()
                if got is None:
                    stacks_unreadable_label = f"stack {stack_match.group(1)}"
                else:
                    st = find_stack(got, stack_match.group(1), s.get("ci_bases", []), by_stack=True)
                    top = named_list[-1]
                    if st and top in st["prs"]:
                        extra = [x for x in st["prs"][:st["prs"].index(top) + 1] if x not in named]
                        if extra:
                            stale_why = f"stack {stack_match.group(1)} now includes unchecked layer(s) {', '.join('#' + x for x in extra)}; run 'factory ship stack {stack_match.group(1)}'"
            pulled = False
            for p in open_prs + closed_prs:
                if stale_why:
                    res = ([f"BLOCK: {stale_why}"], False)
                elif p in closed_prs:
                    res = (["BLOCK: closed, not open"], False)
                else:
                    p_stack = (find_stack(all_stacks, p, s.get("ci_bases", []))
                               if s.get("stacks") and stacks_read and all_stacks is not None else None)
                    res = _ready(git, p, s, cfg.get("shots", {}).get("dir", ""), cfg["runs"]["strip_env"], cfg=cfg, stack=p_stack)
                if res is None:
                    out.append(f"?? {r['id']} #{p}: could not read it with gh; left on the list")
                    continue
                lines, ok = res
                missing = missing_lines(lines, text)
                if ok and not missing:
                    out.append(f"ok   {r['id']} #{p}")
                    continue
                why = [x[7:] for x in lines if x.startswith("BLOCK: ")] + [f"the ask does not carry {m!r}" for m in missing]
                if why == ["not checked: the code host's stacks could not be read; run again later"]:
                    if not stacks_unreadable_label:
                        stacks_unreadable_label = f"stack {stack_match.group(1)}" if stack_match else f"#{p}"
                    continue
                tracker.set_fields(con, r["id"], WHO, {"tier": 0, "state": "waiting"},
                                   note=f"off the owner's list: 'ship ready {p}' no longer passes: {'; '.join(why)[:600]}")
                con.commit()
                if r["owner"]:
                    notices.append((r["owner"], f"MERGE GATE: {r['id']} came off the owner's list: #{p} {'; '.join(why)[:300]}. "
                                                f"Fix it, then put the ask back."))
                out.append(f"PULLED {r['id']} #{p}")
                pulled = True
                break
            if not pulled and stacks_unreadable_label:
                out.append(f"?? {r['id']} {stacks_unreadable_label}: could not read stacks with gh; left on the list")
    finally:
        if s.get("stacks") and orig_stacks is not None:
            git.stacks = orig_stacks
    con.commit()
    if notices:
        from . import bus
        db = con.execute("PRAGMA database_list").fetchone()[2]
        for owner, text in notices:
            bus.send(db, owner, text, WHO)
    return out or ["merge gate: no merge asks on the owner's list"]




def _state(con, key: str, value: str | None = None) -> str | None:
    """One remembered fact of the sweep; with a value, it is stored first."""
    if value is not None:
        con.execute("INSERT OR REPLACE INTO ship_state (key, value) VALUES (?, ?)", (key, value))
        con.commit()
    row = con.execute("SELECT value FROM ship_state WHERE key=?", (key,)).fetchone()
    return row and row[0]


def hold(con, git, cfg, number: str, why: str, at: dt.datetime | None = None) -> tuple[int, str]:
    """Write why a ready pull request waits. It counts for the head it has now, ships.hold_days at most."""
    if not why.strip():
        return 2, "hold: say why it waits"
    prs = git.open_prs(cfg["ships"].get("author") or "@me")
    if prs is None:
        return 2, "not checked: could not list open pull requests with gh; nothing held"
    head = next(((p.get("headRefOid") or "")[:11] for p in prs if str(p["number"]) == number), None)
    if head is None:
        return 1, f"no open pull request #{number} of ours"
    con.execute("INSERT OR REPLACE INTO ship_holds (pr, head, at_utc, why) VALUES (?, ?, ?, ?)",
                (number, head, fmt_s(at or dt.datetime.now(dt.UTC)), " ".join(why.split())))
    con.commit()
    return 0, f"held #{number} at head {head} for {cfg['ships'].get('hold_days', 3)} days at most"


def _held(con, number: str, head: str, at: dt.datetime, days: float) -> str | None:
    row = con.execute("SELECT head, at_utc, why FROM ship_holds WHERE pr=?", (number,)).fetchone()
    return row["why"] if row and row["head"] == head and at - parse_ts(row["at_utc"]) < dt.timedelta(days=days) else None


def unasked(con, git, cfg, notify: bool = False, at: dt.datetime | None = None) -> list[str]:
    """Our open pull requests that are out of draft and clean on the code host (mergeable, required checks passed),
    not set to merge or queued already, and named by no merge ask on the owner's list. A thread marked one ready and
    moved on, its checks passed minutes later, and nothing told the Router: the owner found it by asking. With
    notify, the Router hears once per pull request head, so a new push asks again. ships.handed_off lists pull
    requests someone else now owns ({number = "why"}); one with a 'ship hold' is listed as held. With
    ships.open_unasked_after_hours set, see _decide."""
    s = cfg["ships"]
    at = at or dt.datetime.now(dt.UTC)
    after = s.get("open_unasked_after_hours") or 0
    since = (_state(con, "unasked_since") or _state(con, "unasked_since", fmt_s(at))) if after else None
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
    held, rest = [], []
    for p in found:
        n = str(p["number"])
        why = _held(con, n, (p.get("headRefOid") or "")[:11], at, s.get("hold_days", 3))
        if why:
            held.append(f"held: #{n} {p.get('title', '')[:60]}: {why[:160]}")
        else:
            rest.append(p)
    if after:
        return _decide(con, git, cfg, rest, {str(p["number"]) for p in prs}, parse_ts(since), notify, at) + held
    con.execute("CREATE TABLE IF NOT EXISTS unasked_seen (pr TEXT PRIMARY KEY, head TEXT NOT NULL)")
    out, notices = [], []
    for p in rest:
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
    return out + held


def _thread_asks(con, router: str, ours: set[str], said: list) -> dict[str, list[tuple]]:
    """Each pull request's merge asks in said, oldest first, as (message id, time, sender, text). An ask is a thread's
    message to the Router that begins as ASK_WORDS says. It is for the first number after those words, and no other:
    when that one is not an open pull request of ours, the message asks for nothing here."""
    out: dict[str, list[tuple]] = {}
    for m in said:
        mid, sender, text = m["id"], m["sender"], m["text"]
        words = re.match(ASK_WORDS, text)
        if not words or m["recipient"] != router.lower() or sender.lower() == router.lower():
            continue
        for ref in PR_REF.finditer(text, words.end()):
            n = ref[1]
            if (n not in ours and int(n) < mid and re.search(r"\bre\s*$", text[:ref.start()], re.IGNORECASE)
                    and con.execute("SELECT 1 FROM messages WHERE id=?", (int(n),)).fetchone()):
                continue   # "re #12" names an earlier bus message
            if n in ours:
                out.setdefault(n, []).append((mid, parse_ts(m["at_utc"]), sender, text))
            break
    return out


def _after_hold(con, number: str, asks: list[tuple], router: str, said: list) -> tuple[list[tuple], str | None]:
    """The asks sent after the newest hold of the pull request: a 'ship hold', or a hold word beside its number from an
    asking thread or the Router. With none left, also why."""
    names = {router.lower(), *(a[2].lower() for a in asks)}
    held = con.execute("SELECT at_utc, why FROM ship_holds WHERE pr=?", (number,)).fetchone()
    if held:
        asks = [a for a in asks if a[1] > parse_ts(held["at_utc"])]
        if not asks:
            return [], f"held before: {held['why'][:80]}"
    name = rf"(?:#|/pull/){number}\b"
    near = re.compile(rf"{name}.{{0,{NEAR}}}{HOLD_WORDS}|{HOLD_WORDS}.{{0,{NEAR}}}{name}", re.IGNORECASE | re.DOTALL)
    own = {a[0] for a in asks}   # an ask may speak of the hold that ended
    word = next((m for m in reversed(said) if m["id"] not in own and m["sender"].lower() in names and near.search(m["text"])), None)
    if word:
        asks = [a for a in asks if a[0] > word["id"]]
    return asks, None if asks else f"message {word['id']} from {word['sender']} speaks of a hold"


def _dealt_with(con, number: str) -> str | None:
    """Why the tracker says a row must not open by itself, or None."""
    for r in con.execute("SELECT * FROM items").fetchall():
        if number in merge_prs(r) or (r["id"].startswith("merge-") and number in r["id"].split("-")):
            return f"row {r['id']} exists and is not on the list"
        if r["answered_utc"] and number in PR_REF.findall(" ".join(r[k] or "" for k in ("title", "ask", "link", "answer"))):
            return f"the owner answered row {r['id']} about it"
    return None


def _open_ask(con, git, cfg, number: str, title: str, first: dt.datetime, sender: str, text: str) -> str | None:
    """Put the merge ask on the owner's list in the asker's words. Returns why it did not."""
    res = _ready(git, number, cfg["ships"], cfg.get("shots", {}).get("dir", ""), cfg["runs"]["strip_env"], cfg=cfg)
    if res is None:
        return "not checked: could not read it with gh"
    lines, ok = res
    if not ok:
        return "'ship ready' does not pass: " + next((x[7:] for x in lines if x.startswith("BLOCK: ")), "")[:120]
    if cfg["ships"].get("stacks") and (stack := next((x for x in lines if x.startswith("STACK ")), "")):
        n = stack.split(",", 1)[0].removeprefix("STACK ").strip()
        return f"upper layer of stack {n}: run 'factory ship stack {n}'"

    def alone(words: str) -> str:   # the merge gate takes every other #number in a merge row for one to check
        return re.sub(rf"#(?!{number}\b)(?=\d)", "", " ".join(words.split()))

    title = f"Merge #{number}: {alone(title)}"
    claim = next((x for x in lines if x.startswith(realrun.PREFIX)), "")
    claimed = f" {alone(claim).rstrip('.')}." if claim else ""
    carried = "".join(f" {x.split(' (')[0]}." for x in lines if x.startswith(inherited.PREFIX))   # the gate wants these
    ask = (f"{title}.{claimed} {sender} asked on {first:%Y-%m-%d %H:%M}Z; {OPENED} "
           f"{cfg['ships']['open_unasked_after_hours']} h. In {sender}'s words: {alone(text)}{carried}")
    try:
        tracker.add(con, f"merge-{number}", WHO, title, kind="ask", tier=2, owner=sender.lower(), ask=ask,
                    pick=f"Merge #{number}", waits_on=f"{cfg['owner']['name']}: merge #{number}")
    except tracker.TrackerError:   # added while 'ship ready' ran
        return f"row merge-{number} was added meanwhile"
    con.commit()
    return None


def _fit(items: list[str], room: int) -> str:
    """As many items as fit in room characters, then how many were left out."""
    for k in range(len(items), -1, -1):
        left = f"; and {len(items) - k} more (factory ship unasked)" if k < len(items) else ""
        text = "; ".join(items[:k]) + left
        if len(text) <= room:
            break
    return text


def _decide(con, git, cfg, found: list[dict], ours: set[str], since: dt.datetime, notify: bool, at: dt.datetime) -> list[str]:
    """What becomes of each ready pull request that is off the list and not held. A thread's merge ask that is
    ships.open_unasked_after_hours old goes on the owner's list by itself, unless the pull request was held after it, a
    row or an answer is about it, or the ask is older than the setting. The rest are named to the Router in one message,
    at once when one joins them and again after that many hours, until a row or a hold decides each: a reply on the bus
    decides nothing. Without notify nothing is opened or sent."""
    from . import bus
    con.executescript(bus.SCHEMA)
    s, router = cfg["ships"], cfg["router"]["name"]
    every = dt.timedelta(hours=s["open_unasked_after_hours"])
    said = con.execute("SELECT * FROM messages WHERE at_utc >= ? AND sender != ? ORDER BY id",
                       (fmt_s(at - dt.timedelta(days=14)), WHO)).fetchall()
    asks = _thread_asks(con, router, ours, said)
    opened, waiting = [], []
    for p in found:
        n = str(p["number"])
        short = f"#{n} {p.get('title', '')[:70]}"
        if local_only([f.get("path", "") for f in p.get("files") or []], s.get("local_paths") or []):
            short += " (local-only, needs no spec)"
        mine = asks.get(n)
        if not mine:
            waiting.append((at, n, f"{short} (no merge ask from a thread)"))
            continue
        recent = [a for a in mine if a[1] >= since]   # an old ask sent again counts from the new one
        live, note = _after_hold(con, n, recent, router, said) if recent else ([], "asked before this was switched on")
        first, (_, _, sender, text) = (live or recent or mine)[0][1], mine[-1]
        hours = int((at - first).total_seconds() // 3600)
        note = note or _dealt_with(con, n)
        if note is None and at - first >= every and notify:
            note = _open_ask(con, git, cfg, n, p.get("title", ""), first, sender, text)
            if note is None:
                opened.append(f"#{n} ({sender}, asked {hours} h ago)")
                continue
        waiting.append((first, n, f"{short} ({sender}, asked {hours} h ago{'; ' + note if note else ''})"))
    waiting.sort(key=lambda w: w[0])
    undecided = [n for _, n, _ in waiting]
    waiting = [w for _, _, w in waiting]
    out = [f"!! OPENED ON THE OWNER'S LIST: {x}" for x in opened] + [f"!! READY, NOT ON THE LIST: {w}" for w in waiting]
    new = set(undecided) - set((_state(con, "unasked_named") or "").split())
    if notify and (opened or (waiting and (new or at - parse_ts(_state(con, "unasked_told")) >= every))):
        room = cfg["bus"]["max_chars"]
        text = ""
        if opened:
            text = (f"PUT ON THE OWNER'S LIST, nobody had decided in {s['open_unasked_after_hours']} h. Read each ask and make it "
                    f"plain, or take it off with a reason: {_fit(opened, room // 4)}. ")
        if waiting:
            text += (f"MERGE-READY AND NOT ON THE OWNER'S LIST ({len(waiting)}). A reply on the bus settles none. For each, run "
                     "'factory ship ready N' and put its merge ask on the list, or write why it waits: "
                     f"factory ship hold N \"why\" (for that head, {s.get('hold_days', 3)} days at most). Oldest ask first: ")
            text += _fit(waiting, room - len(text))
        bus.send(con.execute("PRAGMA database_list").fetchone()[2], router, text, WHO, max_chars=room)
        _state(con, "unasked_told", fmt_s(at))
        _state(con, "unasked_named", " ".join(undecided))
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
    the newest open row that asks for its merge; the last thread whose message began "MERGE ASK" or "READY" in 7
    days, #n being the first number after those words; the owner of the newest open row whose title, then whose notes,
    name it. A thread that only waits for a pull request names it too, so a mention is the weakest sign."""
    rows = con.execute("SELECT * FROM items WHERE state IN ('open','waiting') AND owner IS NOT NULL "
                       "ORDER BY updated_utc DESC").fetchall()
    sent = []
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='messages'").fetchone():
        sent = con.execute("SELECT sender, text FROM messages WHERE at_utc >= ? AND sender != ? ORDER BY id DESC",
                           (fmt_s(at - dt.timedelta(days=7)), WHO)).fetchall()
    asks = [(s, m.group(1)) for s, text in sent if (m := re.match(r"\s*(?:MERGE ASK|READY)\b[^#\n]{0,60}#(\d+)", text))]

    def owner(n: str) -> str | None:
        names = re.compile(rf"#{n}\b")
        return next((r["owner"] for r in rows if (r["tier"] or 0) > 0 and n in merge_prs(r)), None) \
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
    s.add_argument("--reread", action="store_true", help="retry a failed outside read on this head")
    s = sub.add_parser("stack", help="check every open layer of a code-host stack bottom first, one ask up to the highest ready")
    s.add_argument("number", help="stack number")
    s = sub.add_parser("hold", help="write why a ready pull request waits, for its head, ships.hold_days at most")
    s.add_argument("number"); s.add_argument("why")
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
    if a.cmd == "hold":
        git = git or Git(cfg["ships"]["repo"], cfg["ships"]["release_ref"])
        code, said = hold(con, git, cfg, a.number.lstrip("#"), a.why)
        print(said, file=sys.stderr if code else sys.stdout)
        return code
    if a.cmd == "stalled":
        git = git or Git(cfg["ships"]["repo"], cfg["ships"]["release_ref"])
        print("\n".join(stalled(con, git, cfg, a.notify)))
        return 0
    if a.cmd == "ready":
        git = git or Git(cfg["ships"]["repo"], cfg["ships"]["release_ref"])
        res = _ready(git, a.number.lstrip("#"), cfg["ships"], cfg.get("shots", {}).get("dir", ""), cfg["runs"]["strip_env"], cfg=cfg, start_read=True, reread=a.reread)
        if res is None:
            print(f"could not read pull request {a.number} with gh", file=sys.stderr)
            return 2
        lines, ok = res
        print("\n".join(lines))
        return 0 if ok else 1
    if a.cmd == "stack":
        lines, code = stack_ready(git or Git(cfg["ships"]["repo"], cfg["ships"]["release_ref"]), a.number.lstrip("#"), cfg)
        print("\n".join(lines))
        return code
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
