---
name: factory-owner-mode
description: Capture one owner's decision rules and standing approvals, from their own words, in a skill every agent reads before asking them anything - so agents stop asking what was already answered and stop guessing wrong. Use when setting up a factory for a new owner, when the owner corrects how agents work, and before any ask, report or merge request to the owner.
---

# Owner mode

The owner runs many threads. They should not have to remember anything for
them, and they should not answer the same question twice. Owner mode is a
skill, written for one owner, that every agent reads before it asks that owner
anything or guesses their answer.

It has two files:

- `SKILL.md`: how this owner decides, how to write to them, what "done" means to
  them. Patterns that held across months, not one-off rulings.
- `standing-approvals.md`: yeses the owner gave once that cover a whole class of
  action. Each with its scope, date and the owner's exact words.

Start from [templates/owner-mode-SKILL.md](templates/owner-mode-SKILL.md) and
[templates/standing-approvals.md](templates/standing-approvals.md). For a filled-in
example, see [example.md](example.md).

## Building it

1. **Gather their words.** Read the owner's messages to agents over weeks:
   chat transcripts, review comments, corrections recorded in memory. Use the
   rawest source you have. Their exact words beat any agent's summary.
2. **Keep patterns, drop rulings.** A pattern shows up across several unrelated
   cases ("question the premise first", "config, not hard-coded values"). A
   ruling settles one case. Patterns go in `SKILL.md`. A ruling goes in the
   tracker, or in `standing-approvals.md` if it covers a class of action.
3. **Every line has a source.** A date and a short quote. A rule with no source
   is an agent's habit, not the owner's; leave it out.
4. **Show them.** The owner reads the draft and strikes what is wrong.

## Using it

Before you ask the owner anything:

1. Check whether they already answered: `factory decided <words>`, the row's
   events, memory, `standing-approvals.md`. A yes inside its stated scope covers
   the case in front of you. `decided` also prints an "Owner said before" block. For a
   decision that may sit only in their chat, search their raw words with
   `factory said "phrase"` before you ask: notes written at the time leave things out,
   the transcript does not. A hit is their word; a hit quoted by an agent is not.
2. Check whether it is theirs at all. List in `SKILL.md` what is theirs (merges,
   production writes, spend, permission grants, messages to people outside...)
   and what never needs them (reads, routing, reviews, tests, reruns...).
3. Before you open a pull request that writes a rule into repo docs, ask whether
   the rule is the owner's own working rule or the repo's. A personal rule
   belongs in their owner-mode skill or in the brief of each thread, not in
   the repo's docs, where every contributor must follow it.
4. For a judgment call they would make, answer it the way they would, log it on
   the row as "decided per owner mode: ...", and bring it only if it can't be undone.
5. If it is still theirs, raise it once as a tracker ask with your pick.

## Keeping it current

When the owner corrects how agents work, edit the skill in the same turn: replace
or merge a line, don't append. Add a standing approval only from the owner's own
words in their own chat; a relay from another agent doesn't count. When the
owner changes their mind, the latest word wins and the old line goes.
