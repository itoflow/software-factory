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

For event-driven delivery (seconds instead of minutes), set
`bus.nudge_after_s = 5` in `factory.toml` and run `factory watch --loop` under
`launchd` or `systemd` instead of (or alongside) the 2-minute cron entry: it
wakes when `bus send` or `board post` touches `.bus_wake`, runs a fast
mail/board pass, and runs the full pass every `watch.loop_full_s` (default
120 s). Both modes share `watch.lock`, so they never race on `watch_state.json`.

## The watcher (`factory watch`)

| Sees | Does |
| --- | --- |
| Unread mail older than `bus.nudge_after_s`, pane idle | Types one notice line: at most once per `bus.nudge_cooldown_s` while nudged mail stays unread, or `bus.new_mail_cooldown_s` (default 15 s) for brand-new mail after prior mail was read. [factory-bus](../factory-bus/SKILL.md#delivery) says when it holds the mail itself |
| Unread mail, pane seen scrolled back for 30 min with no terminal on it touched in that time | Returns the pane to the live view, then the notice line. While someone is reading, it only logs the refusal |
| Unread mail stuck for an hour | Bus alert to the Router. If it is the Router's own mail, a notification to the owner |
| Pane on a permission menu or dialog for 3 min | Tier-1 row on the owner's view and one Router alert naming the pane and the kind of dialog; the alert repeats while it stays open, at the gaps in [`watch.dialog_realert_s`](../../docs/reference/config.md), and the row closes when the pane clears |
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

## Trace cohorts (`factory traces`)

The factory's own agents are not the only ones that waste work: the product's
agents do too, and nobody reads every run. Reading one trace finds a lead; a
change made from one trace tends to fit that run and nothing else. So name the
waste you can count per run (compiles after a review already passed, polls of
one running command, failed tools retried, discovery calls before the first
action, forced fallbacks, turns, tokens) in `traces.counters`, and give
`traces.sources` read-only queries that print those counts per run, marked
with the week each run started in. Once a day the digest shows each pattern as
X of N runs this week against the week before, with up to three example
pointers, plus p50/p90 of minutes, tokens and turns.

The Planner maps each pattern that rose, or that reaches a set share of runs,
to open work and starts one fresh run per pattern that reads its examples
together and names the common cause. Before anyone changes the agent, a prompt
or an eval from one trace, ask for that finding's X of N.

Count waste, not work. Reading before acting can be what gets a plan through
review the first time; a counter for raw reads would teach the agent to skip
them. Count a lookup repeated with the same input and nothing changed in
between, and use `traces.splits` to show exploration beside first-pass
acceptance. If the run store redacts inputs, print how many it kept next to
the repeat count, so a blind counter never reads as no waste.

Say what the cohort cannot see. Runs move between stores (a runtime change can
take a whole class of runs out of the table you read), so list every run from a
store that sees them all, mark the ones whose trace you read with `traced`, and
read a rate only beside that coverage. Count every runtime's runs through the
same counting code: two copies of a counter drift, and one of them ends up
blind to a runtime.

### Reading traces for what you did not expect

Counters find only the waste you already named. To find the rest, read the
agent's reasoning with an open question: what would have got it to a better
answer, or to the same answer with less waste?

- **A stronger model directs; the smallest model reads.** The director picks
  runs, asks follow-ups, groups what comes back and checks it. The readers go
  through the raw traces, which are too long to pay a stronger model to read,
  and return exact quotes with step numbers and one plain sentence each. Use
  only traces cleared for the reader's model, and keep the quotes in a
  restricted report; what you share carries counts.
- **The first pass names nothing.** Pick runs at random, not because a known
  fault is in them. Give readers no category list, example findings, known
  faults or open issues.
- **Check the evidence, not the label.** A finding stands when its trace is in
  the cohort and its quote is in the step it cites. Check that in code if you
  can; the factory ships no quote checker. Never drop a finding because it fits
  no category. When only the tool it names is wrong, take the tool from the
  record or leave the field empty, and keep the finding if it still holds.
- **A true quote can carry a false label.** Before you report a group, the
  director reads five of its findings in the trace. A label that is mostly
  wrong is dropped or counted again.
- **Readers answer; a script saves.** Have each reader return its findings as
  its reply. A reader that writes its own file can stop the whole run at a
  permission prompt.
- **Name and count second.** The director names groups from the findings. Fresh
  readers then check every readable trace in the cohort for each group, without
  being told how common it should be. Report X of N read, with the runs that
  show the opposite.
- **Count what nobody read.** A reader can fail halfway and its trace still
  looks read. Before the first pass, save the list of traces that qualify, the
  rule that made it, and the picks with their random seed; the count uses the
  same list. Each reader's reply names the steps it actually read, those with
  no finding too; compare that with the steps you gave it. For both passes,
  report how many traces qualified, were picked, and were read in full or in
  part, with the steps missing from every reply. Only traces with no missing
  steps count in N.
- **Measure what the readers missed.** The director reads a few raw stretches,
  chosen at random, and reports what the readers left out there.

When the owner spots a waste first, add it as a counter with
`caught_by = "owner"`. The section's last line counts how many counters the
owner caught first and how many the digest did: the digest is working when the
second number grows and the first shrinks.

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
