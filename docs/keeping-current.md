# Keeping this repo current

This repo describes a factory we run every day. It is only useful if it stays
true to that factory, so we plan for the two to become one.

## Phase 1: the repo (now)

We wrote this repo from our private setup: its scripts, its skills, and the
lessons in our notes. The scripts here are rewritten, general versions of
ours. Names, paths and anything about our product stay out. A private
deny-list and a second-model review check that.

In this phase the two can drift. When we change our private setup, we copy
the change here by hand. So that this never waits on someone remembering, a
daily cron script (no model call) lists the private factory files changed since
the last push here and sends the thread that keeps this repo one line to port
them.

## Phase 2: our factory runs on this repo

The goal is one copy. Our private setup will use this repo's `factory` command
and skills, and keep only what is ours outside it:

- `factory.toml` and `threads.tsv` in a private factory home;
- our briefs, memory and owner-mode file;
- the deny-list.

The steps:

1. Move our tracker data into this schema (one script, run once, then deleted).
2. Point our cron jobs and threads at this repo's command.
3. Run both side by side for a few days; compare what each one flags.
4. Retire the private scripts.

From then on, a fix to the factory is a change to this repo, reviewed like any
other, with its lesson added to [docs/lessons/](lessons/) in the same change.

## How we keep it honest

- Every lesson names the check that enforces it, or says "prompt rule". A
  prompt rule that fails again becomes a check here.
- The deny-list check runs on every commit and in CI, so a private name can't
  slip in through a lesson or an example.
- The quickstart runs in CI, so the first page a reader tries keeps working.
