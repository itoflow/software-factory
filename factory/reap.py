"""Worktree reaper: list, and with --apply remove, git worktrees nobody needs. No model call.

Agents open a worktree per task and rarely remove it. Each one holds a full
checkout plus build output, and together they fill the disk. A worktree is
removed only when every check passes:

  - it is not the main checkout and is not locked;
  - git status shows no changes, tracked or untracked;
  - its HEAD is on a remote branch (nothing exists only here);
  - no thread in threads.tsv uses it, no tmux pane sits in it, and no process
    has its working folder inside it;
  - its branch has pull requests and all are merged or closed, or it has none
    and its last commit is older than reap.min_age_days.

Removal re-checks the worktree first, then runs 'git worktree remove' (no
--force: git itself refuses a dirty tree) and 'git branch -d' (refuses an
unmerged branch). Remote branches are never touched.

  factory reap [--apply] [--repo DIR ...]

Default is a dry run. Repos: --repo, else reap.repos, else ships.repo.
Cron, once a day:  8 3 * * * FACTORY_HOME=... factory reap --apply >> <home>/reap.log 2>&1
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from pathlib import Path

from . import config as cfgmod

DAY = 86400


def git(repo, *args, timeout=60) -> tuple[int, str]:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=timeout,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"})
    return r.returncode, r.stdout


def worktrees(repo) -> list[dict]:
    rc, out = git(repo, "worktree", "list", "--porcelain")
    rows, cur = [], {}
    for line in out.splitlines() + [""]:
        if not line:
            if cur:
                rows.append(cur)
            cur = {}
            continue
        k, _, v = line.partition(" ")
        cur[k] = v or True
    return rows


def gh_prs(repo, branch: str) -> list[str] | None:
    """States of every pull request whose head is this branch, or None when gh can't tell."""
    r = subprocess.run(["gh", "pr", "list", "--head", branch, "--state", "all", "--json", "state", "-q", "[.[].state]"],
                       cwd=str(repo), capture_output=True, text=True, timeout=60)
    return None if r.returncode else json.loads(r.stdout or "[]")


def busy_paths(cfg) -> set[Path]:
    """Folders in use: thread folders, tmux pane folders, and every process's working folder."""
    paths: set[Path] = set()
    if cfg.threads_file.exists():
        from .threads import load_threads
        paths |= {Path(os.path.expanduser(t.cwd)).resolve() for t in load_threads(cfg.threads_file) if t.cwd not in ("", "-")}
    for cmd in (["tmux", "list-panes", "-a", "-F", "#{pane_current_path}"], ["lsof", "-a", "-d", "cwd", "-Fn"]):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            continue
        for line in r.stdout.splitlines():
            p = line[1:] if cmd[0] == "lsof" and line.startswith("n") else (line if cmd[0] == "tmux" else "")
            if p.startswith("/"):
                paths.add(Path(p).resolve())
    return paths


def reasons_to_keep(repo, row: dict, busy: set[Path], min_age_days: int, prs_fn, now: float) -> list[str]:
    path = Path(row["worktree"]).resolve()
    why = []
    if "locked" in row:
        why.append("locked")
    if not path.is_dir():
        return why + ["checkout missing ('git worktree prune' clears it)"]
    rc, status = git(path, "status", "--porcelain", "--untracked-files=all")
    if rc or status.strip():
        why.append("local changes" if not rc else "git status failed")
    head = row.get("HEAD", "")
    rc, remote = git(repo, "branch", "-r", "--contains", head) if head else (1, "")
    if rc or not remote.strip():
        why.append("HEAD is on no remote branch")
    if any(b == path or path in b.parents for b in busy):
        why.append("in use by a thread, pane or process")
    branch = str(row.get("branch", "")).removeprefix("refs/heads/")
    if not branch:
        why.append("detached HEAD")
        return why
    states = prs_fn(repo, branch)
    if states is None:
        why.append("pull request state unknown")
    elif any(s not in ("MERGED", "CLOSED") for s in states):
        why.append("open pull request")
    elif not states:
        rc, ct = git(repo, "log", "-1", "--format=%ct", head)
        if rc or now - int(ct.strip() or now) < min_age_days * DAY:
            why.append(f"no pull request and a commit in the last {min_age_days} days")
    return why


def reap(cfg, repos, apply=False, prs_fn=gh_prs, busy_fn=None, now=None) -> list[str]:
    now = now or time.time()
    busy_fn = busy_fn or (lambda: busy_paths(cfg))
    days = cfg["reap"]["min_age_days"]
    out = []
    for repo in repos:
        repo = Path(os.path.expanduser(repo)).resolve()
        git(repo, "fetch", "-q", "--prune", timeout=120)
        rows = worktrees(repo)
        busy = busy_fn()
        for row in rows[1:]:  # the first row is the main checkout
            keep = reasons_to_keep(repo, row, busy, days, prs_fn, now)
            name = row["worktree"]
            if keep:
                out.append(f"KEEP   {name}: {'; '.join(keep)}")
                continue
            if not apply:
                out.append(f"WOULD REMOVE {name}")
                continue
            fresh = next((r for r in worktrees(repo) if r["worktree"] == name), None)
            if fresh is None or fresh.get("HEAD") != row.get("HEAD") or reasons_to_keep(repo, fresh, busy_fn(), days, prs_fn, now):
                out.append(f"KEEP   {name}: changed since the first look")
                continue
            rc, _ = git(repo, "worktree", "remove", name, timeout=240)
            if rc:
                out.append(f"KEEP   {name}: git refused to remove it")
                continue
            branch = str(row.get("branch", "")).removeprefix("refs/heads/")
            rc, _ = git(repo, "branch", "-d", "--", branch)
            out.append(f"REMOVED {name}" + ("" if rc == 0 else f" (kept branch {branch}: git called it unmerged)"))
    return out or ["no worktrees besides the main checkout"]


def main(argv=None, cfg=None) -> int:
    cfg = cfg or cfgmod.load()
    p = argparse.ArgumentParser(prog="factory reap", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--apply", action="store_true", help="remove; without it, only list")
    p.add_argument("--repo", action="append", help="a repo whose worktrees to check (repeatable)")
    a = p.parse_args(argv)
    repos = a.repo or cfg["reap"]["repos"] or [cfg["ships"]["repo"]]
    print("\n".join(reap(cfg, repos, a.apply)))
    return 0
