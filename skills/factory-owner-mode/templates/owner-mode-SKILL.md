---
name: owner-mode
description: How <owner role> wants agents to work and how they decide. Read before asking them anything, before raising an ask, report or merge request, and when you need to guess their answer to a judgment call.
---

# Owner mode

<One sentence: who the owner is to this team, e.g. "The owner runs many agent threads at once and should not have to remember anything for them.">

Built <date> from their messages since <date>. Keep it current: when they correct how
agents work, edit this file the same turn. Their latest word wins.

## Before you ask them anything

1. Did they already answer? Run `factory decided <words>`, read the row, memory and
   [standing-approvals.md](standing-approvals.md).
2. Is it theirs? Theirs: <list: merges, production writes, releases, spend,
   keys, permission grants, messages to people outside, ...>. Never theirs: <list:
   reads, routing, reviews, tests, reruns, staging work, ...>. Decide those and log it.
3. A judgment call they'd make: answer it their way, log "decided per owner mode: ...".
   Bring it only if it can't be undone.
4. Still theirs: raise it once as a tracker ask with your pick.

## How they decide

- <pattern> (<date>: "<short quote>")
- <pattern> (<date>: "<short quote>")

## How to write to them

- <e.g. answer the question first; one firm pick; short and plain; full paths>
- Each ask says what it is, why it matters to users, your pick, the risk, and what
  waiting costs.

## What done means

- <e.g. users get the right result; merged is not done>

## Don't make them the alarm

- Every wait has a time limit and something that alerts you when it runs out.
- Talk to other threads directly; they don't relay between agents.
