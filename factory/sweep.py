"""The Router's mechanical scan, in one command. No model tokens.

  factory sweep [--no-ships] [--no-cost]

Prints one short report: disk, due rows, quiet rows, the owner's open asks,
thread windows, unread mail, finished runs nobody read, promises past due
(and their owners told, once a day), pauses and parked rows past their date (with pauses.enforce),
objectives whose owner went quiet, overnight watches and standing work that stopped, ships owed, the cost line, and the script
lines bus.hold kept back. It stamps <home>/.last_full_scan only when every step ran and the report was
written, and the attention view marks itself STALE when that stamp is old. So a skipped scan
shows on the owner's screen instead of passing in silence.

The Router then does the judgment half: chase due rows, re-raise unanswered
asks, decide what is its own call, and send the owner one short update.
"""
from __future__ import annotations

import argparse
import shutil

from . import bus, tracker
from . import config as cfgmod
from . import threads as threadsmod
from .timeutil import fmt, now, parse_ts


def run(cfg, ships: bool = True, cost: bool = True) -> tuple[list[str], bool]:
    out, ok = [], True
    n = now()
    try:
        free_gb = shutil.disk_usage(cfg["disk"]["path"]).free / 1e9
        out.append(f"== {n:%H:%M}Z disk: {free_gb:.0f} GB free")
        if free_gb < cfg["disk"]["min_free_gb"]:
            out.append(f"!! DISK LOW: under {cfg['disk']['min_free_gb']} GB. A full disk corrupts the tracker database; find what grows and clear it.")
    except OSError as e:
        out.append(f"!! disk check failed: {e}")
        ok = False
    con = tracker.connect(cfg.db)
    due = tracker.due_rows(con)
    out.append(f"== due rows: {len(due)}")
    out += ["   " + tracker.line(r) for r in due[:15]]
    quiet = tracker.quiet_rows(con, cfg["tracker"]["quiet_hours"])
    out.append(f"== quiet for {cfg['tracker']['quiet_hours']} h: {len(quiet)}")
    out += ["   " + tracker.line(r) for r in quiet[:10]]
    asks = tracker.open_rows(con, "tier BETWEEN 1 AND 3")
    out.append(f"== asks open on the {cfg['owner']['name']}: {len(asks)}")
    out += [f"   tier {r['tier']} [{r['id']}] open {r['created_utc']}: {(r['ask'] or r['title'])[:120]}" for r in asks[:10]]
    tier1 = [r for r in asks if r["tier"] == 1]
    if len(tier1) > 3:
        out.append(f"!! {len(tier1)} rows at tier 1. Keep 'answer now' to three: decide the small ones yourself.")
    try:
        out.append("== threads:")
        out += ["   " + s for s in threadsmod.status(cfg)] or ["   (no threads.tsv)"]
    except Exception as e:  # tmux missing is a finding, not a crash
        out.append(f"!! thread status failed: {e}")
        ok = False
    router = cfg["router"]["name"]
    for name, hours in (cfg["router"].get("keep_informed") or {}).items():
        last = con.execute("SELECT MAX(at_utc) FROM messages WHERE sender = ? AND recipient = ?", (router, name)).fetchone()[0]
        if last is None or (n - parse_ts(last)).total_seconds() > float(hours) * 3600:
            out.append(f"!! {router} has sent {name} nothing for {hours} h or more (last: {last or 'never'}). Send it what it needs to know.")
    unread = bus.waiting(cfg)
    mail = ", ".join("{}={}".format(r["recipient"], r["unread"]) for r in unread) or "none"
    out.append(f"== unread mail: {mail}")
    runs_root = cfg.path("runs")
    if runs_root.exists():
        unread_runs = [d.name for d in runs_root.iterdir() if (d / "last.md").exists()
                       and tracker.find(con, f"run-done-{d.name}") is not None
                       and tracker.find(con, f"run-done-{d.name}")["state"] in tracker.OPEN]
        if unread_runs:
            out.append(f"== finished runs not yet read: {', '.join(sorted(unread_runs))}")
    try:
        from . import promise as promisemod
        out.append("== promises:")
        out += ["   " + x for x in promisemod.check(cfg)[:20]]
    except Exception as e:
        out.append(f"!! promise check failed: {e}")
        ok = False
    if cfg["pauses"]["enforce"]:
        try:
            from . import pauses as pausesmod
            out.append("== pauses:")
            out += ["   " + x for x in pausesmod.check(cfg)[:20]]
        except Exception as e:
            out.append(f"!! pause check failed: {e}")
            ok = False
    from . import lanes as lanesmod
    from . import liveness as livenessmod
    from . import standing as standingmod
    for title, mod in (("objectives (owner silent past the limit: one line a day)", lanesmod),
                       ("overnight watches (log quiet or process gone: one line a day)", livenessmod),
                       ("standing work (last real result past its limit: one line a day)", standingmod)):
        try:
            out.append(f"== {title}:")
            out += ["   " + x for x in mod.check(cfg)[:20]]
        except Exception as e:
            out.append(f"!! {mod.WHO} check failed: {e}")
            ok = False
    if ships:
        try:
            from . import ships as shipsmod
            scon = shipsmod.connect(cfg.db)
            git = shipsmod.Git(cfg["ships"]["repo"], cfg["ships"]["release_ref"])
            git.ci_bases, git.use_stacks = list(cfg["ships"].get("ci_bases") or []), bool(cfg["ships"].get("stacks"))
            checked = shipsmod.check(scon, git, rows=True, router=cfg["router"]["name"], ships_cfg=cfg["ships"])
            owed = [x for x in checked if x.startswith(("RELEASED", "WATCH ENDS", "?? ")) or "OWED" in x]
            gate = shipsmod.gate(scon, git, cfg)
            unasked = shipsmod.unasked(scon, git, cfg, notify=True)
            stalled = shipsmod.stalled(scon, git, cfg, notify=True)
            if any(x.startswith("??") for seq in (checked, gate, unasked, stalled) for x in seq):
                ok = False
            out.append("== ships: " + ("nothing owed" if not owed else ""))
            out += ["   " + x for x in owed]
            out += ["   merge gate: " + x for x in gate if x.startswith(("PULLED", "DONE", "??"))]
            out += ["   unasked: " + x for x in unasked if x.startswith(("!!", "??"))]
            out += ["   stalled: " + x for x in stalled if x.startswith(("!!", "??"))][:15]
            from . import specgate
            out += ["   spec gate: " + x for x in specgate.gate(scon, cfg)]
        except Exception as e:
            out.append(f"!! ship check failed: {e}")
            ok = False
    if cost:
        try:
            from . import cost as costmod
            rep = costmod.sweep(cfg, hours=4)
            out.append("== cost 4 h: " + costmod.summary_line(rep))
            out += ["   !! " + f for f in rep["flags"]]
        except Exception as e:
            out.append(f"!! cost sweep failed: {e}")
            ok = False
    with open(cfg.path("TRACKER.md"), "w") as fh:
        fh.write(tracker.render(con, cfg["owner"]["name"]))
    con.close()
    held = bus.held_lines(cfg)   # last, so lines the checks above just sent are in it, and nothing after can lose them
    if held:
        out.append(f"== lines held from scripts since the last sweep: {len(held)} (script text, not the {cfg['owner']['name']}'s words)")
        out += [f"   #{m['id']} {m['at_utc']} {m['sender']}: {' '.join(m['text'].split())}" for m in held]
    out.append(f"== stamped {fmt(n)}" if ok else "== NOT stamped: a step failed")
    print("\n".join(out), flush=True)   # a report that cannot be written raises here: held lines stay unread, the scan unstamped
    bus.mark_read(cfg.db, [m["id"] for m in held])
    if ok:
        cfg.path(".last_full_scan").write_text(fmt(n) + "\n")
    return out, ok


def main(argv=None, cfg=None) -> int:
    cfg = cfg or cfgmod.load()
    p = argparse.ArgumentParser(prog="factory sweep", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--no-ships", action="store_true")
    p.add_argument("--no-cost", action="store_true")
    a = p.parse_args(argv)
    cfg.home.mkdir(parents=True, exist_ok=True)
    _, ok = run(cfg, ships=not a.no_ships, cost=not a.no_cost)
    return 0 if ok else 1
