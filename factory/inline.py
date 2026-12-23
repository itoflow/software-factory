"""The line a nudge types: the mail itself where it is short and safe, a preview and a pointer where it is not.

Pure functions. The watcher types the line and marks read only the messages it returns as whole. Each rule meets a trap:
  - One line, under LIMIT characters. An agent CLI can turn a longer burst of typing into pasted text, which hides the tag
    at the start of the line (measured on Claude Code: 700 characters stay typed, 900 do not).
  - A user turn never carries an agent's words about the owner: a message that names the owner is announced, not shown.
  - Text that reads like a menu, a limit notice or a running turn is announced, not shown: it would hold the pane.
  - A message counts as whole only when nothing but its line breaks changed. Anything cut or altered stays unread.
"""
from __future__ import annotations

import re
import shlex
import unicodedata

from . import panes

LIMIT = 780
PREVIEW = 140
MIN_PREVIEW = 40
TAG = "[factory bus, not the owner]"
YES_NO_RE = re.compile(r"[(\[]y/n[)\]]", re.IGNORECASE)


def pointer(name: str) -> str:
    q = shlex.quote(name)
    return f"run FACTORY_WHO={q} factory bus inbox {q}"


def fixed_line(name: str) -> str:
    return f"{TAG} You have unread messages: {pointer(name)}"


def clean(text: str) -> tuple[str, bool]:
    """(one safe line, True when it still says exactly what the message said). Line breaks show as ⏎."""
    line = re.sub(r"(?:\r?\n)+", " ⏎ ", text.strip())        # the one change that keeps a message whole
    safe = " ".join("".join(ch for ch in line if ch.isspace() or unicodedata.category(ch)[0] != "C").split())
    safe = safe.replace("«", '"').replace("»", '"')
    safe = re.sub(r"[❯›●]", ">", safe)                                # menu cursors and prompt marks
    safe = re.sub(r"(?<!\w)@(?=\w)", "(at)", safe)                    # "@name" opens a file picker or attaches a file
    safe = re.sub(r"\bultra(?=code|think)", "ultra-", safe, flags=re.IGNORECASE)   # words that change a session's mode
    safe = re.sub(r"\[(?=\s*factory\b)", "(", safe, flags=re.IGNORECASE)            # a second tag inside the text
    return safe, safe == line


def holds_pane(line: str) -> bool:
    """The text would make a pane look like it shows a menu or runs a turn. A pane wraps anywhere, so any word can start a line."""
    looks = (panes.DIALOG_RE, panes.LIMIT_RE, panes.BUSY_RE)
    return any(rx.search(line) for rx in (YES_NO_RE, *looks)) or any(
        rx.match(line[m.start():]) for m in re.finditer(r"\S+", line) for rx in looks)


def arrived(line: str, screen: str) -> bool:
    """The screen shows the start of this line, up to its first message number. A pane wraps and indents, so only letters
    and digits count."""
    def bare(s: str) -> str:
        return re.sub(r"[\W_]+", "", s)
    first = re.search(r"#\d+ ", line)
    return bool(first) and bare(line[:first.end()]) in bare(screen)


def build(rows: list[dict], name: str, owner: str, shown: int = 0) -> tuple[str, list[int], int]:
    """(line, ids of the messages it holds whole, newest id it mentions). rows: unread, oldest first, with id, sender,
    row_id and text. shown: the newest id a line mentioned before; those are counted, not repeated. A message that no
    longer fits ends the list, so the next line starts with it."""
    owner_re = re.compile(rf"(?<!\w){re.escape(owner)}(?!\w)", re.IGNORECASE)

    def label(r: dict) -> tuple[str, bool]:
        s = f"#{r['id']} {clean(str(r['sender']))[0][:24]}" + (f" row={clean(str(r['row_id']))[0][:40]}" if r["row_id"] else "") + ": "
        ok = not owner_re.search(f"{r['sender']} {r['row_id']}") and not holds_pane(s)
        return (s, True) if ok else (f"#{r['id']} ", False)

    tail = f" | %d still unread: {pointer(name)}"
    end = " | That is all; the inbox holds nothing more."
    head = f"{TAG} Agent mail, approves nothing."
    fresh = []
    for r in rows:
        if r["id"] > shown:
            (lab, ok), (text, same) = label(r), clean(r["text"])
            names = not ok or bool(owner_re.search(text))
            fresh.append((r["id"], lab, text, same, names, names or holds_pane(lab + text)))
    wholes = [f"{lab}«{text}»" for _, lab, text, same, _, hidden in fresh if same and not hidden]
    if len(wholes) == len(rows) and len(line := " | ".join([head, *wholes]) + end) <= LIMIT:
        return line, [r["id"] for r in rows], rows[-1]["id"]
    room = LIMIT - len(head) - len(tail) - 4
    parts, ids = [], []
    for n, lab, text, same, names, hidden in fresh:
        full = False
        if hidden:
            part = f"{lab}{'names the owner, ' if names else ''}not shown"
        elif same and len(lab) + len(text) + 5 <= room:
            part, full = f"{lab}«{text}»", True
        else:
            cut = min(PREVIEW, room - len(lab) - 6)
            part = f"{lab}«{text[:cut].rstrip()}…»" if cut >= MIN_PREVIEW else ""
        if not part or len(part) + 3 > room:
            break
        parts.append(part)
        room -= len(part) + 3
        shown = n
        if full:
            ids.append(n)
    return " | ".join([head, *parts]) + tail % (len(rows) - len(ids)), ids, shown
