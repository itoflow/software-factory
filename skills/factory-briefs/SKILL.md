---
name: factory-briefs
description: Write the brief that starts a new factory thread or run - identity, the owner's ask in their words, settled decisions, method, scope, proof, limits, and how to report. Use before launching any thread or multi-hour run, and when a run comes back having solved the wrong problem.
---

# Briefs

A thread knows only its brief and what it can read. Most bad runs trace back
to a brief built from a summary instead of the source.

Start from [templates/thread-brief.md](templates/thread-brief.md). For a run on
another vendor's model, [templates/run-brief.md](templates/run-brief.md).

## What every brief carries

1. **Who and where.** The thread's name (its bus and tracker name), its tmux
   window, its worktree and base branch.
2. **The owner's ask, quoted** with its date. Their words, not your summary.
3. **Settled decisions**, each marked "don't reopen", with the reason. When a
   later ruling replaced an earlier one, say which.
4. **Method.** Answer four questions before launch:
   - What would a top practitioner do here that nobody asked for?
   - What is the rawest material to start from (logs, rows, transcripts, the
     code) instead of someone's digest of it?
   - Which methods and tools, by name, and what each is for?
   - What check from outside the author shows the result is right?
   For hot-path or scale work, also name the representative workload and metric, estimate the relevant hardware bound (bandwidth, cycles, cores, or frame time), and iterate on measured gains until near it or account for any material remaining gap; reject workaround caches, timeouts, limits, or caps that mask slow code, and keep cold bugfixes simple.
5. **Scope.** Which paths it may change, which it must not, and what it hands
   back instead of changing. When the design is still open, the brief gives
   the owning thread the problem, principles, hard limits and settled
   decisions, and leaves the open choices to it (recorded in its spec when the
   work needs one). A build brief carries the settled design or links to it.
   Label any sketch of a solution "example, not a requirement".
6. **Proof.** What must run, where, and who reviews it (a different model family).
   A review brief includes the [review bar](../factory-runs/templates/review-bar.md).
7. **Limits.** What needs the owner's own words (merges, production writes,
   spend, anything outward). No secrets in the brief. Model and effort caps.
8. **Report.** The exact bus command with the row id. A first report by a stated
   time, then only on a decision, a block or a finish. Progress goes on the row.

## Keep it short

A brief sets role, scope and limits. Guidance that applies at one moment works
better in a tool's output or a hook at that moment than in a long brief read
once at the start. When a rule fails, rewrite it; don't append a clause.

## Other briefs

- **Restart brief**: what a reboot wiped, what survived, never re-run a
  production write, report once. See [factory-threads](../factory-threads/SKILL.md).
- **Switch brief** (model changed): context is intact, background jobs
  stopped, list your timers and set only the missing ones, the standing rules in five lines, "continue where you were".

## Lessons

[docs/lessons/briefs.md](../../docs/lessons/briefs.md)
