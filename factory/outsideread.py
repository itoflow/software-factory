"""Outside read before a merge: a model from another lab reads the exact code and says PASS or HOLD.

No line in the pull request body waives this check. A model from a family other than the builder's reads the diff and
answers three questions (skills/factory-ships/templates/outside-read.md). A PASS holds across a base-branch merge, plain
documentation edits, or purely additive tests, and falls on any change to judged behaviour (code, migrations, snapshots,
prompts, skills, templates) or any edit that deletes, alters, skips or short-circuits a test. Only non-passing attempts
count towards the limit. A reader that fails says 'not read', never 'pass'. Off by default.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections import Counter
from pathlib import Path

from . import realrun, runs, size, threads
from .timeutil import now

MAX_READS, AT_ONCE, STALE_S, META = 3, 3, 2400, "outside-read.json"
PROMPT = Path(__file__).resolve().parent.parent / "skills" / "factory-ships" / "templates" / "outside-read.md"
BUILT_BY = re.compile(r"(?im)^[ \t]*(?:[-*+>]?[ \t]*)[*_]*Built by[*_]*:[*_]*[ \t]*(\S.*)$")
AGENT_DOC = re.compile(r"(?:^|/)(?:claude|agents)\.md$|skill|prompt|template", re.I)
WEAKEN = re.compile(
    r"\b(?:pytest\.mark\.(?:skip|skipif|xfail)|unittest\.skip|pytest\.(?:skip|xfail|exit)"
    r"|(?:it|test|describe|context|suite)\.(?:skip|only|todo)|x(?:describe|it|test)|t\.Skip(?:Now|f)?|SkipTest)\b"
    r"|^\s*(?:#\[ignore\b|@(?:Disabled|Ignore)\b|if\s*\(?\s*(?:False|false|0)\s*\)?\s*[:{])", re.I,
)
NEW_FN = re.compile(r"^\s*(?:async\s+)?(?:def|func|function)\b|^\s*(?:test|it|describe)\s*\(|^\s*#\[test\]")
META_PREFIXES = ("rename from ", "rename to ", "old mode ", "new mode ", "new file mode ", "deleted file mode ")


def judged(path: str, ships_cfg: dict) -> bool:
    """Everything that changes behaviour: code, migrations, generated/snapshots, prompts, skills and templates."""
    size_cfg = ships_cfg.get("size") if isinstance(ships_cfg.get("size"), dict) else None
    k = size.kind(path, size_cfg)
    return k != "test" if k != "docs" else bool(AGENT_DOC.search(path) or any(re.search(p, path) for p in (ships_cfg.get("agent_text_paths") or [])))


def _parse_diff(diff: str) -> dict[str, tuple[list[tuple[str, ...]], Counter, Counter, Counter]]:
    files: dict[str, tuple[list[list[str]], Counter, Counter, Counter]] = {}
    for sec in re.split(r"(?m)^(?=diff --git )", diff):
        if not sec.startswith("diff --git "):
            continue
        lines = sec.splitlines()
        at = next((i for i, ln in enumerate(lines) if ln.startswith("@@ ")), len(lines))
        hdr = lines[:at]
        path = (next((ln[6:] for ln in hdr if ln.startswith("+++ b/")), None)
                or next((ln[6:] for ln in hdr if ln.startswith("--- a/")), None) or hdr[0].rsplit(" b/", 1)[-1])
        blocks, removed, meta, early = files.setdefault(path, ([], Counter(), Counter(), Counter()))
        idx = next((ln for ln in hdr if ln.startswith("index ")), "")
        for ln in hdr[1:]:
            if ln.startswith(("Binary files ", "GIT binary patch")):
                meta[f"BINARY:{idx or ln}"] += 1
            elif ln.startswith(META_PREFIXES):
                meta[ln] += 1
        saw_fn = False
        for raw in lines[at:]:
            if raw.startswith("@@ "):
                blocks.append([]); saw_fn = False
            elif raw.startswith("\\ "):
                continue
            elif raw[:1] == "+":
                if (s := raw[1:].rstrip()).strip():
                    blocks[-1].append(s)
                    if NEW_FN.search(s):
                        saw_fn = True
                    elif not saw_fn and re.match(r"^\s*return\b", s):
                        early[s] += 1
            else:
                if blocks and blocks[-1]:
                    blocks.append([])
                if raw[:1] == "-" and (s := raw[1:].rstrip()).strip():
                    removed[s] += 1
    return {p: ([tuple(b) for b in bs if b], rm, mt, er) for p, (bs, rm, mt, er) in files.items()}


def _blocks_intact(old_blocks: list[tuple[str, ...]], new_blocks: list[tuple[str, ...]]) -> bool:
    counts, rest_old = Counter(new_blocks), []
    for b in old_blocks:
        if counts[b]:
            counts[b] -= 1
        else:
            rest_old.append(b)
    pool = list(counts.elements())
    for b in rest_old:
        n, first = len(b), b[0]
        for i, nb in enumerate(pool):
            pos = next((j for j in range(len(nb) - n + 1) if nb[j] == first and nb[j : j + n] == b), None)
            if pos is not None:
                pool[i : i + 1] = [p for p in (nb[:pos], nb[pos + n :]) if p]
                break
        else:
            return False
    return True


def judged_lines(diff: str | dict, ships_cfg: dict) -> Counter:
    parsed = _parse_diff(diff) if isinstance(diff, str) else diff
    out: Counter = Counter()
    for path, (blocks, removed, meta, _) in parsed.items():
        if judged(path, ships_cfg):
            for tag, bag in (("+", Counter(ln for b in blocks for ln in b)), ("-", removed), ("M", meta)):
                for line, count in bag.items():
                    out[(path, tag, line)] += count
    return out


def tests_intact(read_diff: str | dict, now_diff: str | dict, ships_cfg: dict) -> bool:
    """True when tests only stayed the same or grew: no deletions, no altered blocks, no skips or early returns."""
    size_cfg = ships_cfg.get("size") if isinstance(ships_cfg.get("size"), dict) else None
    r_all = _parse_diff(read_diff) if isinstance(read_diff, str) else read_diff
    n_all = _parse_diff(now_diff) if isinstance(now_diff, str) else now_diff
    blank = ([], Counter(), Counter(), Counter())
    for path in set(r_all) | set(n_all):
        if size.kind(path, size_cfg) != "test":
            continue
        rb, rr, rm, re_ = r_all.get(path, blank)
        nb, nr, nm, ne = n_all.get(path, blank)
        if (rb, rr, rm, re_) == (nb, nr, nm, ne):
            continue
        if (nr - rr) or (rm - nm) or (ne - re_) or any(not k.startswith("new file mode ") for k in (nm - rm)) or not _blocks_intact(rb, nb):
            return False
        new_lines = Counter(ln for b in nb for ln in b) - Counter(ln for b in rb for ln in b)
        if any(WEAKEN.search(ln) or ln.count('"""') % 2 or ln.count("'''") % 2 or ("/*" in ln) != ("*/" in ln) for ln in new_lines):
            return False
    return True


def families_in(text: str, cfg) -> set[str]:
    return {fam for fam, pat in (cfg.get("spec_review", {}).get("families") or {}).items()
            if pat and re.search(rf"(?<![a-z0-9])(?:{pat})(?![a-z0-9])", text or "", re.I)}


def builder_families(cfg, d: dict, owner: str | None = None) -> set[str]:
    """Model families that built this PR: 'Built by:', else owner thread in threads.tsv, else branch name."""
    if m := BUILT_BY.search(d.get("body") or ""):
        return families_in(m.group(1), cfg)
    if owner:
        for t in threads.load_threads(cfg.threads_file):
            if t.name.lower() == owner.lower():
                if fams := families_in(f"{t.agent} {t.model}", cfg):
                    return fams
                break
    return families_in(d.get("head_ref") or "", cfg)


def candidate_readers(cfg, builder_fams: set[str]) -> list[tuple[str, str, str | None, str]]:
    """Configured readers (roles or run kinds) from a known, non-retired family other than the builder's."""
    retired, out = set(cfg.get("spec_review", {}).get("retired") or []), []
    for entry in cfg["ships"].get("outside_read_readers") or list(cfg["runs"]["kinds"]):
        try:
            kind, model, effort = runs.resolve_role(cfg, entry)
        except ValueError:
            continue
        if kcfg := cfg["runs"]["kinds"].get(kind):
            fams = families_in(f"{kind} {model or kcfg.get('model', '')}", cfg)
            if len(fams) == 1 and (fam := next(iter(fams))) not in builder_fams | retired:
                out.append((kind, model, effort, fam))
    return out


def real_line(body: str) -> str:
    m = realrun.SAID.search(body or "")
    return " ".join(m.group(1).split()) if m else ""


def reads(cfg, number: str) -> list[dict]:
    root, out = cfg.path("runs"), []
    for d in root.glob(f"outside-{number}-*") if root.is_dir() else ():
        if not (mp := d / META).is_file():
            continue
        try:
            meta = json.loads(mp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if str(meta.get("pr")) == str(number):
            lp = d / "last.md"
            out.append({**meta, "dir": d, "name": d.name, "answer": lp.read_text(encoding="utf-8", errors="replace").strip() if lp.is_file() else None})
    return sorted(out, key=lambda r: (r.get("at", 0), r["name"]))


def verdict(answer: str | None, head: str) -> str | None:
    if not answer or answer.lstrip().startswith("# NO REPORT"):
        return None
    lines = [x.strip(" *_`.#") for x in answer.splitlines() if x.strip()]
    return lines[-1] if lines and lines[0] == head and lines[-1] in ("PASS", "HOLD") else None


def _summary(answer: str) -> list[str]:
    return [re.sub(r"\s+", " ", x).strip()[:330] for x in re.split(r"(?m)^(?=[ *#]*[123]\.)", answer)[1:4]]


def still_passed(last: dict, diff: str, ships_cfg: dict) -> dict | None:
    if verdict(last["answer"], last["head"]) != "PASS":
        return None
    try:
        r_all = _parse_diff((last["dir"] / "diff.patch").read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None
    n_all = _parse_diff(diff)
    return last if judged_lines(r_all, ships_cfg) == judged_lines(n_all, ships_cfg) and tests_intact(r_all, n_all, ships_cfg) else None


def start_read(cfg, number: str, d: dict, diff_info: dict, builder_fams: set[str], owner: str | None,
               old: list[dict], live: list[str] | None) -> tuple[bool, str]:
    if not builder_fams:
        return False, "unknown builder family (add 'Built by: <family>' to the pull request description, or list its owner in threads.tsv)"
    if not (candidates := candidate_readers(cfg, builder_fams)):
        return False, f"no configured reader from a family other than {', '.join(sorted(builder_fams))} (check [runs.kinds], ships.outside_read_readers, and [spec_review.families])"
    if len(spent := [r for r in old if verdict(r["answer"], r["head"]) != "PASS"]) >= MAX_READS:
        return False, f"{len(spent)} non-passing reads already; make the change smaller or take the last report to the {cfg['owner']['name']}"
    cutoff = time.time() - STALE_S
    running = sum(1 for p in (cfg.path("runs").glob("outside-*") if live and cfg.path("runs").is_dir() else ())
                  if (p / META).is_file() and not (p / "last.md").is_file() and (p / META).stat().st_mtime >= cutoff and f"run-{p.name}" in live)
    if running >= AT_ONCE:
        return False, f"{AT_ONCE} outside reads are already running; run 'factory ship ready {number}' again shortly"
    head, base, change, body = diff_info["head"], diff_info["base"], diff_info["change"], d.get("body") or ""
    stem, name, n = f"outside-{number}-{head[:9]}", f"outside-{number}-{head[:9]}", 1
    while cfg.path("runs", name).exists() or bool(live and f"run-{name}" in live):
        n += 1; name = f"{stem}-{n}"
    task_dir, workdir = cfg.path("runs", name), os.path.abspath(os.path.expanduser(cfg["ships"]["repo"]))
    prompt = PROMPT.read_text(encoding="utf-8").replace("FOLDER", str(task_dir)).replace("REPO", workdir).replace("HEADSHA", head).replace("BASESHA", base)
    extras = {"body.md": f"# {d.get('title') or ''}\n\n{body}\n", "diff.patch": diff_info["diff"], "files.txt": diff_info["stat"]}
    last_err = ""
    with tempfile.TemporaryDirectory(prefix="factory-outside-") as tmp:
        pf = Path(tmp) / "prompt.md"
        pf.write_text(prompt, encoding="utf-8")
        for kind, model, effort, fam in candidates:
            try:
                runs.launch(cfg, kind, name, workdir, str(pf), effort=effort, model=model,
                            owner=owner or cfg["router"]["name"], bar="off", pr="none", extra_files=extras)
                (task_dir / META).write_text(json.dumps({"pr": str(number), "head": head, "base": base, "change": change,
                                                         "family": fam, "kind": kind, "real": real_line(body), "at": int(time.time())}), encoding="utf-8")
                return True, f"started outside read {name} ({kind}); wait for {task_dir / 'last.md'} and run 'factory ship ready {number}' again"
            except (ValueError, OSError, subprocess.SubprocessError) as e:
                shutil.rmtree(task_dir, ignore_errors=True)
                lines = (getattr(e, "stderr", "") or str(e) or type(e).__name__).strip().splitlines()
                last_err = (lines[-1] if lines else type(e).__name__)[:200]
    return False, f"could not start outside read: {last_err}"


def check(cfg, number: str, d: dict, git, con=None, start: bool = False, reread: bool = False) -> list[str]:
    """Return display and BLOCK lines for 'ship ready'. Off unless ships.outside_read is truthy."""
    ships_cfg = cfg["ships"]
    if not ships_cfg.get("outside_read") or not any(judged(f, ships_cfg) for f in d.get("files") or []):
        return []
    head, body, owner = d.get("head_oid") or d.get("head") or "", d.get("body") or "", None
    if con is not None:
        from . import ships
        owner = ships.pr_owners(con, now())(number)
    builder_fams, retired = builder_families(cfg, d, owner=owner), set(cfg.get("spec_review", {}).get("retired") or [])
    old, live, diff_box = reads(cfg, number), threads.windows(cfg.session), []

    def get_diff() -> tuple[dict | None, str]:
        if not diff_box:
            fn = getattr(git, "pr_diff", None)
            info = fn(number, d.get("base") or "main") if callable(fn) else None
            err = "" if info else "could not fetch pull request diff from git"
            if info and head and ((len(head) == 40 and info["head"] != head) or not info["head"].startswith(head)):
                info, err = None, "pull request head moved while checking; run again"
            diff_box.append((info, err))
        return diff_box[0]

    now_read = next((r for r in reversed(old) if r["head"] == head), None)
    if not now_read and old:
        info, err = get_diff()
        if not info:
            return [f"BLOCK: not read: {err}"]
        now_read = next((r for r in reversed(old) if info["change"] and r.get("change") == info["change"]), None) or still_passed(old[-1], info["diff"], ships_cfg)

    need_why = ""
    if now_read is not None:
        ans, v = now_read["answer"], verdict(now_read["answer"], now_read["head"])
        if ans is None and live and f"run-{now_read['name']}" in live:
            return [f"BLOCK: not read yet: outside read is still running (run-{now_read['name']})"]
        if v is None:
            why = (f"run-{now_read['name']} ended without writing last.md" if ans is None
                   else f"ended without a report ({now_read['dir'] / 'last.md'})" if ans.lstrip().startswith("# NO REPORT")
                   else f"gave no clear verdict for {now_read['head'][:11]} ({now_read['dir'] / 'last.md'})")
            if not (start and reread):
                return [f"BLOCK: not read: outside read {why}"]
            need_why = f"outside read {why}"
        elif v == "HOLD":
            if real_line(body) in ("", now_read.get("real", "")):
                return ["OUTSIDE READ HOLD", *_summary(ans), f"BLOCK: outside read says HOLD ({now_read['dir'] / 'last.md'})"]
            need_why = "outside read said HOLD and 'Real run:' changed"
        elif not builder_fams:
            return ["BLOCK: not read: unknown builder family (add 'Built by: <family>' to the pull request description, or list its owner in threads.tsv)"]
        elif not now_read.get("family") or now_read["family"] in builder_fams | retired:
            need_why = f"previous pass was by {now_read.get('family') or 'an unknown family'}, not another lab than {', '.join(sorted(builder_fams))}"
        elif now_read.get("real") and real_line(body) != now_read["real"]:
            need_why = "'Real run:' changed since the last outside read"
        else:
            return ["OUTSIDE READ PASS", *_summary(ans)]

    if not start:
        return [f"BLOCK: not read: {need_why or ('the change or its tests moved since the last outside read' if old else 'no outside read for this code yet')}"]
    info, err = get_diff()
    if not info:
        return [f"BLOCK: not read: {err}"]
    ok, msg = start_read(cfg, number, d, info, builder_fams, owner, old, live)
    return [f"BLOCK: {'not read yet' if ok else 'not read'}: {msg}"]
