"""Leak check: keep private names out of a repo you publish.

  factory leakcheck [--denylist PATH] [--staged] [--no-history]

The deny-list is a plain file kept OUTSIDE the repo (its path comes from
--denylist or $FACTORY_DENYLIST). One entry per line:

  plain words      matched as whole words, any case
  re:<regex>       a Python regex, any case
  # comment        ignored

It scans every tracked file (or only staged files with --staged). With history
on (the default), it also scans every commit message and author line, and every
older version of every file and path in the history. It prints file:line and
the entry's line number in the deny-list, never the entry itself; a path that
itself matches is printed with the match masked. So CI logs don't repeat what
they guard. Exit 1 when anything matches.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys


def load_denylist(path: str) -> list[tuple[int, re.Pattern]]:
    pats = []
    with open(path, encoding="utf-8") as fh:
        for n, raw in enumerate(fh, 1):
            s = raw.strip()
            if not s or s.startswith("#"):
                continue
            if s.startswith("re:"):
                pats.append((n, re.compile(s[3:], re.IGNORECASE)))
            else:
                pats.append((n, re.compile(r"(?<![A-Za-z0-9])" + re.escape(s) + r"(?![A-Za-z0-9])", re.IGNORECASE)))
    return pats


def _git(repo: str, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True).stdout


def mask(s: str, pats) -> str:
    for _, p in pats:
        s = p.sub("***", s)
    return s


def scan_text(label: str, text: str, pats) -> list[str]:
    hits = []
    for i, line in enumerate(text.splitlines(), 1):
        for n, p in pats:
            if p.search(line):
                hits.append(f"{label}:{i}: matches deny-list entry on line {n}")
    return hits


def scan(repo: str, pats, staged: bool = False, history: bool = True) -> list[str]:
    hits = []
    if staged:
        names = _git(repo, "diff", "--cached", "--name-only", "--diff-filter=ACMR").split("\n")
        read = lambda f: _git(repo, "show", f":{f}")
    else:
        names = _git(repo, "ls-files").split("\n")
        read = lambda f: open(os.path.join(repo, f), encoding="utf-8", errors="ignore").read()
    for f in filter(None, names):
        hits += scan_text(f"path {mask(f, pats)}", f, pats)
        try:
            hits += scan_text(mask(f, pats), read(f), pats)
        except (OSError, subprocess.CalledProcessError):
            continue
    if history and not staged:
        hits += scan_old_versions(repo, pats)
    if history:
        try:
            log = _git(repo, "log", "--all", "--format=commit %h%nauthor %an <%ae>%ncommitter %cn <%ce>%n%B")
        except subprocess.CalledProcessError:
            log = ""  # no commits yet
        hits += scan_text("git-log", log, pats)
    return hits


def scan_old_versions(repo: str, pats) -> list[str]:
    """Every file version and path anywhere in the history that is not the current tracked version."""
    try:
        objects = _git(repo, "rev-list", "--objects", "--all").splitlines()
        current = {ln.split()[1] for ln in _git(repo, "ls-files", "-s").splitlines() if ln.strip()}
    except subprocess.CalledProcessError:
        return []
    hits, seen = [], set()
    for ln in objects:
        sha, _, path = ln.partition(" ")
        if not path or sha in current or sha in seen:
            continue
        seen.add(sha)
        kind = _git(repo, "cat-file", "-t", sha).strip()
        if kind != "blob":
            continue
        label = f"history {sha[:12]} {mask(path, pats)}"
        hits += scan_text(f"{label} (path)", path, pats)
        data = subprocess.run(["git", "cat-file", "-p", sha], cwd=repo, capture_output=True, check=True).stdout
        hits += scan_text(label, data.decode("utf-8", errors="ignore"), pats)
    return hits


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="factory leakcheck", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--denylist", default=os.environ.get("FACTORY_DENYLIST"))
    p.add_argument("--repo", default=".")
    p.add_argument("--staged", action="store_true")
    p.add_argument("--no-history", action="store_true")
    a = p.parse_args(argv)
    if not a.denylist or not os.path.isfile(a.denylist):
        print("leakcheck: no deny-list. Set FACTORY_DENYLIST to a file kept outside the repo.", file=sys.stderr)
        return 2
    pats = load_denylist(a.denylist)
    hits = scan(a.repo, pats, a.staged, not a.no_history)
    for h in hits:
        print(h)
    print(f"leakcheck: {len(pats)} entries, {len(hits)} findings", file=sys.stderr)
    return 1 if hits else 0
