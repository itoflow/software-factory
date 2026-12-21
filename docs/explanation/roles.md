# Roles

A role is a job a thread does, not a person. One machine runs a few persistent
threads plus short runs that come and go.

## Owner

The one human. Answers asks, merges, sets direction, corrects how agents work.
Talks to the Router and reads the attention view. Doesn't relay between agents.

## Router

The one thread the owner talks to. Hands out work, keeps the tracker, runs the
hourly scan, decides what is its own call, brings the owner decisions with
picks, and sends a short update each scan. It routes; it doesn't build. It stays
lean and non-blocking — dispatching real work to standing tmux threads or
visible `factory run` windows and yielding so the owner can reach it
immediately, relying on watcher `RUN-DONE` bus wakes instead of polling panes,
and codifying owner lessons permanently into skills, entry files, or checks.
See [factory-router](../../skills/factory-router/SKILL.md).

## Planner

A long-term memory and planning layer. It hears about every item the Router
handles (approvals, merges, blockers, decisions) so it can link work across
lanes, keep the parked list and the "delete later" list, and notice patterns,
for example the third fix on one mechanism in a week. It defines studies and
hands them to the Router; it doesn't run them.

Because it sees every lane, it also catches a patch that will be rewritten:
when a fix that replaces the patch is an open pull request with an expected
ship date its owner has confirmed, the Planner links the two and tells the
patch's owner and Release. Unless Release grants the exception in
[the lesson](../lessons/sweeps.md#a-patch-shipped-while-its-replacement-was-ready),
the patch's owner moves anything still needed into the replacing pull request
and closes the patch.

A check keeps this honest: with `keep_informed = { planner = <hours> }`
in the config, the Router's sweep warns when the Router hasn't sent the
Planner anything for that long. A reminder in a prompt kept lapsing before that
line existed.

## Architecture

Design rulings and invariants only, on the strongest model, and rarely. It
designs from first principles (starting from the data and its single owner),
subtracts before adding, and runs a whole-repository concept-duplication sweep
before approving a spec or design — collapsing two or more sibling copies of a
domain concept (Rule of Two) onto one shared owner or requiring a neutral seam
plus a filed consolidation row. It gets the one question that changes a design,
with the facts already gathered. It does not get status, counts, routine reads
or coding tasks; it sends those back.

## Release

One mandate: cut releases, check every changed surface on staging and then
production, own the release judgment. Feature threads report evidence to it.

## Builders

One thread per piece of work, each in its own git worktree. More and more,
builds go to runs instead: a fresh agent with one brief, which does the whole
loop and writes `last.md`.

## Watchers

No model. Cron jobs: the watcher (nudges, blocked panes, finished runs), ship
check, cost. They open and close tracker rows, so their findings reach the
Router the same way everything else does.

## Runs

One-shot jobs, often on another vendor's model, in a visible window: builds,
test loops, code surveys, second-model reviews. Read once when they finish.

## What we tried and dropped

**Sub-routers (lane leads).** One lead thread per lane, each with its own
board, reporting to the Router. We sketched it and dropped it. It adds a second
lossy summary between the work and the owner, and a second copy of state per
lane. Many tracker rows fit no lane, and many fit two or more. And
the cost it aimed to cut was mostly not in the Router's messages but in
long-lived threads re-reading their own history. What we did instead: fewer
persistent threads, builders moved into runs, pollers moved into cron.

**Progress through the Router.** Threads sent progress to the Router, which
summarized it for the owner. Inbound messages and spend both rose. A rule that
asked agents to pick the right channel failed; what worked was making the
tracker the place for progress and the bus for decisions, blocks and finishes only.
