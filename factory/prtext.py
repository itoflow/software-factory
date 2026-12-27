"""A pull request's description is read by a person who knows nothing of the agents' work.

Checks ask for lines of proof, and agents answer each with a line, so the page grows into a log: a reviewer's fault
list, commands, names of sessions and rounds. The person who merges it cannot find what changed. With
ships.description set, 'ship ready' looks at what a reader sees when the page opens, without the folded parts
(<details>), comments, pictures and link targets:

- words: at most this many;
- names: a regular expression for your own names for work (batches, sessions, message numbers). Also read in the title;
- link: a regular expression for the issue or spec link. A bare issue number is no link. A pull request without an issue
  says 'Issue: none, <why>'.

Lines of proof go under <details><summary>For the checks</summary>, with an empty line after it. The other checks read
the whole body, so they still find them there.
"""
from __future__ import annotations

import re

WORD = re.compile(r"[A-Za-z0-9][\w.,'%/-]*")
NO_ISSUE = re.compile(r"^\W*issue:\W*none\b.{8,}", re.I | re.M)


def shown(body: str) -> str:
    for pat in (r"<!--.*?-->", r"<details\b.*?</details>", r"<[^>]+>"):
        body = re.sub(pat, " ", body, flags=re.S | re.I)
    return re.sub(r"\]\([^)]*\)", "] ", body)


def check(title: str, body: str, cfg: dict) -> list[str]:
    """cfg: ships.description; {} turns it off, and so does leaving out a key for that part."""
    if not cfg:
        return []
    seen, out = shown(body), []
    n = len(WORD.findall(seen))
    if cfg.get("words") and n > cfg["words"]:
        out.append(f"BLOCK: the description shows {n} words; at most {cfg['words']}. Say what was wrong, what changes, how you know it works "
                   "and what is not proven. Fold the rest under <details><summary>For the checks</summary>")
    names = sorted({m.group(0) for m in re.finditer(cfg["names"], title + "\n" + seen)}) if cfg.get("names") else []
    if names:
        out.append(f"BLOCK: our own names for work, which a reader cannot look up: {', '.join(names[:8])}. Say what the thing is, or fold it")
    if cfg.get("link") and not re.search(cfg["link"], body) and not NO_ISSUE.search(seen):
        out.append("BLOCK: no link to an issue or spec that can be clicked. Add it, or a line 'Issue: none, <why>'")
    return out
