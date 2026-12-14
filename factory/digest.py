"""Digest for the Planner: new bus traffic, and new pull requests, in one file. No model call.

Threads find things that matter to other threads: a fault class, a changed
default, a fix another issue needs. The Router sees much of it but has no time
to cross-link. Each pass collects the bus messages since the last pass (and,
with digest.prs, pull requests opened since then), writes them to
<home>/digests/digest-<time>.md and sends the Planner one fixed line: link each
finding to the other rows and threads it touches, send a fault class to its
@area, and tell the Router the count.

  factory digest [--dry-run]

Idempotent: the last message id and pass time live in <home>/.digest_state.json
and move only after the Planner's line is sent. With fewer than
digest.min_messages messages and no new pull requests it sends nothing and
keeps the backlog for the next pass. Run it from cron every few hours.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess

from . import bus
from . import config as cfgmod
from .timeutil import fmt_s

WHO = "digest"


def _state_path(cfg):
    return cfg.home / ".digest_state.json"


def load_state(cfg) -> dict:
    try:
        return json.loads(_state_path(cfg).read_text())
    except (OSError, ValueError):
        return {"last_id": 0, "last_utc": ""}


def new_prs(cfg, since: str) -> list[dict]:
    r = subprocess.run(["gh", "pr", "list", "--state", "open", "--limit", "50", "--json", "number,title,createdAt,url"],
                       cwd=os.path.expanduser(cfg["ships"]["repo"]), capture_output=True, text=True, timeout=60)
    if r.returncode:
        return []
    return [p for p in json.loads(r.stdout or "[]") if not since or p["createdAt"] > since]


def run(cfg, dry: bool = False, prs_fn=new_prs, traces_fn=None) -> str:
    d = cfg["digest"]
    st = load_state(cfg)
    skip = {s.lower() for s in d["skip_senders"]} | {d["planner"].lower()}
    con = bus.connect(cfg.db)
    msgs = [m for m in con.execute("SELECT * FROM messages WHERE id > ? ORDER BY id", (st["last_id"],)).fetchall()]
    con.close()
    top = max([m["id"] for m in msgs], default=st["last_id"])
    msgs = [m for m in msgs if m["sender"].lower() not in skip]
    prs = prs_fn(cfg, st["last_utc"]) if d["prs"] else []
    trace = []
    if cfg["traces"]["sources"] and not dry:
        from . import traces
        if traces.due(cfg):
            trace = (traces_fn or traces.section)(cfg, cfg["traces"]["days"])
    if len(msgs) < d["min_messages"] and not prs and not trace:
        return f"digest: {len(msgs)} new message(s), {len(prs)} new pull request(s); waiting for {d['min_messages']}"
    stamp = fmt_s(bus.now_s())
    lines = [f"# Digest {stamp}", "", f"{len(msgs)} bus messages since #{st['last_id']}; {len(prs)} new pull requests.", ""]
    lines += [f"- #{m['id']} {m['at_utc']} {m['sender']} -> {m['recipient']}" + (f" [{m['row_id']}]" if m["row_id"] else "")
              + ": " + " ".join(m["text"].split())[:400] for m in msgs]
    if prs:
        lines += ["", "## New pull requests", ""] + [f"- #{p['number']} {p['title']} {p['url']}" for p in prs]
    if trace:
        lines += [""] + trace
    if dry:
        return "\n".join(lines)
    out_dir = cfg.home / "digests"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"digest-{stamp.replace(':', '')}.md"
    path.write_text("\n".join(lines) + "\n")
    bus.send(cfg.db, d["planner"], f"DIGEST: {len(msgs)} bus messages and {len(prs)} new pull requests in {path}. "
             "Link each finding to the other rows and threads it touches; send a fault class to its @area; "
             f"tell {cfg['router']['name']} the count you linked."
             + (" Trace cohorts are in it: map each waste pattern that rose, or reaches 5% of runs, to open work and"
                " start one fresh run per pattern that reads its example traces together; never conclude from one trace"
                " (the run behind each pointer is in the factory home's traces/pointers.json)." if trace else ""),
             WHO)
    _state_path(cfg).write_text(json.dumps({"last_id": top, "last_utc": stamp}))
    return f"digest: wrote {path}, told {d['planner']}"


def main(argv=None, cfg=None) -> int:
    cfg = cfg or cfgmod.load()
    p = argparse.ArgumentParser(prog="factory digest", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dry-run", action="store_true", help="print the digest; send nothing, move no state")
    a = p.parse_args(argv)
    print(run(cfg, a.dry_run))
    return 0
