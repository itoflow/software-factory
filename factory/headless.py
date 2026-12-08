"""Codex sessions that were started headless ('codex exec') in the last N hours.

  factory runs --headless [--hours N]

A run belongs in a visible window the owner can read and type into ('factory run'). Codex writes each session's
first line with its originator: 'codex_exec' with source 'exec' is a headless run. Interactive sessions and
sessions a program spawned for itself carry other values and are not listed. One line per session: its start
time (UTC) and working folder. Nothing printed means none. Reads the first line of each session file only.
The sessions folder is the config key runs.codex_sessions (default ~/.codex/sessions). N defaults to 2.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

from . import config as cfgmod


def first_meta(path: Path) -> dict:
    """The first line's payload, or {} when the file has no readable first line."""
    try:
        with path.open("rb") as fh:
            line = fh.readline(200000)
        d = json.loads(line)
    except (OSError, ValueError):
        return {}
    meta = d.get("payload") if isinstance(d, dict) else None
    return meta if isinstance(meta, dict) else {}


def started(meta: dict, path: Path) -> float:
    """Start time as epoch seconds: the session's own timestamp, else the file's change time."""
    try:
        return dt.datetime.fromisoformat(str(meta["timestamp"])).timestamp()
    except (KeyError, ValueError):
        return path.stat().st_mtime


def headless(root: Path, hours: float, now: float | None = None) -> list[tuple[float, str]]:
    """(start epoch, working folder) of each headless session started in the last hours, oldest first."""
    cutoff = (now or time.time()) - hours * 3600
    out = []
    if not root.is_dir():
        return out
    for f in root.rglob("*.jsonl"):
        try:
            if f.stat().st_mtime < cutoff:  # a session that started later was written later
                continue
        except OSError:
            continue
        meta = first_meta(f)
        if meta.get("originator") != "codex_exec" or meta.get("source") != "exec":
            continue
        t = started(meta, f)
        if t >= cutoff:
            out.append((t, str(meta.get("cwd") or "?")))
    return sorted(out)


def main(argv=None, cfg=None) -> int:
    p = argparse.ArgumentParser(prog="factory runs", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--headless", action="store_true", help="list Codex sessions started with 'codex exec'")
    p.add_argument("--hours", type=float, default=2, help="how far back to look (default 2)")
    try:
        a = p.parse_args(argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 2
    if not a.headless:
        print("factory runs: give --headless (the only listing so far)", file=sys.stderr)
        return 2
    cfg = cfg or cfgmod.load()
    root = Path(os.path.expanduser(cfg["runs"]["codex_sessions"]))
    for t, cwd in headless(root, a.hours):
        print(f"{dt.datetime.fromtimestamp(t, dt.UTC).strftime('%Y-%m-%dT%H:%MZ')}  headless codex exec in {cwd}")
    return 0
