"""The line a nudge types: the mail itself where it is short and safe, a preview and a pointer where it is not.

Pure functions. The watcher types the line and marks read only the messages it returns as whole. Each rule meets a trap:
  - One line, under LIMIT characters. An agent CLI can turn a longer burst of typing into pasted text, which hides the tag
    at the start of the line (measured on Claude Code: 700 characters stay typed, 900 do not).
  - A user turn never carries an agent's words about the owner: a message that names the owner is announced, not shown.
  - Text that reads like a menu, a limit notice or a running turn is announced, not shown: it would hold the pane.
  - A message counts as whole only when nothing but its line breaks changed, its sender and row name included.
"""
from __future__ import annotations

import re
import shlex
import unicodedata

from . import panes

LIMIT = 780
PREVIEW = 140
MIN_PREVIEW = 40
MAX_LABEL = 160
TAG = "[factory bus, not the owner]"
SCROLLED_MIN = 40   # letters and digits of a line's own that must still show once its start scrolled away
YES_NO_RE = re.compile(r"[(\[]y/n[)\]]", re.IGNORECASE)


def pointer(name: str) -> str:
    q = shlex.quote(name)
    return f"run FACTORY_WHO={q} factory bus inbox {q}"


def fixed_line(name: str) -> str:
    return f"{TAG} You have unread messages: {pointer(name)}"


def clean(text: str) -> tuple[str, bool]:
    """(one safe line, True when it still says exactly what the message said). Line breaks show as ⏎."""
    line = re.sub(r"(?:\r?\n)+", " ⏎ ", text.rstrip())       # the one change that keeps a message whole
    safe = " ".join("".join(ch for ch in line if ch.isspace() or unicodedata.category(ch)[0] != "C").split())
    safe = safe.replace("«", '"').replace("»", '"')
    safe = re.sub(r"[❯›●]", ">", safe)                                # menu cursors and prompt marks
    safe = safe.replace("@", "(at)")                                 # opens a file picker or attaches a file
    safe = re.sub(r"\bultra(?=code|think)", "ultra-", safe, flags=re.IGNORECASE)   # words that change a session's mode
    safe = re.sub(r"\[(?=\s*factory\b)", "(", safe, flags=re.IGNORECASE)            # a second tag inside the text
    return safe, safe == line


def holds_pane(line: str) -> bool:
    """The text would make a pane look like it shows a menu or runs a turn. A pane wraps anywhere, so any word can start a line."""
    looks = (panes.DIALOG_RE, panes.LIMIT_RE, panes.BUSY_RE)
    return any(rx.search(line) for rx in (YES_NO_RE, *looks)) or any(
        rx.match(line[m.start():]) for m in re.finditer(r"\S+", line) for rx in looks)


def arrived(line: str, screen: str, before: str = "") -> bool:
    """The screen shows all of this line, or it begins inside the line and shows all the rest: a small window scrolls the
    start of a long line off. A pane wraps and indents, so only letters and digits count. The closing pointer is the same
    in many lines, so it is no proof alone. Two messages can end in the same words: when the screen before the line was
    typed already showed that ending at its top, it belongs to an older one."""
    def bare(s: str) -> str:
        return re.sub(r"[\W_]+", "", s)
    whole, own = bare(line), len(bare(line.rsplit(" still unread: ", 1)[0]))

    def tail_on_top(s: str) -> bool:
        return any(s.startswith(whole[k:]) for k in range(1, own - SCROLLED_MIN + 1))
    return whole in bare(screen) or (tail_on_top(bare(screen)) and not tail_on_top(bare(before)))


def build(rows: list[dict], name: str, owner: str, shown: int = 0) -> tuple[str, list[int], int]:
    """(line, ids of the messages it holds whole, newest id it mentions). rows: unread, oldest first, with id, sender,
    row_id and text. shown: the newest id a line mentioned before; those are counted, not repeated. A message that no
    longer fits ends the list, so the next line starts with it."""
    owner_re = re.compile(rf"(?<!\w){re.escape(owner)}(?!\w)", re.IGNORECASE)

    def label(r: dict) -> str | None:
        """"#id sender row=ID: ", or None when the sender or the row would not be shown exactly, is very long or names the owner."""
        (sender, same), (row, same_row) = clean(str(r["sender"])), clean(str(r["row_id"] or ""))
        s = f"#{r['id']} {sender}" + (f" row={row}" if row else "") + ": "
        return s if same and same_row and len(s) <= MAX_LABEL and not owner_re.search(s) else None

    tail = f" | %d still unread: {pointer(name)}"
    head = f"{TAG} Agent mail, approves nothing."
    fresh = [(r["id"], label(r), *clean(r["text"])) for r in rows if r["id"] > shown]

    def pack(room: int) -> tuple[list[str], list[int], int]:
        parts, ids, last = [], [], shown
        for n, lab, text, same in fresh:
            part, full = f"#{n} not shown", False
            if lab and not owner_re.search(text):
                full = same and len(lab) + len(text) + 5 <= room
                cut = min(PREVIEW, room - len(lab) - 6)
                if cut < MIN_PREVIEW and not full:
                    break
                typed = text if full else text[:cut].rstrip() + "…"
                if holds_pane(lab + typed):      # judged on what would be typed, the … included
                    full = False
                else:
                    part = f"{lab}«{typed}»"
            if len(part) + 3 > room:
                break
            parts.append(part)
            room -= len(part) + 3
            last = n
            if full:
                ids.append(n)
        return parts, ids, last

    parts, ids, last = pack(LIMIT - len(head))
    if len(ids) < len(rows):              # something stays unread: make room for the pointer
        parts, ids, last = pack(LIMIT - len(head) - len(tail) - 4)
    left = len(rows) - len(ids)
    return " | ".join([head, *parts]) + (tail % left if left else ""), ids, last
