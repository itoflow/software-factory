"""Trace cohorts: how often each kind of waste shows up across a week of agent runs. No model call.

One trace shows what one run did; a change made from one trace tends to fit that run and nothing else. So this
counts each waste pattern across the whole cohort: X of N runs this week, against the week before, with a few
example runs to read. You name the patterns in traces.counters (compiles after a review already passed, polls of
one running command, failed tools retried, discovery calls before the first action, forced fallbacks, turns,
tokens) and give traces.sources: read-only commands that print one JSON array of runs from the last 2 x {days}
days, each marked with the week it started in:

  [{"run": "<run id>", "kind": "chat", "runtime": "v2", "week": "this", "compiles": 3, "tokens": 120000}, ...]

Each (source, kind, runtime) is its own cohort, so a fix can be ranked by where the pattern clusters; runtime is
optional. Rows from two sources with the same source name and run merge (the larger value wins). The section shows
p50/p90 of the traces.spread columns, traces.shares as token-weighted percentages, and examples as pointers
(<source>:t-<8 hex>, a hash of the run id), never run ids; the pointer -> run map stays in
<home>/traces/pointers.json. The Planner maps each pattern that rose, or reaches a set share of runs, to open
work and starts one fresh run per pattern that reads its examples together.

Count waste, not work. Many reads before the first action may be what makes a plan pass review the first time;
a counter for raw exploration would push the agent to skip it. Count a lookup repeated with the same input and
nothing changed in between instead, and put exploration beside the outcome it should buy with traces.splits:
LABEL = {outcome = "first_pass_ok", by = "reads_before_action", at = 15} prints the outcome's rate for runs at or
above 'at' and below it. When the store keeps only some inputs (redacted paths, say), report how many it kept
beside the repeat count, or the count reads as zero waste when it is blind.

A source that knows every run (a billing table) but not every trace should still list them all, and mark the runs
whose trace it could read with "traced": 1. The cohort line then says how many runs it can see inside, so a rate
from a third of the runs never reads as the whole week's.

Count what the run did, not what its log order suggests. Two runtimes can write the same step's events in a
different order (one writes a review before the result it reviewed, the other after), so count a repeated step
from the start of its call. A retry is the same call with the same input after a failure; a different command
after an error is ordinary debugging.

One run, one row. When a run's events sit in two stores, or a run restarts under a new id, give the row the run's
own id and list the others in "aliases"; a row from an older copy of the same run sets "stale_copy": 1 and is
dropped when a newer row exists.

A rise from one bad session should read as that before anyone studies it: rows that carry "group" (the machine or
session that ran them) and "started" (epoch seconds) add 'top group-day X/N' to a line with 3 or more hits. A change
that lands inside the week goes in traces.cuts ({source, at: ISO time, label}); each counter line then adds its rate
before and after. Thresholds can differ per source or per "source:kind" in a counter's by_source.

Every waste the owner spots before the digest does becomes a new counter with caught_by = "owner"; the section's
last line counts owner-caught vs digest-caught counters added in the week.

  factory traces [--days N]    print the section ('factory digest' adds it once a day when traces.sources is set)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import time
from datetime import datetime

from . import config as cfgmod


def pointer(source: str, run: str) -> str:
    return f"{source}:t-" + hashlib.sha1(f"{source}:{run}".encode()).hexdigest()[:8]


def merge(rows: list[dict]) -> list[dict]:
    """One row per (source, run): aliases join a run's other ids, a stale copy gives way to a newer row, and where two
    rows report the same column the larger value wins (the earliest for 'started')."""
    alias = {(r["source"], a): r["run"] for r in rows for a in r.get("aliases") or ()}
    key = lambda r: (r["source"], alias.get((r["source"], r["run"]), r["run"]))  # noqa: E731
    fresh = {key(r) for r in rows if not r.get("stale_copy")}
    out: dict = {}
    for r in rows:
        k = key(r)
        if r.get("stale_copy") and k in fresh:
            continue
        m = out.setdefault(k, {"source": r["source"], "run": k[1], "kind": r.get("kind") or "", "runtime": "",
                               "week": r.get("week") or "this"})
        m["runtime"] = m["runtime"] or r.get("runtime") or ""
        for c, v in r.items():
            if c == "group":
                m.setdefault("group", v)
            elif c not in ("source", "run", "kind", "runtime", "week", "aliases", "stale_copy") and v is not None:
                m[c] = (min if c == "started" else max)(float(v), float(m.get(c, v)))
    return list(out.values())


def top_group_day(hit: list[dict]) -> int | None:
    keys = [(r["group"], time.strftime("%Y-%m-%d", time.gmtime(r["started"]))) for r in hit if "group" in r and "started" in r]
    return max(keys.count(k) for k in set(keys)) if keys else None


def _cuts(cfg_traces: dict, src: str) -> list[tuple[str, float]]:
    return [(c["label"], datetime.fromisoformat(c["at"].replace("Z", "+00:00")).timestamp())
            for c in cfg_traces.get("cuts", []) if c.get("source") in (src, "*")]


def pct(vals: list[float], p: float) -> float | None:
    v = sorted(vals)
    return v[min(len(v) - 1, int(p * len(v)))] if v else None


def cohorts(rows: list[dict], cfg_traces: dict) -> list[dict]:
    """Per (source, kind, runtime): run counts, each counter's prevalence with its worst examples, spread and shares."""
    groups: dict = {}
    for r in merge(rows):
        groups.setdefault((r["source"], r["kind"], r["runtime"]), {"this": [], "prior": []})[r["week"]].append(r)
    out = []
    for (src, kind, rt), g in sorted(groups.items(), key=lambda kv: -len(kv[1]["this"])):
        if not g["this"]:
            continue
        traced = any("traced" in r for r in g["this"] + g["prior"])   # a source that reports coverage at all
        c = {"source": src, "kind": kind + (f" on {rt}" if rt else ""),
             "traced": (sum(bool(r.get("traced")) for r in g["this"]), sum(bool(r.get("traced")) for r in g["prior"])) if traced else None, "n": len(g["this"]), "prior_n": len(g["prior"]), "lines": [], "spread": {}, "shares": {}}
        timed = [r for r in g["this"] if "started" in r]
        splits = [(label, [r for r in timed if r["started"] < at], [r for r in timed if r["started"] >= at])
                  for label, at in _cuts(cfg_traces, src)]
        splits = [s for s in splits if s[1] and s[2]]
        for name, k in cfg_traces["counters"].items():
            bys = k.get("by_source", {})
            bad = float(bys.get(f"{src}:{kind}", bys.get(src, k["bad_at"])))
            have = [r for r in g["this"] if name in r]
            if not have:
                continue
            hit = sorted((r for r in have if r[name] >= bad), key=lambda r: -r[name])
            prior = [r for r in g["prior"] if name in r]
            c["lines"].append({"name": name, "bad_at": bad, "hit": len(hit), "of": len(have),
                               "prior_hit": sum(r[name] >= bad for r in prior), "prior_of": len(prior),
                               "examples": [(pointer(src, r["run"]), r["run"]) for r in hit[:3]],
                               "top_group_day": top_group_day(hit),
                               "cuts": [(label, sum(r[name] >= bad for r in b if name in r), sum(name in r for r in b),
                                         sum(r[name] >= bad for r in a if name in r), sum(name in r for r in a))
                                        for label, b, a in splits]})
        for s in cfg_traces["spread"]:
            now_v, old_v = [r[s] for r in g["this"] if s in r], [r[s] for r in g["prior"] if s in r]
            if now_v:
                c["spread"][s] = (pct(now_v, .5), pct(now_v, .9), pct(old_v, .5), pct(old_v, .9))
        for label, (num, den) in cfg_traces["shares"].items():
            def share(rs, num=num, den=den):
                both = [r for r in rs if num in r and den in r]   # a ratio only from rows that carry both counts
                d = sum(r[den] for r in both)
                return 100 * sum(r[num] for r in both) / d if d else None
            if share(g["this"]) is not None:
                c["shares"][label] = (share(g["this"]), share(g["prior"]))
        c["splits"] = {}
        for label, sp in cfg_traces.get("splits", {}).items():
            rs = [r for r in g["this"] if sp["outcome"] in r and sp["by"] in r]   # a missing count is not a low one
            if rs:
                def rate(xs, sp=sp):
                    return int(sum(r[sp["outcome"]] for r in xs)), len(xs)
                c["splits"][label] = (rate(rs), rate([r for r in rs if r[sp["by"]] >= sp["at"]]),
                                      rate([r for r in rs if r[sp["by"]] < sp["at"]]), sp)
        out.append(c)
    return out


def gather(cfg, days: int, run_fn=subprocess.run) -> tuple[list[dict], list[str]]:
    rows, notes = [], []
    for s in cfg["traces"]["sources"]:
        try:
            r = run_fn(s["command"].format(days=days), shell=True, capture_output=True, text=True, timeout=600)
            if r.returncode:
                raise RuntimeError(f"exit {r.returncode}")
            got = json.JSONDecoder().raw_decode(r.stdout[r.stdout.index("["):])[0]
            rows += [dict(x, source=s["name"]) for x in got]
        except subprocess.TimeoutExpired:
            notes.append(f"{s['name']}: not read (timed out)")
        except RuntimeError as e:
            notes.append(f"{s['name']}: not read ({e})")
        except ValueError:
            notes.append(f"{s['name']}: not read (invalid JSON)")
        except OSError:
            notes.append(f"{s['name']}: not read (command error)")
    return rows, notes


def _f(x: float | None) -> str:
    return "-" if x is None else f"{x / 1e6:.1f}M" if x >= 1e6 else f"{x:.0f}" if x >= 10 else f"{x:.2g}"


def _rate(hit: int, of: int) -> str:
    return f"{hit}/{of} {100 * hit / of:.0f}%" if of else "-"


def section(cfg, days: int = 7, now: float | None = None, run_fn=subprocess.run) -> list[str]:
    now = now or time.time()
    t = cfg["traces"]
    rows, notes = gather(cfg, days, run_fn)
    d = cfg.home / "traces"
    d.mkdir(parents=True, exist_ok=True)
    try:
        pmap = json.loads((d / "pointers.json").read_text())
    except (OSError, ValueError):
        pmap = {}
    lines = [f"## Trace cohorts: last {days} days (in brackets: the {days} days before)", ""]
    for c in cohorts(rows, t):
        head = f"**{c['source']} {c['kind']}**: {c['n']} runs ({c['prior_n']})"
        if c["traced"]:
            t_now, t_old = c["traced"]
            head += f"; traced {_rate(t_now, c['n'])} ({_rate(t_old, c['prior_n'])})"
            head += "" if t_now == c["n"] else ": trace counters below cover only those"
        lines.append(head)
        for ln in c["lines"]:
            if ln["hit"] or ln["prior_hit"]:
                pmap.update({p: {"source": c["source"], "run": run} for p, run in ln["examples"]})
                ex = (" e.g. " + " ".join(p for p, _ in ln["examples"])) if ln["examples"] else ""
                cut = "".join(f"; before {lb} {_rate(bh, bo)}, after {_rate(ah, ao)}" for lb, bh, bo, ah, ao in ln["cuts"])
                top = ln["top_group_day"]
                conc = f"; top group-day {top}/{ln['hit']}" if top and ln["hit"] >= 3 else ""
                lines.append(f"- {ln['name']} >= {_f(ln['bad_at'])}: {_rate(ln['hit'], ln['of'])} "
                             f"({_rate(ln['prior_hit'], ln['prior_of'])}){cut}{conc}{ex}")
        if c["spread"]:
            lines.append("- p50/p90: " + "; ".join(f"{s} {_f(a)}/{_f(b)} ({_f(x)}/{_f(y)})" for s, (a, b, x, y) in c["spread"].items()))
        lines += [f"- {label}: {a:.0f}% ({'-' if b is None else f'{b:.0f}%'})" for label, (a, b) in c["shares"].items()]
        lines += [f"- {label}: {_rate(*a)}; {sp['by']} >= {sp['at']:g}: {_rate(*hi)}, below: {_rate(*lo)}"
                  for label, (a, hi, lo, sp) in c["splits"].items()]
    (d / "pointers.json").write_text(json.dumps(pmap))
    day = time.strftime("%Y-%m-%d", time.gmtime(now - 7 * 86400))
    new = [k for k in t["counters"].values() if k.get("since", "") >= day]
    owner = sum(k.get("caught_by") == "owner" for k in new)
    lines += [f"- not read: {n}" for n in notes]
    lines += ["", f"counters added in 7 days: {len(new)} (owner caught first: {owner}, digest caught: {len(new) - owner})"]
    return lines


def due(cfg, now: float | None = None) -> bool:
    """Once a UTC day: the cohorts move slowly, and the digest runs every few hours."""
    today = time.strftime("%Y-%m-%d", time.gmtime(now or time.time()))
    p = cfg.home / "traces" / "last_day"
    if p.exists() and p.read_text().strip() == today:
        return False
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(today)
    return True


def main(argv=None, cfg=None) -> int:
    cfg = cfg or cfgmod.load()
    p = argparse.ArgumentParser(prog="factory traces", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--days", type=int, default=cfg["traces"]["days"])
    print("\n".join(section(cfg, p.parse_args(argv).days)))
    return 0
