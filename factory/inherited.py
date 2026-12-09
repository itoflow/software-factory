"""Tell a pull request's own check failures from failures it inherited from its base branch.

When the base branch itself fails a check, every pull request on it fails that check too, and a merge-ready test
that blocks on any failing check blocks them all for a fault none of them made. A failing check is let through ONLY
when all of these hold:
  - the merge queue does not require it (the base branch's required checks, read live);
  - the same check fails on the base branch: its latest finished run in the base's last 20 commits failed;
  - every file path and finding id the pull request's job log names is also named by the base's failing log, and
    none of those files is in the pull request's diff.
A log that cannot be read, or that names nothing, blocks. So does a check the base never runs, unless
'ships.known_base_failures' lists the findings to accept for it (image scans often run on pull requests only);
then the pull request's findings, read from the scan's result tables, must all be on that list.
'CI Summary'-style roll-up checks pass only when every other failing check passes here.
"""
from __future__ import annotations

import re

PREFIX = "failed, not required by the queue"
ID = re.compile(r"\b(CVE-\d{4}-\d+|GHSA-[0-9a-z]{4}-[0-9a-z]{4}-[0-9a-z]{4})\b")
# A repository-relative path: segments joined by '/', ending in a file name with an extension. Absolute paths, URLs
# and paths inside other paths are not matched.
PATH = re.compile(r"(?<![\w./:-])((?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_-][A-Za-z0-9_.-]*\.[A-Za-z0-9]+)(?![\w/])")
TOTAL = re.compile(r"Total: (\d+) \(")


def named(log: str) -> set[str]:
    """Finding ids and repository paths a job log names."""
    return set(ID.findall(log)) | {p for p in PATH.findall(log) if not p.startswith(("http", "www."))}


def scan_findings(log: str) -> tuple[list[str] | None, str]:
    """The finding ids in a scan's result tables (the rows after each non-zero 'Total: N (...)' line, up to the
    table's bottom border), or None with the reason the log could not be read. The log must end in exactly one
    error line, after the last table, so a job that failed in another step is never read as the scan's failure.
    Ids elsewhere in the log (an ignore file it prints, say) are not findings."""
    lines = log.splitlines()
    errors = [i for i, ln in enumerate(lines) if "##[error]" in ln]
    if len(errors) != 1:
        return None, f"{len(errors)} error lines in the job log, expected 1"
    expected, found, last = 0, [], -1
    for i, ln in enumerate(lines):
        m = TOTAL.search(ln)
        if not m or int(m.group(1)) == 0:
            continue
        expected += int(m.group(1))
        j, cur = i + 1, None
        while j < len(lines) and "└" not in lines[j]:
            # One finding per row that names a package or an id. Scanners merge a cell over the rows below it: the
            # package cell when one package has several ids, the id cell when one id hits several packages. A blank
            # id cell carries the id above it; rows blank in both are a wrapped title.
            cells = [c.strip() for c in lines[j].split("│")[1:-1]]
            if len(cells) >= 2 and cells[0] != "Library" and (cells[0] or ID.search(cells[1])):
                cur = (ID.findall(cells[1]) or [cur])[0]
                if cur is None:
                    return None, "a findings row names no id"
                found.append(cur)
            j += 1
        last = j
    if expected == 0:
        return None, "no findings table in the job log"
    if len(found) != expected:
        return None, f"the tables list {len(found)} findings, their totals say {expected}"
    if errors[0] < last:
        return None, "the job failed before its last findings table"
    return sorted(set(found)), ""


def decide(check: str, pr_log: str | None, base: tuple[str, str | None] | None, files: set[str],
           known: dict[str, list[str]]) -> tuple[bool, str]:
    """One failing check. base: (conclusion, log) of the check's latest finished base-branch run, or None when the
    base never ran it. Returns (let through, the line to print)."""
    if pr_log is None:
        return False, f"BLOCK: {check} failed and its job log could not be read"
    if base is None:
        if check not in known:
            return False, f"BLOCK: {check} failed; the base branch never runs it, so this failure cannot be told from the base's"
        ids, why = scan_findings(pr_log)
        if ids is None:
            return False, f"BLOCK: {check} failed and its findings could not be read: {why}"
        new = [i for i in ids if i not in known[check]]
        if new:
            return False, f"BLOCK: {check} failed with findings not known on the base: {', '.join(new)}"
        return True, f"{PREFIX}, known on the base: {check} ({', '.join(ids)})"
    conclusion, base_log = base
    if conclusion != "failure":
        return False, f"BLOCK: {check} failed here and passes on the base branch ({conclusion})"
    if base_log is None:
        return False, f"BLOCK: {check} failed; the base branch's failing job log could not be read"
    mine = named(pr_log)
    if not mine:
        return False, f"BLOCK: {check} failed and its log names no file or finding to match with the base's"
    new = sorted(mine - named(base_log))
    if new:
        return False, f"BLOCK: {check} failed and names what the base's failure does not: {', '.join(new[:5])}"
    touched = sorted(mine & files)
    if touched:
        return False, f"BLOCK: {check} failed and names files this pull request changes: {', '.join(touched[:5])}"
    shown = ", ".join(sorted(mine)[:5]) + (f" and {len(mine) - 5} more" if len(mine) > 5 else "")
    return True, f"{PREFIX}, failing on the base too: {check} ({shown})"


def verdicts(failing: list[dict], required: set[str] | None, files: set[str], known: dict[str, list[str]],
             job_log, base_run, rollups: tuple[str, ...] = ("CI Summary",)) -> list[tuple[bool, str]]:
    """failing: the failing checks as {name, link}. job_log(link) -> text or None; base_run(name) -> (conclusion, log)
    or None, and raises RuntimeError when the base cannot be read. required None: the required checks could not be read."""
    if required is None:
        return [(False, "BLOCK: the base branch's required checks could not be read")]
    out = []
    others = [c for c in failing if c["name"] not in rollups]
    for c in others:
        if c["name"] in required:
            out.append((False, f"BLOCK: {c['name']} failed and the merge queue requires it"))
            continue
        try:
            base = base_run(c["name"])
        except RuntimeError as e:
            out.append((False, f"BLOCK: {c['name']} failed; {e}"))
            continue
        out.append(decide(c["name"], job_log(c.get("link")), base, files, known))
    for c in failing:
        if c["name"] in rollups:
            if not others:
                out.append((False, f"BLOCK: {c['name']} failed with nothing else failing"))
            elif all(ok for ok, _ in out):
                out.append((True, f"{PREFIX}: {c['name']} (rolls up the checks above)"))
    return out
