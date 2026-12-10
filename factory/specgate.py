"""Spec gate: a spec-approval ask stays on the owner's list only with a review by another model family.

A model reviewing its own family's work shares its blind spots, so every spec gets a reviewer from a different family
before the owner is asked to approve it. The ask (its title or text) carries two lines:

  Spec by: <family>
  Cross-family review: <run name>      a finished 'factory run' (its folder holds last.md); its kind gives the family
  Cross-family review: <family>: <who> a review in a session, not a run, e.g. "claude: a subagent read the whole spec"

Families and the words that name them are in [spec_review.families]; a family in spec_review.retired can neither write
nor review. 'factory sweep' runs the gate: an ask that fails it comes off the list and goes back to its owner.
"""
from __future__ import annotations

import re

from . import tracker

WHO = "spec-gate"


def family(word: str, cfg) -> str | None:
    word = word.strip().strip("*`'\".,;").lower()
    for fam, words in cfg["spec_review"]["families"].items():
        if re.fullmatch(words, word, re.I):
            return fam
    return None


def reviewer(text: str, cfg) -> tuple[str | None, str]:
    """(family, what) for the review a 'Cross-family review:' line names, or (None, why not)."""
    text = text.strip().strip("*").strip()
    m = re.match(r"([A-Za-z]+)\s*:\s*(\S.{9,})", text)
    if m and family(m.group(1), cfg):
        return family(m.group(1), cfg), m.group(2)[:80]
    name = text.split()[0].strip("*`'\".,;") if text else ""
    d = cfg.path("runs", name) if name else None
    if d is None or not (d / "last.md").is_file():
        return None, f"no finished run named {name!r} (a run counts once its last.md exists)"
    kind = (d / "kind").read_text().strip() if (d / "kind").is_file() else ""
    fam = family(kind, cfg)
    if fam is None:
        return None, f"run {name!r} has kind {kind!r}, which no family in [spec_review.families] names"
    return fam, f"run {name}"


def check(title: str | None, ask: str | None, cfg) -> str | None:
    """None when the ask may stay on the list; otherwise why it may not."""
    s = cfg["spec_review"]
    text = f"{title or ''}\n{ask or ''}"
    if not s.get("ask_pattern") or not re.search(s["ask_pattern"], text, re.I):
        return None
    fmt = ("put 'Spec by: <family>' and 'Cross-family review: <run name>' (or '<family>: <who read it>') in the ask; "
           "the reviewer's family must differ from the author's")
    by = re.search(r"spec by:[\s*]*([A-Za-z]+)", text, re.I)
    rev = re.search(r"cross-family review:[\s*]*(.+)", text, re.I)
    if not by or not rev:
        return f"no cross-family review recorded: {fmt}"
    author = family(by.group(1), cfg)
    if author is None:
        return f"unknown author family {by.group(1)!r}: {fmt}"
    fam, what = reviewer(rev.group(1), cfg)
    if fam is None:
        return what
    retired = set(s.get("retired", []))
    if author in retired or fam in retired:
        return f"{(author if author in retired else fam)} is retired from this factory: it neither writes nor reviews specs"
    if fam == author:
        return f"the review ({what}) is by {fam}, the family that wrote the spec; get one from another family"
    return None


def gate(con, cfg) -> list[str]:
    out, notices = [], []
    for r in con.execute("SELECT * FROM items WHERE tier > 0 AND state IN ('open','waiting')").fetchall():
        why = check(r["title"], r["ask"], cfg)
        if why is None:
            continue
        tracker.set_fields(con, r["id"], WHO, {"tier": 0, "state": "waiting"}, note=f"off the owner's list: {why}"[:600])
        if r["owner"]:
            notices.append((r["owner"], f"SPEC GATE: {r['id']} came off the owner's list: {why[:300]}. Fix it, then put the ask back."))
        out.append(f"PULLED {r['id']}: {why[:200]}")
    con.commit()
    if notices:
        from . import bus
        db = con.execute("PRAGMA database_list").fetchone()[2]
        for owner, text in notices:
            bus.send(db, owner, text, WHO)
    return out
