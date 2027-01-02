"""factory: one command for the tracker, the bus, threads, runs and sweeps.

  factory track ...        rows, asks, due and quiet lists        (factory track -h)
  factory attention        the owner's view; --watch refreshes every 30 s
  factory decided WORDS    has the owner already ruled on this?
  factory said PHRASE      what the owner typed before, searched in agent session transcripts
  factory bus ...          messages between threads
  factory threads ...      start or check the tmux threads in threads.tsv
  factory pane-send T X    type one line into a pane, refusing on a permission menu
  factory pane-state T     idle, busy, dialog, limit or unknown
  factory run ...          start a cross-model run in its own window
  factory runs --headless  Codex sessions started with 'codex exec' (runs belong in visible windows)
  factory watch [--loop]   nudges, blocked panes, finished runs (cron or event-driven daemon)
  factory sweep            the Router's mechanical scan
  factory ship ...         follow a feature from merge to users; 'ship ready N' before saying merge-ready
  factory shots PR IMG...  upload screenshots to the images-only branch and print the tags for the PR body
  factory pre-ready [DIR]  run the gates a draft pull request skips (CI steps, pre-push hooks) before 'gh pr ready'
  factory promise          dated rows past due: one line a day to the owner of each
  factory pauses ...       a pause names what ends it: start, end, list, tell
  factory lanes            objectives whose owner has not reported on them: one line a day
  factory liveness         overnight watch scripts whose log went quiet or whose process is gone
  factory standing         work with no end date whose last real result is too old: one line a day
  factory digest           hand new bus traffic and pull requests to the Planner
  factory traces           agent runs over a waste threshold (the digest adds them)
  factory cost             token use per session, and wasteful patterns
  factory reap [--apply]   list, or remove, git worktrees nobody needs
  factory ps [NAME]        list processes without their arguments (those can hold keys); --secrets: names of secrets on command lines
  factory leakcheck        scan a repo against a private deny-list
  factory board ...        work threads pull when free: post, claim with a lease, renew, done
  factory init             create the factory home with an example config

Config: $FACTORY_CONFIG, else $FACTORY_HOME/factory.toml (home defaults to ~/.factory).
"""
from __future__ import annotations

import sys
import time


def _attention(argv) -> int:
    import argparse

    from . import config, tracker
    p = argparse.ArgumentParser(prog="factory attention")
    p.add_argument("--watch", action="store_true", help="redraw every 30 s")
    p.add_argument("--answered", action="store_true", help="also list answers from the last 24 h")
    p.add_argument("--color", action="store_true")
    a = p.parse_args(argv)
    cfg = config.load()
    try:
        return _attention_loop(a, cfg, tracker)
    except KeyboardInterrupt:
        return 0


def _attention_loop(a, cfg, tracker) -> int:
    while True:
        con = tracker.connect(cfg.db)
        text = tracker.attention(con, cfg, color=a.color or sys.stdout.isatty(), show_answered=a.answered)
        con.close()
        if not a.watch:
            print(text)
            return 0
        sys.stdout.write("\033[H\033[2J\033[3J" + text + "\n")
        sys.stdout.flush()
        time.sleep(30)


def _init(argv) -> int:
    from pathlib import Path

    from . import config
    cfg = config.load()
    home = cfg.home
    home.mkdir(parents=True, exist_ok=True)
    for sub in ("briefs", "runs", "threads"):
        (home / sub).mkdir(exist_ok=True)
    example = Path(__file__).resolve().parent.parent / "examples"
    made = []
    for src, dst in (("factory.example.toml", "factory.toml"), ("threads.example.tsv", "threads.tsv")):
        target = home / dst
        if not target.exists() and (example / src).exists():
            target.write_text((example / src).read_text())
            made.append(str(target))
    print(f"factory home: {home}")
    print("created: " + (", ".join(made) or "nothing new"))
    return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "track":
        from .tracker import main as m
    elif cmd == "attention":
        return _attention(rest)
    elif cmd == "decided":
        from .decided import main as m
    elif cmd == "said":
        from .said import main as m
    elif cmd == "pre-ready":
        from .preready import main as m
    elif cmd == "ps":
        from .ps import main as m
    elif cmd == "bus":
        from .bus import main as m
    elif cmd == "threads":
        from .threads import main as m
    elif cmd == "pane-send":
        from .panes import main_send as m
    elif cmd == "pane-state":
        from .panes import main_state as m
    elif cmd == "run":
        from .runs import main as m
    elif cmd == "runs":
        from .headless import main as m
    elif cmd == "watch":
        from .watch import main as m
    elif cmd == "sweep":
        from .sweep import main as m
    elif cmd == "ship":
        from .ships import main as m
    elif cmd == "shots":
        from .shots import main as m
    elif cmd == "promise":
        from .promise import main as m
    elif cmd == "pauses":
        from .pauses import main as m
    elif cmd == "lanes":
        from .lanes import main as m
    elif cmd == "liveness":
        from .liveness import main as m
    elif cmd == "standing":
        from .standing import main as m
    elif cmd == "digest":
        from .digest import main as m
    elif cmd == "traces":
        from .traces import main as m
    elif cmd == "reap":
        from .reap import main as m
    elif cmd == "cost":
        from .cost import main as m
    elif cmd == "leakcheck":
        from .leakcheck import main as m
    elif cmd == "review-rounds":
        from .review_rounds import main as m
    elif cmd == "board":
        from .board import main as m
    elif cmd == "init":
        return _init(rest)
    else:
        print(f"unknown command {cmd!r}; run 'factory --help'", file=sys.stderr)
        return 2
    return m(rest)


if __name__ == "__main__":
    sys.exit(main())
