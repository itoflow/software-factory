# Run: <name>

## Goal

<one paragraph: what to produce and why it matters>

## Context

<the why: the owner's words, history, what was tried, the spec or files to read>

## Scope

- Work in: <folder>. May change: <paths>.
- Read-only: <paths>.

## Proof

<tests to run, outputs to compare, the bar a reviewer will judge by>

## Rules

- No merges, no production writes.
- Do not read environment dumps, build logs or command records that may hold secrets.
  Build, hook and test-runner logs can carry credentials: read them only with grep for
  target names, FAILED/PASSED lines or counts. Never print a whole log, the environment,
  or a full invocation command line.
- Use placeholder names in examples.

## Report

Write your final report to last.md (the path is added below). Start with one line:
DONE, BLOCKED or PARTIAL. Then what you changed, what you ran and its result,
and anything you were unsure of.
