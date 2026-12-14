---
name: factory-sweeps
description: Set up and read the factory's no-token checks - the 2-minute watcher (bus nudges, blocked panes, finished runs), the Router's sweep, and the cost sweep - and decide what belongs in cron instead of a prompt. Use when installing the factory's cron jobs or when a lapse keeps recurring.
---

# Sweeps and watchers

Anything that needs no judgment runs as a plain cron job with no model
behind it. It costs nothing, it doesn't forget, and it survives a thread
being closed. Judgment stays with the Router.

## Install

Run `crontab -e` and add these lines. The first runs the watcher every
2 minutes, the second checks ships owed every 30 minutes, and the third hands
new bus traffic to the Planner every 2 hours.

```text
# every 2 minutes: nudges, blocked panes, finished runs
*/2 * * * * FACTORY_HOME=$HOME/.factory $HOME/.local/bin/factory watch >> $HOME/.factory/watch.log 2>&1
# every 30 minutes: ships owed (opens Router rows)
*/30 * * * * FACTORY_HOME=$HOME/.factory $HOME/.local/bin/factory ship check --rows >> $HOME/.factory/ships.log 2>&1
# every 2 hours: digest of new bus traffic for the Planner
5 */2 * * * FACTORY_HOME=$HOME/.factory $HOME/.local/bin/factory digest >> $HOME/.factory/digest.log 2>&1
# once a day: remove git worktrees nobody needs (run once without --apply first and read the list)
8 3 * * * FACTORY_HOME=$HOME/.factory $HOME/.local/bin/factory reap --apply >> $HOME/.factory/reap.log 2>&1
```

Cron runs with a bare PATH. Give the full path to `factory`, and make sure
`python3` in that PATH is 3.11+ (or set `FACTORY_PYTHON` in the cron line). Read
the log after the first run: a cron line that never ran looks the same as one
that found nothing.

## The watcher (`factory watch`)

| Sees | Does |
| --- | --- |
| Unread mail older than 2 min, pane idle | Types one fixed notice line, at most once per 10 min per thread |
| Unread mail stuck for an hour | Bus alert to the Router |
| Pane on a permission menu or dialog for 3 min | Tier-1 row on the owner's view; closes when the pane clears |
| Pane at a usage limit | Row for the Router: move the work or wait |
| A run's `last.md` | Due row for the run's owner |
| A run window gone, or frozen 20 min, with no `last.md` | Fallback `last.md` and the same row |
| Free disk under `disk.min_free_gb` | Bus alert to the Router (repeats every 6 h while low); one line when it recovers |

It writes `~/.factory/watch.heartbeat` each pass. If that file is old, the
watcher isn't running.

## The Router's sweep (`factory sweep`)

The mechanical half of the hourly scan, in one command: disk, due rows, quiet
rows, open asks, thread states, unread mail, finished runs, promises past due,
ships owed, cost. `factory promise` sends each row past its due time one line
a day to its owner, so a date never depends on someone remembering it.
It stamps `~/.factory/.last_full_scan` only when every step ran; the owner's
view marks itself stale after two hours. See [factory-router](../factory-router/SKILL.md).

## The Planner's digest (`factory digest`)

The Router sees most findings but has no time to connect them. The digest
writes every bus message since the last pass (and, with `digest.prs`, new pull
requests) to a file and sends the Planner thread one fixed line: link each
finding to the other rows and threads it touches, send a fault class to its
`@area`, and tell the Router the count. It waits until there are at least
three messages. Set `router.keep_informed = { planner = 4 }` so the sweep
warns when the Router stops sending the Planner decisions and merges.

## Trace waste flags (`factory traces`)

The factory's own agents are not the only ones that waste work: the product's
agents do too, and nobody reads every run. Name the waste you can count per run
(compiles after a review already passed, polls of one running command, turns,
tokens, failed tools retried, minutes from the ask to the result) in
`traces.counters`, and give `traces.sources` read-only queries that print those
counts per run. Set each threshold near the 95th to 99th percentile of a week of
runs, or most runs get flagged and none get read. The digest then lists each run
over a threshold once, as a pointer rather than its id, and asks the Planner to
map it to open work and start one fresh run to read the trace.

When the owner spots a waste first, add it as a counter with
`caught_by = "owner"`. `factory traces --weekly` reports how many the owner
caught first and how many the digest did: the digest is working when the second
number grows and the first shrinks.

## The worktree reaper (`factory reap`)

Agents open a worktree per task and rarely remove one; each holds a checkout
and its build output. `reap` removes a worktree only when it is clean, its
HEAD is on a remote branch, no thread, pane or process uses it, and its pull
requests are all merged or closed (or it has none and is older than
`reap.min_age_days`). It re-checks just before removing, never forces, and
never touches remote branches. Each kept worktree prints its reason.

## The cost sweep (`factory cost`)

Reads Claude Code's local transcripts and prints, per session: turns, tokens,
compactions, models. Flags: a turn storm (a loop or polling inside a thread),
compaction churn (the job is too big for one context; hand it to a fresh run),
and expensive wakes (an idle thread woken to re-read its whole context). Money
figures appear only if you put prices in the config.

## When a lapse repeats

If you write the same reminder twice, write a check instead: a cron line, a
refusal in a script, a hook, a CI rule. Every row in the watcher table exists
because a prompt rule failed at least once. See [docs/lessons/sweeps.md](../../docs/lessons/sweeps.md).
