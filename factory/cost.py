"""Cost sweep: what each Claude Code session used, from its local transcript. No tokens.

  factory cost [--hours 4] [--json]

Reads the transcripts under [cost].transcripts (Claude Code writes one JSONL
file per session), counts turns, tokens and context compactions per session in
the window, and flags the patterns that waste money:

  TURN-STORM      many turns in one hour (a loop, or polling inside a thread)
  COMPACT-CHURN   repeated compactions (the thread's job is too big; hand it to a fresh run)
  WAKE-COST       turns that re-read a large context for little output (idle threads being woken)

Dollar figures appear only when [cost.prices] holds a price per million tokens
for the model family, e.g. prices.FAMILY = {input = 0, output = 0, cache_read = 0, cache_write = 0}.
Runs on other vendors' CLIs are not counted here.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import time
from collections import defaultdict

from . import config as cfgmod


def family(model: str | None) -> str:
    """claude-<family>-<version> -> family; other ids -> their first word."""
    parts = (model or "unknown").lower().split("-")
    return parts[1] if parts[0] == "claude" and len(parts) > 1 else parts[0]


def sweep(cfg, hours: float = 4, now_epoch: float | None = None) -> dict:
    now_epoch = now_epoch or time.time()
    since = now_epoch - hours * 3600
    since_iso = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(since))
    root = os.path.expanduser(cfg["cost"]["transcripts"])
    prices = cfg["cost"].get("prices") or {}
    sessions: dict[str, dict] = {}
    for path in glob.glob(os.path.join(root, "*", "*.jsonl")):
        try:
            if os.path.getmtime(path) < since:
                continue
        except OSError:
            continue
        r = {"name": os.path.basename(path)[:8], "turns": 0, "in": 0, "out": 0, "cache_read": 0, "cache_write": 0,
             "compactions": 0, "models": defaultdict(int), "spend": 0.0, "wakes": 0, "turn_times": []}
        seen = set()
        with open(path, errors="ignore") as fh:
            for raw in fh:
                try:
                    d = json.loads(raw)
                except ValueError:
                    continue
                ts = (d.get("timestamp") or "")[:19]
                if ts < since_iso:
                    continue
                if d.get("type") == "system" and d.get("subtype") == "compact_boundary":
                    r["compactions"] += 1
                if d.get("type") == "custom-title" or d.get("type") == "summary":
                    r["name"] = (d.get("customTitle") or d.get("summary") or r["name"])[:40]
                if d.get("type") != "assistant" or d.get("isSidechain"):
                    continue
                m = d.get("message") or {}
                if m.get("model") == "<synthetic>" or m.get("id") in seen:
                    continue
                seen.add(m.get("id"))
                u = m.get("usage") or {}
                fam = family(m.get("model"))
                r["turns"] += 1
                r["turn_times"].append(ts)
                for k, src in (("in", "input_tokens"), ("out", "output_tokens"), ("cache_read", "cache_read_input_tokens"),
                               ("cache_write", "cache_creation_input_tokens")):
                    r[k] += u.get(src, 0) or 0
                r["models"][fam] += 1
                if (u.get("cache_creation_input_tokens") or 0) > 50_000 and (u.get("output_tokens") or 0) < 500:
                    r["wakes"] += 1
                p = prices.get(fam)
                if p:
                    r["spend"] += sum((u.get(src, 0) or 0) * p.get(k, 0) / 1e6 for k, src in (
                        ("input", "input_tokens"), ("output", "output_tokens"),
                        ("cache_read", "cache_read_input_tokens"), ("cache_write", "cache_creation_input_tokens")))
        if r["turns"] or r["compactions"]:
            sessions[path] = r
    flags = []
    for r in sessions.values():
        per_hour = defaultdict(int)
        for ts in r["turn_times"]:
            per_hour[ts[:13]] += 1
        peak = max(per_hour.values(), default=0)
        if peak >= 120:
            flags.append(f"TURN-STORM {r['name']}: {peak} turns in one hour")
        if r["compactions"] >= 3:
            flags.append(f"COMPACT-CHURN {r['name']}: {r['compactions']} compactions in {hours:g} h; hand its work to a fresh run")
        if r["wakes"] >= 5:
            flags.append(f"WAKE-COST {r['name']}: {r['wakes']} turns re-read a large context for little output; stop waking it")
        r["models"] = dict(r["models"])
        del r["turn_times"]
    rows = sorted(sessions.values(), key=lambda r: (-r["spend"], -(r["out"] + r["cache_write"])))
    return {"hours": hours, "sessions": rows, "flags": flags, "priced": bool(prices),
            "total_spend": round(sum(r["spend"] for r in rows), 2)}


def summary_line(rep: dict) -> str:
    top = ", ".join(f"{r['name']} ({r['turns']} turns)" for r in rep["sessions"][:3]) or "no sessions"
    total = f"{rep['total_spend']:.2f} at your prices" if rep["priced"] else "no prices set"
    return f"{len(rep['sessions'])} sessions, {total}; top: {top}; {len(rep['flags'])} flags"


def main(argv=None, cfg=None) -> int:
    cfg = cfg or cfgmod.load()
    p = argparse.ArgumentParser(prog="factory cost", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--hours", type=float, default=4)
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    rep = sweep(cfg, a.hours)
    if a.json:
        print(json.dumps(rep, indent=1))
        return 0
    print(summary_line(rep))
    for r in rep["sessions"][:15]:
        spend = f" {r['spend']:.2f}" if rep["priced"] else ""
        print(f"  {r['name']:40} turns={r['turns']:4} out={r['out'] // 1000}k cache_write={r['cache_write'] // 1000}k "
              f"compactions={r['compactions']} models={r['models']}{spend}")
    for f in rep["flags"]:
        print("!! " + f)
    return 0
