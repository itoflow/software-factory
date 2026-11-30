---
name: factory-models
description: Pick the model and effort for each factory role, write the caps down where agents read them, and watch cost without spending tokens. Use when starting a thread, run or subagent, when setting up model routing for a team, and when the cost sweep flags a thread.
---

# Models and cost

A long-lived thread re-reads its whole history on every turn, so its cost
grows with its context. A message between threads is small by comparison. So the biggest levers are: fewer persistent
threads, the cheapest model that can do each job, and fresh runs for big work.

## Routing by role

Write one line per role in a rules file every agent loads (Claude Code reads
`~/.claude/rules/*.md`). Template: [templates/model-routing.md](templates/model-routing.md).

| Role | Class | Why |
| --- | --- | --- |
| Read-only search, inventories, code surveys | smallest | volume, no judgment |
| Builds, bug fixes, test loops | mid, high effort; or a run on another vendor | most of the work |
| Reviews of another family's build | the other family, or top | a different blind spot |
| Specs, judgment, the owner's update, rules about how agents work | top, high effort | mistakes here spread |
| Contested design rulings | top, rarely | the most expensive seat; feed it only rulings |

## Caps

- Write caps down: the highest effort allowed, the highest model allowed without
  the owner's say-so. A cap in a config file (`[runs] efforts`) beats a cap in a prompt.
- Name the model and effort on every subagent and run you start. An unnamed
  subagent inherits its parent, which may be the most expensive model.
- Match tasks to the tools a runner has; a model that can't reach the tracker
  can't update it.

## Watching cost

`factory cost --hours 4` in every Router scan. Act on its flags in the same scan:

- **Turn storm**: a thread is looping or polling. Stop it; give the wait a deadline.
- **Compaction churn**: the job is too big for one context. Hand it to a fresh run.
- **Expensive wakes**: an idle thread gets woken and re-reads its whole context.
  Message only threads with work, and batch what you send.
- **Finished lane**: close the thread so nothing wakes it.

## Lessons

[docs/lessons/models-and-cost.md](../../docs/lessons/models-and-cost.md)
