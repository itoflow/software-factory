"""Search what the owner typed, across agent session transcripts.

  factory said PHRASE [PHRASE ...]

A decision often sits in no note, only in the owner's own chat messages. Notes written at the time
leave things out; the raw record does not. This builds a search index (SQLite FTS5) over the owner's
typed turns and prints the newest hits for each phrase: date, harness, session, 200 characters around the match.

- One index and one search. One reader per harness yields (id, time, session, text) for the owner's
  typed turns. Claude Code: its project transcripts. Codex: only interactive sessions the owner started,
  not exec runs, subagents, or runs the factory started (their first line names the runs folder).
- Every reader keeps typed turns only. It drops tool results, meta lines, compaction summaries,
  side chains, injected instructions, slash-command output, bus nudges, and text another agent typed
  into the owner's pane (see NOT_OWNER and said.not_owner).
- The first run reads every transcript (minutes for many gigabytes). Later runs read only the bytes added
  since the last run: the index keeps a byte offset per file, and a half-written last line waits.
- The index lives under the factory home. Config: [said] claude, codex (globs), index, hits, not_owner.

'factory decided' calls this too and prints an "Owner said before" block.
"""
from __future__ import annotations

import glob
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

from . import config as cfgmod
from .watch import NUDGE_PREFIX

# A typed turn that starts with one of these came from a program or another agent, not the owner.
NOT_OWNER = ("<", "[Request interrupted", "This session is being continued", "Caveat:", "# AGENTS.md", NUDGE_PREFIX)


def prefixes(cfg) -> tuple[str, ...]:
    return tuple(p.lower() for p in (*NOT_OWNER, *cfg["said"].get("not_owner", [])))


def _typed(text: str, bad: tuple[str, ...]) -> str | None:
    t = text.strip()
    return t if t and not t.lower().startswith(bad) else None


def claude_text(d: dict, bad: tuple[str, ...]) -> str | None:
    if d.get("type") != "user" or d.get("isMeta") or d.get("isCompactSummary") or d.get("isSidechain"):
        return None
    if (d.get("origin") or {}).get("kind", "human") != "human":
        return None
    c = (d.get("message") or {}).get("content")
    if isinstance(c, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            return None
        c = "\n".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return _typed(c, bad) if isinstance(c, str) else None


def claude_lines(path: str, lines, bad):
    session = os.path.basename(path)[:8]
    for raw in lines:
        # Cheap pre-filter on the compact JSON the harness writes: most lines are tool results and replies.
        if b'"type":"user"' not in raw or b"tool_result" in raw:
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        text = claude_text(d, bad)
        if text and d.get("uuid"):
            yield d["uuid"], d.get("timestamp", ""), session, text


def codex_keeps(path: str, runs_dir: str) -> bool:
    """An interactive session the owner started: not an exec run, a subagent, or a run the factory started."""
    with open(path, "rb") as fh:
        first = fh.readline(200000)
    try:
        meta = json.loads(first).get("payload") or {}
    except ValueError:
        return False
    return (meta.get("originator") in ("codex-tui", "Codex Desktop") and isinstance(meta.get("source"), str)
            and runs_dir.encode() not in first)


def codex_lines(path: str, lines, bad):
    session = os.path.basename(path)[:-6][-36:][:8]  # rollout-<time>-<uuid>.jsonl
    for raw in lines:
        if b'"role":"user"' not in raw:
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        p = d.get("payload") or {}
        if d.get("type") != "response_item" or p.get("type") != "message" or p.get("role") != "user":
            continue
        text = _typed("\n".join(c.get("text", "") for c in p.get("content") or [] if isinstance(c, dict)), bad)
        if text:
            yield p.get("id") or f"{session}:{d.get('timestamp')}", d.get("timestamp", ""), session, text


def readers(cfg):
    """(source, files, keep this file?, records) per harness."""
    s = cfg["said"]
    runs = str(cfg.path("runs"))
    find = lambda pat: sorted(glob.glob(os.path.expanduser(pat), recursive=True))
    return [("claude", lambda: find(s["claude"]), lambda p: True, claude_lines),
            ("codex", lambda: find(s["codex"]), lambda p: codex_keeps(p, runs), codex_lines)]


def has_transcripts(cfg) -> bool:
    return any(files() for _, files, _, _ in readers(cfg))


def index_path(cfg) -> Path:
    p = Path(os.path.expanduser(cfg["said"]["index"]))
    return p if p.is_absolute() else cfg.home / p


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=120)
    con.executescript(
        "CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, offset INTEGER NOT NULL);"
        "CREATE TABLE IF NOT EXISTS seen(uid TEXT PRIMARY KEY);"
        "CREATE VIRTUAL TABLE IF NOT EXISTS said USING fts5(text, at UNINDEXED, session UNINDEXED, source UNINDEXED);")
    return con


def refresh(con: sqlite3.Connection, cfg) -> int:
    bad = prefixes(cfg)
    con.execute("BEGIN IMMEDIATE")  # one refresher at a time; others wait, then find little left to read
    offsets = dict(con.execute("SELECT path, offset FROM files"))
    added = 0
    for source, files, keep, records in readers(cfg):
        for path in files():
            try:
                size = os.path.getsize(path)
            except OSError:
                continue  # deleted since the listing
            start = offsets.get(path, 0)
            if size < start:
                start = 0  # the file was rewritten
            if size == start:
                continue
            try:
                if not keep(path):
                    con.execute("INSERT OR REPLACE INTO files VALUES (?,?)", (path, size))
                    continue
                with open(path, "rb") as fh:
                    fh.seek(start)
                    data = fh.read()
            except OSError:
                continue
            end = data.rfind(b"\n") + 1  # whole lines only: a half-written last line waits for the next run
            for uid, at, session, text in records(path, data[:end].split(b"\n"), bad):
                if con.execute("SELECT 1 FROM seen WHERE uid=?", (uid,)).fetchone():
                    continue
                con.execute("INSERT INTO seen VALUES (?)", (uid,))
                con.execute("INSERT INTO said(text, at, session, source) VALUES (?,?,?,?)", (text, at, session, source))
                added += 1
            con.execute("INSERT OR REPLACE INTO files VALUES (?,?)", (path, start + end))
    con.commit()
    return added


def search(con: sqlite3.Connection, phrase: str, hits: int = 10, every_word: bool = False) -> list[tuple]:
    """Newest first. A phrase match wins over a match of the same words apart; every_word asks only for all the words."""
    words = re.findall(r"\w+", phrase)
    if not words:
        return []
    q = " ".join(f'"{w}"' for w in words) if every_word else '"' + " ".join(words) + '"'
    rows = con.execute("SELECT text, at, session, source FROM said WHERE said MATCH ? ORDER BY at DESC LIMIT 500", (q,)).fetchall()
    exact = [] if every_word else [r for r in rows if phrase.lower() in r[0].lower()]
    return (exact or rows)[:hits]


def snippet(text: str, phrase: str) -> str:
    flat = " ".join(text.split())
    i = max(flat.lower().find(phrase.lower()), 0)
    s = max(i - 80, 0)
    return ("..." if s else "") + flat[s:s + 200] + ("..." if s + 200 < len(flat) else "")


def render(rows: list[tuple], phrase: str) -> list[str]:
    return [f"  {at[:16].replace('T', ' ')}Z {source} {session} {snippet(text, phrase)}" for text, at, session, source in rows]


def owner_said(cfg, words: list[str]) -> list[str]:
    """Lines for 'factory decided': what the owner typed that mentions every word. Empty with no transcripts."""
    if not has_transcripts(cfg):
        return []
    con = connect(index_path(cfg))
    try:
        refresh(con, cfg)
        rows = search(con, " ".join(words), cfg["said"]["hits"], every_word=True)
    finally:
        con.close()
    return render(rows, words[0]) if rows else []


def main(argv=None, cfg=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2 if not argv else 0
    cfg = cfg or cfgmod.load()
    con = connect(index_path(cfg))
    refresh(con, cfg)
    for phrase in argv:
        rows = search(con, phrase, cfg["said"]["hits"])
        print(f'== "{phrase}": {len(rows)} hit(s), newest first')
        print("\n".join(render(rows, phrase)))
    con.close()
    return 0
