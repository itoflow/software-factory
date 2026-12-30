"""Proof on real data: a 'Real run:' line on every pull request that changes production code.

Checks that look for admissions ("no real data locally") miss rewordings: an author can blame the setup in plain prose
and still pass. Asking for one positive line instead stops self-exemption, and shows the claim beside the pull request
title for whoever decides on the merge:

  Real run: <where, on which real data>, <what was run>, <what came out>

Only pull requests that change production code (using size.kind, excluding ships.local_paths) need the line. There is
no automated waiver: any exception is a person's decision in the review, and the reviewer judges whether the run
supports what the title promises.
"""
from __future__ import annotations

import re

from . import proof, size

PREFIX = "Real run: "
SAID = re.compile(r"(?im)^[ \t]*(?:[-*+>]?[ \t]*)[*_]*Real run[*_]*:[*_]*[ \t]*(\S.*)$")
NONE = re.compile(
    r"(?i)\W*(?:none|no|not|n/a|nothing|pending|after|later|tbd|todo|skipped|deferred|waived|untested|exempt|cleared\s+by)\b"
)
SLOT = re.compile(r"(?i)<(?:where\b|what was run\b|what came out\b)[^<>\n]*>")
ASK = ("Say where the thing the title promises was seen working on real data: a line "
       "'Real run: <where, on which real data>, <what was run>, <what came out>'. "
       "Data that the local setup lacks is no reason: load it, fetch it from its public source, "
       "or run it on staging. Any exception is a person's decision in the review.")


def _template(line: str) -> bool:
    """Whether the line is still the unfilled placeholder template (or punctuation only)."""
    stripped = re.sub(r"<(?![a-z]+://)[^<>\n]+>", "", line, flags=re.I)
    return bool(SLOT.search(line)) or not re.search(r"[A-Za-z0-9]", stripped)


def check(files: list[str], body: str, cfg: dict, title: str = "") -> list[str]:
    """Return display and BLOCK lines for 'ship ready'. Off unless cfg['real_run'] is truthy."""
    if not cfg.get("real_run"):
        return []
    size_cfg = cfg.get("size") if isinstance(cfg.get("size"), dict) else None
    prod = [p for p in files if size.kind(p, size_cfg) == "prod"]
    if not prod or proof.local_only(prod, cfg.get("local_paths") or []):
        return []
    m = SAID.search(body or "")
    if not m:
        return [f"BLOCK: no 'Real run:' line. {ASK}"]
    line = m.group(1).strip()
    clean_title = " ".join((title or "").split())
    out = ([f"Title: {clean_title}"] if clean_title else []) + [f"{PREFIX}{line}"]
    if _template(line):
        out.append(f"BLOCK: 'Real run:' is still the empty template. {ASK}")
    elif NONE.match(line):
        out.append(f"BLOCK: self-exempted 'Real run:' line (no automated waiver). {ASK}")
    return out
