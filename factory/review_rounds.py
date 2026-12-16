"""Review rounds: reviewers review in full every round; the builder decides what is worth acting on.

Reviewers from another family find something new in most passes, and some of it is real: later rounds have caught
shipped bugs. So the reviewer is never told to look at less. The gate sits on the builder instead:

  round 1   the full review, with the review bar
  round 2+  still a full review, but it starts only after the builder's triage of the last round: one line per finding,
            REPRODUCED FIX (with the repro on a real path) or REJECTED LIMIT (a nit, prose, or a case nobody reaches,
            declined on purpose and stated in the pull request, never coded). The reviewer sees the triage, checks each
            fix, and raises a declined limit again only with a new repro.
  smell     when the same file is flagged in two or more rounds, or a third round starts, the builder first says whether
            that cluster is an architectural or ownership smell (a redesign, or a ruling from the design lane) or a
            local fix, and why. Repeated findings in one place usually mean the design there is wrong, not the last patch.

  python -m factory.review_rounds plan --runs DIR [--runs DIR] --name N --prompt FILE [--pr N|none] [--triage FILE] [--smell TEXT] [--out RUN_DIR]
      prints the round's key, number, repeated areas and the text to add to the prompt (JSON); exit 2 when refused
  python -m factory.review_rounds audit --runs DIR [--runs DIR] [--days 7]
      pull requests with rounds that ran without a triage, or with files flagged in several rounds, and the smell
      diagnosis given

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
# A triage line: the decision, then what was reproduced or why it was declined.
TRIAGE_LABEL = re.compile(r"^\s*[-*]?\s*(REPRODUCED FIX|REJECTED LIMIT)\b(.*)$", re.I | re.M)
SMELL_LINE = re.compile(r"\bSMELL\s*:\s*\S.*?:\s*(architectural|ownership|local)\b\s*[-:–—,]\s*\S.{8,}", re.I)
# A file a finding names: a path with a folder and an extension, optionally :line, on a line that carries a finding.
FINDING = re.compile(r"\b(BLOCKER|SHOULD|FIX|MUST)\b")
AREA = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)+[\w.-]+\.[A-Za-z]{1,5})(?::\d+)?")
# One digit only with '#' ("PR #4"): "PR 4 of the stack" counts the stack, not the code host's numbers.
_PR = re.compile(r"/pull/(\d+)|\bPR\s*(?:#(\d{1,6})|(\d{2,6}))\b|\bpull request\s*(?:#(\d{1,6})|(\d{2,6}))\b"
                 r"|\bgh pr \w+ (\d{1,6})\b", re.I)
# A pull request named as the base of a stack is not the one under review ("stacked on #424").
_BARE = re.compile(r"(?<![\w/&])#(\d{3,6})\b")
# A bare '#N' after one of these words is a message, a row or an issue, not a pull request ("Router #45017").
_NOT_PR = re.compile(r"(router|planner|bus|message|msg|arch|thread|row|issue|github|ruling|ask|answer|reply|note|from"
                     r"|stacked on|on top of|onto|based on|base)\W{0,3}$", re.I)
_BASE = re.compile(r"(stacked on|on top of|onto|based on|base)\W{0,3}$", re.I)
# Text the launcher appends to every review prompt (the bar, an earlier scope block) names messages, not this PR.
_APPENDED = re.compile(r"^## (?:The bar for this review(?:\b|$)|Re-review \(round \d+ on )", re.M)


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


def is_review(name: str, prompt: str, names_re: str | None = None) -> bool:
    """One review classifier shared by launch and legacy history: run name matches review_names, or prompt carries the review bar."""
    pat = re.compile(names_re) if names_re is not None else REVIEW_NAMES
    return bool(pat.search(name) or _APPENDED.search(prompt))


def history(run_dirs: list[str], since: dt.datetime) -> dict:
    """Review rounds per pull request since a time: {key: [(started, run_dir), ...]} oldest first. A round is a review
    run that wrote its report (last.md); a run that stopped without one, or whose last.md is the watcher's
    "# NO REPORT" fallback, is a failed attempt, not a round. A run folder records its key in review_key; an older folder
    without one counts when its name or its prompt marks a review."""
    cut = since.strftime("%Y-%m-%dT%H:%M:%S")
    out: dict = {}
    for root in run_dirs:
        if not os.path.isdir(root):
            continue
        for name in os.listdir(root):
            d = os.path.join(root, name)
            started = _read(os.path.join(d, "started")).strip()
            report = _read(os.path.join(d, "last.md"))
            if not started or started[:19] < cut or not report or report.startswith("# NO REPORT"):
                continue
            k = _read(os.path.join(d, "review_key")).strip()
            if k == "none":   # the launcher was told this review is about no pull request
                continue
            if not k:   # a folder from before review_key: infer
                prompt = _read(os.path.join(d, "prompt.md"))
                if is_review(name, prompt):
                    k = pr_key(prompt) or ""
            if k:
                out.setdefault(k, []).append((started, d))
    return {k: sorted(v) for k, v in out.items()}


def prior_rounds(run_dirs: list[str], key: str, since: dt.datetime) -> list[str]:
    """Earlier review rounds on this key, oldest first."""
    return [d for _, d in history(run_dirs, since).get(key, [])]


SECTION = re.compile(r"^(?:#{1,6}\s|\s{0,1}[-*]\s+\*\*|\d+\.\s)", re.M)


def areas(report: str) -> set[str]:
    """Files named in a report's findings: a section (a heading or a top-level list item) that carries BLOCKER, SHOULD,
    FIX or MUST. A file only mentioned elsewhere is not flagged."""
    starts = [m.start() for m in SECTION.finditer(report)] or [0]
    cuts = [0, *starts, len(report)] if starts[0] else [*starts, len(report)]
    out = set()
    for i in range(len(cuts) - 1):   # no zip(strict=): this runs on Python 3.9 too
        part = report[cuts[i]:cuts[i + 1]]
        if FINDING.search(part):
            out |= {re.sub(r"^(?:\.{1,2}/)+", "", m.group(1)) for m in AREA.finditer(part)}
    return out


def repeated(rounds: list[str], at_least: int = 2) -> list[tuple[str, int]]:
    """Files flagged in at least that many rounds, most-flagged first. A short form of a path ("chat/x.md") counts as
    the longest path seen that ends with it ("app/prompts/chat/x.md")."""
    per = [areas(_read(os.path.join(d, "last.md"))) for d in rounds]
    every = {a for s in per for a in s}

    def full(a: str) -> str:
        return max((b for b in every if b == a or b.endswith("/" + a)), key=len)

    seen: dict = {}
    for s in per:
        for a in {full(x) for x in s}:
            seen[a] = seen.get(a, 0) + 1
    return sorted(((a, n) for a, n in seen.items() if n >= at_least), key=lambda x: (-x[1], x[0]))


def _names(cl: list[tuple[str, int]], n: int = 5) -> str:
    return ", ".join(f"{a} ({k} rounds)" for a, k in cl[:n])


def scope_text(round_no: int, key: str, earlier: list[str], triage: str, smell: str, cl: list[tuple[str, int]]) -> str:
    reports = "\n".join(f"- {os.path.join(d, 'last.md')}" for d in earlier[-3:])
    head = f"## Re-review (round {round_no} on {key.replace('pr-', 'pull request #')})"
    smell_block = ""
    if smell:
        smell_block = (f"\nFiles flagged in several rounds: {_names(cl) or 'none'}. The author's diagnosis:\n\n{smell.strip()}\n\n"
                       "Say whether the diagnosis holds. If repeated findings in one place point to a design or ownership "
                       "problem the author called local, say so as a FIX with the evidence: another local patch there is the "
                       "wrong fix.\n")
    return f"""{head}

Review the whole change as in round 1, and report any real defect you find, whether or not an earlier round raised it.
Earlier reports:
{reports}

The author's triage of the last round, one line per finding:

{triage.strip()}

Check each REPRODUCED FIX on the real path. A REJECTED LIMIT was declined on purpose (a nit, prose, or a case no user or
job reaches): raise it again only with a new repro on such a path, as a FIX with that repro.
{smell_block}"""


def triaged(text: str) -> bool:
    """At least one decision line, and every decision line says what was reproduced or why it was declined."""
    lines = TRIAGE_LABEL.findall(text or "")
    return bool(lines) and all(len(re.sub(r"^[\s:–—-]+", "", why).strip()) >= 10 for _, why in lines)


def record(run_dir: str, key: str, n: int, triage: str, smell: str, scope: str) -> None:
    """What the launcher decided, kept in the run folder: key 'none' marks a review about no pull request."""
    for fname, val in (("review_key", key), ("review_round", str(n)), ("review_triage.md", triage),
                       ("review_smell", smell), ("review_scope.md", scope)):
        with open(os.path.join(run_dir, fname), "w", encoding="utf-8") as fh:
            fh.write(val + ("\n" if val and not val.endswith("\n") else ""))


def plan(run_dirs: list[str], name: str, prompt: str, pr: str | None = None, triage: str = "", smell: str = "",
         now: dt.datetime | None = None, days: int = 14) -> dict:
    key = pr_key(prompt, pr)
    if not key:
        return {"key": "", "round": 1, "text": "", "repeated": []}
    now = now or dt.datetime.now(dt.timezone.utc)  # noqa: UP017 - runs on Python 3.9 too
    earlier = prior_rounds(run_dirs, key, now - dt.timedelta(days=days))
    n = len(earlier) + 1
    if n == 1:
        return {"key": key, "round": 1, "text": "", "repeated": []}
    if not triaged(triage):
        raise Refused(f"round {n} on {key}: triage the last round first (--triage FILE, one line per finding: REPRODUCED "
                      "FIX with its repro on a real path, or REJECTED LIMIT for a nit, prose or a case nobody reaches, "
                      "declined and stated in the pull request, not coded; each line says what or why)")
    cl = repeated(earlier)
    if (cl or n >= 3) and not SMELL_LINE.search(smell or ""):
        where = f"files flagged in several rounds: {_names(cl)}" if cl else f"this is round {n}"
        raise Refused(f"round {n} on {key}: {where}. Before another round, say whether that is an architectural or "
                      "ownership smell or a local fix: --smell 'SMELL: <area>: architectural - <the redesign or the "
                      "ruling to ask for>' or 'SMELL: <area>: local - <why a local fix is right here>'")
    return {"key": key, "round": n, "text": scope_text(n, key, earlier, triage, smell, cl), "repeated": cl}


def audit(run_dirs: list[str], days: int = 7, now: dt.datetime | None = None) -> list[str]:
    """Loops worth a look: rounds after the first that ran without a triage, and files flagged in several rounds,
    with the smell diagnosis given. Thorough review is not a fault; acting on findings without discernment is."""
    now = now or dt.datetime.now(dt.timezone.utc)  # noqa: UP017
    lines = []
    for k, runs in history(run_dirs, now - dt.timedelta(days=days)).items():
        dirs = [d for _, d in runs]
        if len(dirs) < 2:
            continue
        untriaged = sum(1 for d in dirs[1:] if not triaged(_read(os.path.join(d, "review_triage.md"))))
        cl = repeated(dirs)
        if not untriaged and not cl:
            continue
        smell = next((_read(os.path.join(d, "review_smell")).strip() for d in reversed(dirs)
                      if _read(os.path.join(d, "review_smell")).strip()), "")
        lines.append((untriaged + len(cl), f"{k}: {len(dirs)} rounds in {days} d; {untriaged} without a triage; "
                      f"repeated: {_names(cl, 3) or 'none'}; smell: {smell or ('NOT DIAGNOSED' if cl else 'n/a')}"))
    return [t for _, t in sorted(lines, key=lambda x: -x[0])]


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="factory review-rounds", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("plan")
    s.add_argument("--runs", action="append", help="run folders to count in (default: the factory home's runs/)")
    s.add_argument("--name", required=True)
    s.add_argument("--prompt", required=True)
    s.add_argument("--pr")
    s.add_argument("--triage")
    s.add_argument("--smell", default="")
    s.add_argument("--out", help="write review_key, review_round, review_triage.md, review_smell and review_scope.md here")
    s = sub.add_parser("audit")
    s.add_argument("--runs", action="append", help="run folders to count in (default: the factory home's runs/)")
    s.add_argument("--days", type=int, default=7)
    a = p.parse_args(argv)
    if not a.runs:
        from . import config
        a.runs = [str(config.load().path("runs"))]
    if a.cmd == "audit":
        print("\n".join(audit(a.runs, a.days)) or "none")
        return 0
    triage = _read(a.triage) if a.triage else ""
    try:
        out = plan(a.runs, a.name, _read(a.prompt), a.pr, triage, a.smell)
    except Refused as e:
        print(f"review-rounds: {e}", file=sys.stderr)
        return 2
    if a.out and (out["key"] or a.pr == "none"):
        record(a.out, out["key"] or "none", out["round"], triage, a.smell, out["text"])
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
