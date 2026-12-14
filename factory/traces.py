"""Trace waste flags: agent runs that went over a waste threshold, handed to the Planner. No model call.

An agent product records its runs somewhere (event tables, logs). Each run can waste work in ways you can count:
compiles after a review already passed, polls of one running command, turns, tokens, failed tools retried, minutes
from the ask to the result. You name those counters and their thresholds in traces.counters; each source in
traces.sources is a read-only command that prints one JSON array of runs for the last {hours} hours:

  [{"run": "<run id>", "kind": "chat", "compiles": 3, "tokens": 120000}, ...]

A run at or above a counter's threshold is flagged once. The digest prints a pointer (<source>:t-<8 hex>, a hash of
the run id), never the run id, so the digest stays free of user data; the pointer -> run map stays in
<home>/traces/pointers.json for whoever reads the trace. The Planner maps each flag to open work and starts one
fresh run per flagged trace to find the waste's cause.

Every waste the owner spots before the digest does becomes a new counter with caught_by = "owner".
'factory traces --weekly' counts flags per counter and owner-caught vs digest-caught counters for the week.

  factory traces [--hours N]   print the section ('factory digest' adds it when traces.sources is set)
  factory traces --weekly
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import time

from . import config as cfgmod


def threshold(c: dict, source: str) -> float:
    return float(c.get("by_source", {}).get(source, c["threshold"]))


def pointer(source: str, run: str) -> str:
    return f"{source}:t-" + hashlib.sha1(f"{source}:{run}".encode()).hexdigest()[:8]


def merge(rows: list[dict]) -> list[dict]:
    """One row per (source, run): the larger count where two queries report the same counter."""
    out: dict = {}
    for r in rows:
        m = out.setdefault((r["source"], r["run"]), {"source": r["source"], "run": r["run"], "kind": r.get("kind") or ""})
        for k, v in r.items():
            if k not in ("source", "run", "kind") and v is not None:
                m[k] = max(float(v), float(m.get(k, v)))
    return list(out.values())


def flag(rows: list[dict], counters: dict) -> list[dict]:
    out = []
    for r in merge(rows):
        hits = [(n, r[n]) for n, c in counters.items() if r.get(n) is not None and r[n] >= threshold(c, r["source"])]
        if hits:
            out.append({"pointer": pointer(r["source"], r["run"]), "source": r["source"], "run": r["run"],
                        "kind": r["kind"], "hits": hits})
    return out


def gather(cfg, hours: float, run_fn=subprocess.run) -> tuple[list[dict], list[str]]:
    rows, notes = [], []
    for s in cfg["traces"]["sources"]:
        try:
            r = run_fn(s["command"].format(hours=float(hours)), shell=True, capture_output=True, text=True, timeout=300)
            if r.returncode:
                raise RuntimeError((r.stderr or r.stdout).strip()[:160])
            got = json.JSONDecoder().raw_decode(r.stdout[r.stdout.index("["):])[0]
            rows += [dict(x, source=s["name"]) for x in got]
        except (RuntimeError, ValueError, subprocess.TimeoutExpired, OSError) as e:
            notes.append(f"{s['name']}: not read ({str(e)[:120]})")
    return rows, notes


def weekly(cfg, now: float | None = None) -> list[str]:
    now = now or time.time()
    counters = cfg["traces"]["counters"]
    seen: dict = {}
    try:
        for ln in cfg.home.joinpath("traces", "flags.jsonl").read_text().splitlines():
            d = json.loads(ln)
            if d["at"] >= now - 7 * 86400:
                for h in d["hits"]:
                    seen[h] = seen.get(h, 0) + 1
    except OSError:
        pass
    day = time.strftime("%Y-%m-%d", time.gmtime(now - 7 * 86400))
    new = [c for c in counters.values() if c.get("since", "") >= day]
    owner = sum(c.get("caught_by") == "owner" for c in new)
    return ["trace waste, 7 days: " + ", ".join(f"{n} {seen.get(n, 0)}" for n in counters),
            f"counters added this week: {len(new)} (owner caught first: {owner}, digest caught: {len(new) - owner})"]


def section(cfg, hours: float = 2, now: float | None = None, run_fn=subprocess.run) -> tuple[list[str], int]:
    """The digest's section and how many runs it newly flagged."""
    now = now or time.time()
    rows, notes = gather(cfg, hours, run_fn)
    d = cfg.home / "traces"
    d.mkdir(parents=True, exist_ok=True)
    try:
        pmap = json.loads((d / "pointers.json").read_text())
    except (OSError, ValueError):
        pmap = {}
    flagged = flag(rows, cfg["traces"]["counters"])
    new = [f for f in flagged if f["pointer"] not in pmap]   # a run that spans passes is flagged once
    with open(d / "flags.jsonl", "a") as fh:
        for f in new:
            pmap[f["pointer"]] = {"source": f["source"], "run": f["run"]}
            fh.write(json.dumps({"at": int(now), "pointer": f["pointer"], "hits": [h[0] for h in f["hits"]]}) + "\n")
    (d / "pointers.json").write_text(json.dumps(pmap))
    again = len(flagged) - len(new)
    lines = [f"## Trace waste flags (last {hours:g} h: {len(merge(rows))} runs read, {len(new)} newly flagged"
             + (f", {again} flagged in an earlier pass" if again else "") + ")", ""]
    lines += [f"- {f['pointer']} ({f['kind']}): " + ", ".join(f"{n} {v:g}" for n, v in f["hits"]) for f in new]
    lines += [f"- not read: {n}" for n in notes] + [f"- {w}" for w in weekly(cfg, now)]
    return lines, len(new)


def main(argv=None, cfg=None) -> int:
    cfg = cfg or cfgmod.load()
    p = argparse.ArgumentParser(prog="factory traces", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--hours", type=float, default=cfg["traces"]["hours"])
    p.add_argument("--weekly", action="store_true")
    a = p.parse_args(argv)
    print("\n".join(weekly(cfg) if a.weekly else section(cfg, a.hours)[0]))
    return 0
