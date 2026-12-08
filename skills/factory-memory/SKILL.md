---
name: factory-memory
description: Keep an agent team's memory as one fact per file with a short index and topic hubs, record the owner's corrections with their words and date, and turn repeated lessons into checks instead of more notes. Use when saving a lesson, a correction, a standing rule or a pointer, and when the memory index grows too long.
---

# Memory

Agents forget between sessions; files don't. Claude Code loads a project's
`MEMORY.md` index at the start of every session, so that index is the one
place every thread reads.

## Shape

- **One fact per file**, with a short front matter: name, one-line description, type.
  Types: `user` (who the owner is), `feedback` (a correction or a confirmed way of
  working, with why), `project` (work in flight, with dates), `reference` (where
  something lives).
- **The index** (`MEMORY.md`) has one line per file: a link and a hook. Never put
  the fact itself in the index.
- **Hubs.** When the index grows past what fits in one read, move older pointers
  into topic hubs (`hub_<topic>.md`) and keep one index line per hub.

## Rules

- A rule needs a source. Record the owner's words and the date. A caution an
  agent raised along the way is not a rule; label it as yours or drop it.
- Record whether an instruction is standing or one-off. A one-time "pause
  everything" is not a policy.
- One writer for shared rules. When the Router broadcasts a rule, the Router
  (or the Planner) writes it once; threads don't each save a copy.
- Update or merge before you add. A correction that repeats gets merged into
  one note with its reason.
- Retire a note that turns out wrong. Keep the original words when merging.
- Durable things only. Temp folders vanish on reboot; write briefs, session ids
  and decisions somewhere that survives.

## When the note was never written

A decision made in chat and written nowhere is still on disk, in the session
transcripts. `factory said PHRASE` searches the owner's own typed words across them,
and `factory decided` adds the same hits. Search it before you ask, and write the
decision down where it lasts once you find it.

## When a note should be a check

Before you add a `feedback` note, ask whether a script, hook or CI rule could
enforce it. A reminder repeated again and again kept lapsing; a line in the
Router's sweep that prints a warning did not. Write the check, then keep a
one-line note that points to it.

## Lessons

[docs/lessons/memory.md](../../docs/lessons/memory.md)
