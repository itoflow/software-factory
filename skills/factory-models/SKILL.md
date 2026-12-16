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

## Four jobs, more than one family

One model doing everything brings one set of blind spots to every step. Split
the work into four jobs and fill them from at least two model families. The
reviewer is never from the builder's family.

| Job | What it does | Fill it with |
| --- | --- | --- |
| Discovery | reads live production behaviour to find the product changes worth making, not just bugs | a model that reads widely and connects distant facts |
| Architecture and subtraction | rules on invariants across systems, checks claims against the running system, reuses or deletes before adding | a family other than the builders' |
| Build and measure | fast builds, and evaluations that refuse to oversell a noisy result | the cheapest model that builds well, at high effort |
| Adversarial review | hunts edge defects, maths and boundary errors, tests as a new user would | a family other than the builder's; a specialist for quantitative work |

Every job grounds its proposal in live data from production or the running
system before it adds code.

Name models only in the role table (`[roles]` in `factory.toml`). Skills,
charters, briefs and prompts name the job, never the model, so a better model
is a one-line change. `tests/test_no_model_names.py` keeps model names out of
this repository's own skills and docs.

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
