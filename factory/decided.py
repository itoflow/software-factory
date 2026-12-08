"""Has the owner already ruled on this? Search before you ask.

  factory decided WORD [WORD ...]

Prints answers recorded on tracker rows, owner-answer events, and memory or
standing-approval files that mention every word, then an "Owner said before" block
with what the owner typed in agent transcripts (see 'factory said'; left out when
there are none). Run it before any item goes in
a report or an ask to the owner; re-raising a settled question costs the owner
the most attention of anything an agent does.
"""
from __future__ import annotations

import sys
from pathlib import Path

from . import config as cfgmod
from . import said, tracker


def search(cfg, words: list[str], limit: int = 8) -> list[str]:
    w = [x.lower() for x in words]
    hit = lambda s: bool(s) and all(x in s.lower() for x in w)
    out = []
    con = tracker.connect(cfg.db)
    rows = con.execute("SELECT answered_utc, id, COALESCE(ask, title), answer FROM items WHERE COALESCE(answer,'') != ''").fetchall()
    found = sorted({f"{(t or '')[:16]} [{i}] {q[:140]} -> {a[:240]}" for t, i, q, a in rows if hit(f"{q} {a}")})
    ev = con.execute("SELECT at_utc, item_id, text FROM events WHERE text LIKE 'owner answered:%'").fetchall()
    found += sorted({f"{(t or '')[:16]} [{i}] {x[:280]}" for t, i, x in ev if hit(x)} - set(found))
    out += found[-limit:] or ["(no answer on the tracker)"]
    files: list[Path] = []
    mem = cfg["memory"].get("dir")
    if mem and Path(mem).expanduser().is_dir():
        files += sorted(Path(mem).expanduser().glob("*.md"))
    appr = cfg["memory"].get("approvals")
    if appr and Path(appr).expanduser().is_file():
        files.append(Path(appr).expanduser())
    for f in files:
        text = f.read_text(errors="ignore")
        if hit(text):
            first = next((ln for ln in text.splitlines() if w[0] in ln.lower()), "")
            out.append(f"== {f.name}: {first.strip()[:260]}")
    heard = said.owner_said(cfg, words)
    return out + (["== Owner said before"] + heard if heard else [])


def main(argv=None, cfg=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print("usage: factory decided WORD [WORD ...]", file=sys.stderr)
        return 2
    print("\n".join(search(cfg or cfgmod.load(), argv)))
    return 0
