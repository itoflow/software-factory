"""Outside read before a merge: a model from another lab reads the exact code and says PASS or HOLD.

Builder family comes only from ships.builders[PR] in factory.toml (never PR body, branch, tracker row, or bus). A model
from another family answers three questions (factory/templates/outside-read.md); PASS requires all three answered and
marked FINE, and holds (like HOLD) while reviewed files' paths, content, order, indentation and modes between base and
head, the pull request title, and the proof claim stay unchanged. Whether a pull request needs a read comes from the
no-renames git diff, not the code host's file list.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from importlib import resources
from pathlib import Path

from . import proof, realrun, runs, size, threads

MAX_READS, AT_ONCE, STALE_S, META = 3, 3, 2400, "outside-read.json"
AGENT_DOC = re.compile(r"(?:^|/)(?:claude|agents)\.md$|skill|prompt|template", re.I)
ITEM = re.compile(r"(?m)^(?:#+[ \t]*)?[*_]*([123])\.[*_]*(?:[ \t]+|$)")
FINE_TAIL = re.compile(r"[A-Za-z0-9].*[^A-Za-z0-9_]FINE[*_`.!)\]]*$", re.S)
NOT_FINE = re.compile(r"\b(?:not|no)\s+[*_`]*FINE[*_`.!)\]]*$", re.I)
HAS_FIX = re.compile(r"(?<![A-Za-z0-9_])FIX(?![A-Za-z0-9_])")


def judged(path: str, ships_cfg: dict) -> bool:
    """Everything a PASS relies on: code, tests, migrations, snapshots, prompts, skills and templates (not plain docs)."""
    size_cfg = ships_cfg.get("size") if isinstance(ships_cfg.get("size"), dict) else None
    if size.kind(path, size_cfg) != "docs":
        return True
    return bool(AGENT_DOC.search(path) or any(re.search(p, path) for p in (ships_cfg.get("agent_text_paths") or [])))


def needs_read(path: str, ships_cfg: dict) -> bool:
    """True for files that change behaviour (judged files excluding tests)."""
    size_cfg = ships_cfg.get("size") if isinstance(ships_cfg.get("size"), dict) else None
    return judged(path, ships_cfg) and size.kind(path, size_cfg) != "test"


def _raw_entries(raw: str) -> list[tuple[str, str]]:
    parts = raw.split("\0")
    return [(m, p) for m, p in zip(parts[0::2], parts[1::2], strict=False) if m.startswith(":") and p]


def change_id(raw: str, ships_cfg: dict) -> str:
    """Digest of paths, modes and object ids for every judged file in 'git diff --raw --no-abbrev --no-renames -z'."""
    kept = [f"{m}\0{p}\0" for m, p in _raw_entries(raw) if judged(p, ships_cfg)]
    return hashlib.sha256("".join(sorted(kept)).encode("utf-8")).hexdigest() if kept else ""


def families_in(text: str, cfg) -> set[str]:
    return {fam for fam, pat in (cfg.get("spec_review", {}).get("families") or {}).items()
            if pat and re.search(rf"(?<![a-z0-9])(?:{pat})(?![a-z0-9])", text or "", re.I)}


def builder_families(cfg, number: str) -> set[str]:
    """Owner-controlled builder families from ships.builders[PR]."""
    builders = cfg["ships"].get("builders") or {}
    return families_in(str(builders[str(number)]), cfg) if str(number) in builders else set()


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


def proof_claim(body: str, ships_cfg: dict) -> str:
    """What question 3 judges: the 'Real run:' line, or testing/proof sections when there is none."""
    if line := real_line(body):
        return f"real:{line}"
    headings = dict.fromkeys((ships_cfg.get("walk_heading") or "Local stack walk", ships_cfg.get("call_heading") or "Real call proof",
                              "Testing", "Tests", "Test plan", "How you know", "Proof"))
    return "\n".join(f"{h}:{' '.join(sec.split())}" for h in headings if (sec := proof.section(body or "", h)) is not None)


def _bound(d: dict, ships_cfg: dict) -> tuple[str, str]:
    return " ".join((d.get("title") or "").split()), proof_claim(d.get("body") or "", ships_cfg)


def reads(cfg, number: str) -> list[dict]:
    root, out = cfg.path("runs"), []
    for d in root.glob(f"outside-{number}-*") if root.is_dir() else ():
        try:
            meta = json.loads((d / META).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if str(meta.get("pr")) == str(number):
            lp = d / "last.md"
            out.append({**meta, "dir": d, "name": d.name, "answer": lp.read_text(encoding="utf-8", errors="replace").strip() if lp.is_file() else None})
    return sorted(out, key=lambda r: (r.get("at", 0), r["name"]))


def _answers(answer: str) -> list[str]:
    lines = [ln for ln in answer.splitlines() if ln.strip()]
    middle = "\n".join(lines[1:-1])
    ms = list(ITEM.finditer(middle))
    return ([middle[ms[i].end():(ms[i + 1].start() if i + 1 < 3 else len(middle))].strip() for i in range(3)]
            if len(lines) >= 3 and [m.group(1) for m in ms] == ["1", "2", "3"] else [])


def verdict(answer: str | None, head: str) -> str | None:
    if not answer or answer.lstrip().startswith("# NO REPORT"):
        return None
    lines = [x.strip(" *_`.#") for x in answer.splitlines() if x.strip()]
    if not lines or lines[0] != head or lines[-1] not in ("PASS", "HOLD"):
        return None
    if lines[-1] == "HOLD":
        return "HOLD"
    ans = _answers(answer)
    return "PASS" if len(ans) == 3 and all(FINE_TAIL.search(a) and not NOT_FINE.search(a) and not HAS_FIX.search(a) for a in ans) else None


def _summary(answer: str) -> list[str]:
    return [f"{i}. {' '.join(a.split())}"[:330] for i, a in enumerate(_answers(answer), 1)]


def start_read(cfg, number: str, d: dict, diff_info: dict, change: str, builder_fams: set[str],
               old: list[dict], live: list[str] | None) -> tuple[bool, str]:
    if not (candidates := candidate_readers(cfg, builder_fams)):
        return False, f"no configured reader from a family other than {', '.join(sorted(builder_fams))} (check [runs.kinds], ships.outside_read_readers, and [spec_review.families])"
    if len(spent := [r for r in old if verdict(r["answer"], r["head"]) != "PASS"]) >= MAX_READS:
        return False, f"{len(spent)} non-passing reads already; make the change smaller or take the last report to the {cfg['owner']['name']}"
    cutoff = time.time() - STALE_S
    running = sum(1 for p in (cfg.path("runs").glob("outside-*") if live and cfg.path("runs").is_dir() else ())
                  if (p / META).is_file() and not (p / "last.md").is_file() and (p / META).stat().st_mtime >= cutoff and f"run-{p.name}" in live)
    if running >= AT_ONCE:
        return False, f"{AT_ONCE} outside reads are already running; run 'factory ship ready {number}' again shortly"
    head, base, body = diff_info["head"], diff_info["base"], d.get("body") or ""
    stem, name, n = f"outside-{number}-{head[:9]}", f"outside-{number}-{head[:9]}", 1
    while cfg.path("runs", name).exists() or bool(live and f"run-{name}" in live):
        n += 1; name = f"{stem}-{n}"
    task_dir, workdir = cfg.path("runs", name), os.path.abspath(os.path.expanduser(cfg["ships"]["repo"]))
    prompt = (resources.files("factory").joinpath("templates", "outside-read.md").read_text(encoding="utf-8")
              .replace("FOLDER", str(task_dir)).replace("REPO", workdir).replace("HEADSHA", head).replace("BASESHA", base))
    extras = {"body.md": f"# {d.get('title') or ''}\n\n{body}\n", "diff.patch": diff_info["diff"], "files.txt": diff_info["stat"]}
    last_err = ""
    with tempfile.TemporaryDirectory(prefix="factory-outside-") as tmp:
        pf = Path(tmp) / "prompt.md"
        pf.write_text(prompt, encoding="utf-8")
        for kind, model, effort, fam in candidates:
            try:
                runs.launch(cfg, kind, name, workdir, str(pf), effort=effort, model=model,
                            owner=cfg["router"]["name"], bar="off", pr="none", extra_files=extras)
                title, claim = _bound(d, cfg["ships"])
                (task_dir / META).write_text(json.dumps({"pr": str(number), "head": head, "base": base, "change": change,
                                                         "family": fam, "kind": kind, "title": title, "claim": claim, "at": int(time.time())}), encoding="utf-8")
                return True, f"started outside read {name} ({kind}); wait for {task_dir / 'last.md'} and run 'factory ship ready {number}' again"
            except (ValueError, OSError, subprocess.SubprocessError) as e:
                shutil.rmtree(task_dir, ignore_errors=True)
                lines = (getattr(e, "stderr", "") or str(e) or type(e).__name__).strip().splitlines()
                last_err = (lines[-1] if lines else type(e).__name__)[:200]
    return False, f"could not start outside read: {last_err}"


def check(cfg, number: str, d: dict, git, start: bool = False, reread: bool = False) -> list[str]:
    """Return display and BLOCK lines for 'ship ready'. Off unless ships.outside_read is truthy."""
    ships_cfg = cfg["ships"]
    if not ships_cfg.get("outside_read"):
        return []
    head = d.get("head_oid") or d.get("head") or ""
    fn = getattr(git, "pr_diff", None)
    info = fn(number, d.get("base") or "main") if callable(fn) else None
    if not info:
        return ["BLOCK: not read: could not fetch pull request diff from git"]
    if head and ((len(head) == 40 and info["head"] != head) or not info["head"].startswith(head)):
        return ["BLOCK: not read: pull request head moved while checking; run again"]
    raw = info.get("raw") or ""
    if not any(needs_read(p, ships_cfg) for _, p in _raw_entries(raw)):
        return []
    builder_fams, retired = builder_families(cfg, number), set(cfg.get("spec_review", {}).get("retired") or [])
    if not builder_fams:
        return [f"BLOCK: not read: no recorded builder family for #{number} (set ships.builders[{number!r}] in factory.toml; check [spec_review.families])"]
    old, live, change = reads(cfg, number), threads.windows(cfg.session), change_id(raw, ships_cfg)
    title, claim = _bound(d, ships_cfg)
    now_read = next((r for r in reversed(old) if change and r.get("change") == change), None)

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
            if now_read.get("title") == title and now_read.get("claim") == claim:
                return ["OUTSIDE READ HOLD", *_summary(ans), f"BLOCK: outside read says HOLD ({now_read['dir'] / 'last.md'})"]
            need_why = "outside read said HOLD and the title or proof claim changed"
        elif not now_read.get("family") or now_read["family"] in builder_fams | retired:
            need_why = f"previous pass was by {now_read.get('family') or 'an unknown family'}, not another lab than {', '.join(sorted(builder_fams))}"
        elif now_read.get("title") != title:
            need_why = "the pull request title changed since the last outside read"
        elif now_read.get("claim") != claim:
            need_why = "the proof claim changed since the last outside read"
        else:
            return ["OUTSIDE READ PASS", *_summary(ans)]

    if not start:
        return [f"BLOCK: not read: {need_why or ('the change or its tests moved since the last outside read' if old else 'no outside read for this code yet')}"]
    ok, msg = start_read(cfg, number, d, info, change, builder_fams, old, live)
    return [f"BLOCK: {'not read yet' if ok else 'not read'}: {msg}"]
