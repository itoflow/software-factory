"""Review rounds: one full review, one scoped re-review, and a stated reason for any round after that.

Reviewers from another model family tend to find something new in every pass, and a loop of full reviews drifts
into nits and new layers. So the rounds on one pull request are counted from the run folders:

  round 1   the full review, with the review bar
  round 2   a scoped re-review: the builder's triage of round 1 is required (one line per finding, REPRODUCED FIX
            or REJECTED LIMIT), and the reviewer checks only the reproduced fixes and the lines changed since
  round 3+  refused unless the caller states why (a new scope, a merge blocker, a sign-off), and listed by audit

  python -m factory.review_rounds plan --runs DIR [--runs DIR] --name N --prompt FILE [--pr N] [--triage FILE] [--reason TEXT] [--out RUN_DIR]
      prints the round's key, number and the text to add to the prompt (JSON); exit 2 when the round is refused
  python -m factory.review_rounds audit --runs DIR [--runs DIR] [--days 7] [--min 3]
      pull requests reviewed that many times, with the reason given for each round past the second

Python 3.9 compatible: an owner's launcher may call it from an older system Python.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys

REVIEW_NAMES = re.compile(r"review|interrogate")
TRIAGE_LINE = re.compile(r"^\s*[-*]?\s*(REPRODUCED FIX|REJECTED LIMIT)\b", re.I | re.M)
_PR = re.compile(r"/pull/(\d+)|\bPR\s*#?(\d{2,6})\b|\bpull request\s*#?(\d{2,6})\b|\bgh pr \w+ (\d{2,6})\b", re.I)
# A pull request named as the base of a stack is not the one under review ("stacked on #424").
_BARE = re.compile(r"(?<![\w/&])#(\d{3,6})\b")
# A bare '#N' after one of these words is a message, a row or an issue, not a pull request ("Router #45017").
_NOT_PR = re.compile(r"(router|planner|bus|message|msg|arch|thread|row|issue|github|ruling|ask|answer|reply|note|from"
                     r"|stacked on|on top of|onto|based on|base)\W{0,3}$", re.I)
_BASE = re.compile(r"(stacked on|on top of|onto|based on|base)\W{0,3}$", re.I)
# Text the launcher appends to every review prompt (the bar, an earlier scope block) names messages, not this PR.
_APPENDED = re.compile(r"^## (The bar for this review|Re-review scope)", re.M)


class Refused(Exception):
    pass


def pr_key(prompt: str, pr: str | None = None) -> str | None:
    """The pull request a review is about: the one given, else the first one the brief names as a pull request
    ("PR #N", "pull request N", a /pull/N link, "gh pr view N"), else its first bare "#N" that is not a message, row,
    issue or stack base. pr="none" says the review is not about a pull request (a spec that mentions one)."""
    if pr == "none":
        return None
    if pr:
        return f"pr-{str(pr).lstrip('#')}"
    m = _APPENDED.search(prompt)
    brief = prompt[:m.start()] if m else prompt
    for m in _PR.finditer(brief):
        if not _BASE.search(brief[max(0, m.start() - 14):m.start()]):
            return f"pr-{next(g for g in m.groups() if g)}"
    for m in _BARE.finditer(brief):
        if not _NOT_PR.search(brief[max(0, m.start() - 14):m.start()]):
            return f"pr-{m.group(1)}"
    return None


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def history(run_dirs: list[str], since: dt.datetime) -> dict:
    """Review rounds per pull request since a time: {key: [(started, run_dir), ...]} oldest first. A round is a review
    run that wrote its report (last.md); a run that stopped without one, or whose last.md is the watcher's
    "# NO REPORT" fallback, is a failed attempt, not a round. A run folder
    records its key in review_key; an older folder without one counts when its name or its prompt marks a review."""
    cut = since.strftime("%Y-%m-%dT%H:%M:%S")
    out: dict = {}
    for root in run_dirs:
        if not os.path.isdir(root):
            continue
        for name in os.listdir(root):
            d = os.path.join(root, name)
            started = _read(os.path.join(d, "started")).strip()
            if not started or started[:19] < cut or not _read(os.path.join(d, "last.md")) \
                    or _read(os.path.join(d, "last.md")).startswith("# NO REPORT"):
                continue
            k = _read(os.path.join(d, "review_key")).strip()
            if not k:
                prompt = _read(os.path.join(d, "prompt.md"))
                if REVIEW_NAMES.search(name) or _APPENDED.search(prompt):
                    k = pr_key(prompt) or ""
            if k:
                out.setdefault(k, []).append((started, d))
    return {k: sorted(v) for k, v in out.items()}


def prior_rounds(run_dirs: list[str], key: str, since: dt.datetime) -> list[str]:
    """Earlier review rounds on this key, oldest first."""
    return [d for _, d in history(run_dirs, since).get(key, [])]


def scope_text(round_no: int, key: str, earlier: list[str], triage: str, reason: str) -> str:
    reports = "\n".join(f"- {os.path.join(d, 'last.md')}" for d in earlier[-3:])
    head = f"## Re-review scope (round {round_no} on {key.replace('pr-', 'pull request #')})"
    why = f"\nWhy this round runs: {reason}\n" if round_no > 2 else ""
    return f"""{head}
{why}
This is not a fresh review. Earlier reports:
{reports}

The builder's triage of the last round, one line per finding:

{triage.strip()}

Check only:
1. Each REPRODUCED FIX: is it fixed on the real path, and did the fix break anything on the lines it touched.
2. Lines changed since the last round's head.

Do not open a new full-diff sweep. Do not report prose polish, style, or anything without a repro on a path users or
jobs reach, and do not hold the change back for them. A REJECTED LIMIT stands: raise it again only with a new repro on
such a path, and then as a FIX with that repro. If nothing in scope is wrong, say so in one line.
"""


def plan(run_dirs: list[str], name: str, prompt: str, pr: str | None = None, triage: str = "", reason: str = "",
         now: dt.datetime | None = None, days: int = 14) -> dict:
    key = pr_key(prompt, pr)
    if not key:
        return {"key": "", "round": 1, "text": ""}
    now = now or dt.datetime.now(dt.timezone.utc)  # noqa: UP017 - runs on Python 3.9 too
    earlier = prior_rounds(run_dirs, key, now - dt.timedelta(days=days))
    n = len(earlier) + 1
    if n == 1:
        return {"key": key, "round": 1, "text": ""}
    if not TRIAGE_LINE.search(triage or ""):
        raise Refused(f"round {n} on {key}: give the builder's triage of the last round first (--triage FILE, one line "
                      "per finding starting REPRODUCED FIX or REJECTED LIMIT; reproduce each on a real path before fixing)")
    if n >= 3 and not (reason or "").strip():
        raise Refused(f"round {n} on {key}: a third review needs a stated reason (a new scope, a merge blocker, or a "
                      "sign-off); pass --reason. Otherwise ship with the limits listed.")
    return {"key": key, "round": n, "text": scope_text(n, key, earlier, triage, reason)}


def audit(run_dirs: list[str], days: int = 7, min_rounds: int = 3, now: dt.datetime | None = None) -> list[str]:
    now = now or dt.datetime.now(dt.timezone.utc)  # noqa: UP017
    lines = []
    for k, runs in sorted(history(run_dirs, now - dt.timedelta(days=days)).items(), key=lambda kv: -len(kv[1])):
        if len(runs) < min_rounds:
            continue
        why = "; ".join(f"{os.path.basename(d)}: {_read(os.path.join(d, 'review_reason')).strip() or 'NO REASON GIVEN'}"
                        for _, d in runs[2:])
        lines.append(f"{k}: {len(runs)} review rounds in {days} d. Past round 2: {why}")
    return lines


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="factory review-rounds", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("plan")
    s.add_argument("--runs", action="append", help="run folders to count in (default: the factory home's runs/)")
    s.add_argument("--name", required=True)
    s.add_argument("--prompt", required=True)
    s.add_argument("--pr")
    s.add_argument("--triage")
    s.add_argument("--reason", default="")
    s.add_argument("--out", help="write review_key, review_round, review_reason and review_scope.md into this run folder")
    s = sub.add_parser("audit")
    s.add_argument("--runs", action="append", help="run folders to count in (default: the factory home's runs/)")
    s.add_argument("--days", type=int, default=7)
    s.add_argument("--min", type=int, default=3)
    a = p.parse_args(argv)
    if not a.runs:
        from . import config
        a.runs = [str(config.load().path("runs"))]
    if a.cmd == "audit":
        print("\n".join(audit(a.runs, a.days, a.min)) or "none")
        return 0
    try:
        out = plan(a.runs, a.name, _read(a.prompt), a.pr, _read(a.triage) if a.triage else "", a.reason)
    except Refused as e:
        print(f"review-rounds: {e}", file=sys.stderr)
        return 2
    if a.out and out["key"]:
        for fname, val in (("review_key", out["key"]), ("review_round", str(out["round"])), ("review_reason", a.reason),
                           ("review_scope.md", out["text"])):
            with open(os.path.join(a.out, fname), "w", encoding="utf-8") as fh:
                fh.write(val + ("\n" if val and not val.endswith("\n") else ""))
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
