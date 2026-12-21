"""Words a user reads: flag added lines that swap a standard term for a coined one.

A rule to write plain English, applied hard, turned standard domain terms into invented phrases: a finance report said
phrases its authors had coined and "points against the benchmark" where its readers expect "active weight" and a figure
in percent or basis points. Plain English cuts filler and vague prose; it never replaces a term the reader already knows, and a
simple formula ("holding weight - benchmark weight") often beats a new word.

ships.terms lists what to look for: [{"pattern": regex, "say": what to write instead}, ...]. For each added line in a
file under ships.ui_paths or ships.user_paths (test files excluded), each matching entry prints a NOTE with the line.
Code comment lines are skipped; a heading in a prose file is not.
It never blocks: whether a word is right is a reviewer's call (the review bar's "Standard terms"). Empty: off.
"""
from __future__ import annotations

import re

TEST_FILE = re.compile(r"(\.test\.|\.spec\.|_test\.|/tests?/|(^|/)test_[^/]*\.py$|fixtures?/)")
# A code comment is read by developers, not users. Prose files have no code comments: a leading # is a heading and a
# leading * a list item, both read by users.
COMMENT = re.compile(r"^\s*(?://|/?\*)")
HASH_COMMENT = re.compile(r"^\s*#")
PROSE = re.compile(r"\.(?:md|mdx|txt|rst|html?)$")
CAP = 25


def added(patch: str | None) -> list[str]:
    return [ln[1:] for ln in (patch or "").splitlines() if ln.startswith("+") and not ln.startswith("+++")]


def check(files: list[dict], cfg: dict) -> list[str]:
    rules = [(re.compile(t["pattern"], re.IGNORECASE), t.get("say", "")) for t in cfg.get("terms") or [] if t.get("pattern")]
    if not rules:
        return []
    paths = [re.compile(p) for p in cfg.get("ui_paths", []) + cfg.get("user_paths", [])]
    hits = []
    for f in files:
        name = f.get("filename", "") if isinstance(f, dict) else ""
        if not name or f.get("status") == "removed" or TEST_FILE.search(name) or not any(p.search(name) for p in paths):
            continue
        for ln in added(f.get("patch")):
            if not PROSE.search(name) and (COMMENT.match(ln) or HASH_COMMENT.match(ln)):
                continue
            for rx, say in rules:
                if rx.search(ln):
                    hits.append(f"  {name.rsplit('/', 1)[-1]}: {ln.strip()[:200]}" + (f"  ({say})" if say else ""))
                    break
    if not hits:
        return []
    out = [f"NOTE: {len(hits)} added line(s) a user reads use a word the project replaced with a standard term; "
           "check each (the review bar's 'Standard terms'):"] + hits[:CAP]
    if len(hits) > CAP:
        out.append(f"  ... {len(hits) - CAP} more in the diff")
    return out
