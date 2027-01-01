"""Idea gate: a row becomes an objective only after its idea was argued for and against.

An owner drops ideas in chat, and an idea can be a standing objective a minute later, before anyone argued against it.
With ideas.enforce on, the tracker first asks for ideas/<row id>.md in the factory home: every heading of the template
filled, one name for who thought it through, another for who argued against it, and a verdict of test or do.
"""
from __future__ import annotations

import re
from pathlib import Path

# What a page must fill: the headings of skills/factory-tracker/templates/idea.md, which an installed package leaves out.
HEADS = ("The owner's words", "The case for", "What exists already", "The case against", "The smallest test", "What it displaces", "Verdict")
PLACEHOLDER = re.compile(r"<[^<>\n]*>")
FENCE = re.compile(r"^(```+|~~~+).*?^\1[ \t]*$", re.M | re.S)


def sections(text: str) -> dict[str, str]:
    """Heading -> the text under it, for each '## ' heading outside a fenced quote."""
    text = FENCE.sub("quoted", text)
    parts = re.split(r"^##[ \t]+(.+?)[ \t]*#*[ \t]*$", text, flags=re.M)
    return {head: body.strip() for head, body in zip(parts[1::2], parts[2::2], strict=True)}


def check(page: Path) -> str | None:
    """None when the idea's page lets work start; otherwise what is missing."""
    if not page.is_file():
        return f"there is no idea page, so copy skills/factory-tracker/templates/idea.md from the software-factory repo to {page} and fill it in"
    text = PLACEHOLDER.sub("", page.read_text())
    filled = sections(text)
    empty = [head for head in HEADS if not re.search(r"[^\W\d_]", filled.get(head, ""))]   # no letter, no text
    if empty:
        return f"{page} has nothing under: {', '.join(empty)}"
    found = [re.search(rf"^{label}:(.*)$", text, re.M) for label in ("Thought through by", "Case against by")]
    names = [m.group(1).strip(" \t.,;").casefold() if m else "" for m in found]
    if not all(names) or names[0] == names[1]:
        return f"{page} needs two different names, after 'Thought through by:' and 'Case against by:'"
    if not re.match(r"(test|do)\b(?!\s+not\b)", re.sub(r"[*_]", "", filled["Verdict"]), re.I):
        return f"the verdict in {page} does not begin with 'test' or 'do'"
    return None
