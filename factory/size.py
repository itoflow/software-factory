"""Size discipline on every pull request: the smallest change that does the job.

A reviewer reads a large diff less carefully, and a large diff often carries plumbing a smaller design would not need.
'ship ready' prints the added and removed lines in five parts: production (with its three largest files), test (with
its ratio to production), generated (lock files, generated code, and checked-in data files such as CSV), migrations, and
docs. Generated, migration and docs lines never trigger a gate. Nothing prints and nothing blocks until ships.size sets
the limits; a repository whose checked-in JSON is data adds it to generated_paths. Two gates:

- Subtraction pass: production lines added, a new production file, test lines (only when they are also over
  test_ratio times production, 2 by default), or production plus test lines reach their limits. The body then needs a line 'Subtraction pass: <single owner of each new
  table or rule; what was cut; the smallest version considered; why this is the minimum>'.
- Clearance: production, or production plus test, reach a higher limit. The body also needs a 'Size cleared by:' line
  naming the reviewer who confirmed the change cannot be made smaller or split, and their message.

Set the limits from your own merged pull requests: production lines added near the 95th percentile is a fair start.
"""
from __future__ import annotations

import re

TEST = (r"(^|/)(tests?|__tests__|__fixtures__|fixtures?|test-fixtures?|testdata|test-support|test_support)/"
        r"|(^|/)(test_|conftest\.py$)|\.(test|spec|cy)[.-]|_test\.(py|go)$")
MIGRATION = r"(^|/)(migrations?|alembic/versions)/"
GENERATED = (r"(^|/)(pnpm-lock\.yaml|uv\.lock|poetry\.lock|bun\.lockb?|package-lock\.json|yarn\.lock|go\.sum|Cargo\.lock)$"
             r"|\.snap$|(^|/)(generated|__generated__)/|[._]generated\.|\.gen(\.[a-z]+)?$|_gen\.go$|\.pb\.|_pb2\.py$"
             r"|openapi[^/]*\.(json|ya?ml)$|(^|/)llms(-full)?\.txt$|\.(jsonl|csv|tsv|parquet)$")
DOCS = r"\.(md|mdx|rst)$"
REASON = re.compile(r"^\W*subtraction pass\W*:[ \t]*\S.{30,}", re.I | re.M)      # the reason on the same line
CLEARED = re.compile(r"^\W*size cleared by\W*:[ \t]*\S[^\n]*#\d+", re.I | re.M)


SNAPSHOT = r"\.snap$"   # generated even inside a test directory


def kind(path: str, cfg: dict | None = None) -> str:
    cfg = cfg or {}
    if re.search(SNAPSHOT, path) and not cfg.get("test_paths"):
        return "generated"
    for name, default in (("test", TEST), ("migration", MIGRATION), ("generated", GENERATED), ("docs", DOCS)):
        if re.search(cfg.get(f"{name}_paths") or default, path):
            return name
    return "prod"


def check(files: list[dict], body: str, cfg: dict) -> list[str]:
    """files: GitHub's file list items (filename, additions, deletions, status). cfg: ships.size; {} turns it off."""
    if not cfg:
        return []
    s = {k: [0, 0] for k in ("prod", "test", "generated", "migration", "docs")}
    prod_files = []
    for f in files:
        if not isinstance(f, dict) or not f.get("filename"):
            continue
        k, add, rm = kind(f["filename"], cfg), int(f.get("additions") or 0), int(f.get("deletions") or 0)
        s[k][0] += add
        s[k][1] += rm
        if k == "prod":
            prod_files.append((add, f["filename"], f.get("status") or ""))
    prod, test = s["prod"][0], s["test"][0]
    top = ", ".join(f"{p.rsplit('/', 1)[-1]} +{a}" for a, p, _ in sorted(prod_files, reverse=True)[:3] if a)
    lines = [f"LOC: production +{prod} -{s['prod'][1]}" + (f" (largest: {top})" if top else "")
             + f"; test +{test} -{s['test'][1]}" + (f" ({test / prod:.1f}x production)" if prod else "")
             + f"; generated +{s['generated'][0]} -{s['generated'][1]}"
             + f"; migrations +{s['migration'][0]} -{s['migration'][1]}; docs +{s['docs'][0]} -{s['docs'][1]}"]
    sub, clear = cfg.get("subtraction") or {}, cfg.get("clearance") or {}
    why = []
    if sub.get("prod") and prod >= sub["prod"]:
        why.append(f"{prod} production lines added (limit {sub['prod']})")
    big = [(a, p) for a, p, st in prod_files if st == "added" and sub.get("new_file") and a >= sub["new_file"]]
    if big:
        why.append(f"new production file {big[0][1].rsplit('/', 1)[-1]} has {big[0][0]} lines (limit {sub['new_file']})")
    if sub.get("test") and test >= sub["test"] and test > sub.get("test_ratio", 2) * prod:
        why.append(f"{test} test lines added, over {sub.get('test_ratio', 2)} times the {prod} production lines")
    if sub.get("prod_and_test") and prod + test >= sub["prod_and_test"]:
        why.append(f"{prod + test} production and test lines added (limit {sub['prod_and_test']})")
    if why and not REASON.search(body):
        lines.append("BLOCK: " + "; ".join(why) + ". Run a subtraction pass and add a body line 'Subtraction pass: <single "
                     "owner of each new table or rule; what you cut; the smallest version you considered; why this is the "
                     "minimum>', or split the pull request")
    if ((clear.get("prod") and prod >= clear["prod"]) or (clear.get("prod_and_test") and prod + test >= clear["prod_and_test"])) \
            and not CLEARED.search(body):
        lines.append(f"BLOCK: {prod} production and {prod + test} production plus test lines are over the clearance limits: "
                     "a reviewer confirms it cannot be made smaller or split into lower layers plus one activation pull "
                     "request, then the body carries 'Size cleared by: <who> #<message>'")
    return lines
