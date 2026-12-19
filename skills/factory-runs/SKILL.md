---
name: factory-runs
description: Start a one-shot job on another vendor's coding model (for example Codex) in its own visible tmux window, with secrets stripped from its environment, done when it writes last.md. Use for builds, test loops, code surveys, second-model reviews and leak checks that should not run inside a long-lived thread.
---

# Runs

A run is a fresh agent with one brief and one result file. Long-lived threads
get expensive as their context grows; a run starts clean, does the whole loop
(build, test, fix), writes `last.md` and stops.

```sh
factory run codex review-login ~/code/app-review ~/.factory/briefs/review-login.md --effort high
```

- Opens window `run-review-login` in the factory session, in the given folder.
- Writes `~/.factory/runs/review-login/` with `prompt.md`, `started`, `owner`.
  The prompt gets one line added: write your final report to `last.md` there.
- Removes every environment variable whose name looks like a secret
  (`KEY|TOKEN|SECRET|PASSWORD|...`, set in the config) before the agent starts,
  from both your shell and the tmux server's global environment. A test
  traceback inside the run can't print what isn't there. The filter goes by
  name, so a secret under an innocent name gets through.
- The brief reaches the agent as a command-line argument, which other
  processes of your user can see. Keep secrets out of briefs.
- Refuses an effort outside the configured list. The cap lives in config, not
  in anyone's memory.
- If a CLI asks once to trust a newly created worktree, set `trust_prompt` on
  `[runs.kinds.<kind>]`: `factory run` accepts it asynchronously in the
  background so the launch returns immediately without blocking the caller.
- `runs.refuse` and `runs.first_rules` apply uniformly to every configured run
  kind (so sandbox resource guards protect every CLI, not only one).

## When it ends

The watcher sees `last.md`, opens a due row `run-done-<name>` for the run's
owner (the thread that started it), and pushes one compact `RUN-DONE` bus
message with a short summary and the path to `last.md` (once per run) so the
owner wakes automatically instead of polling panes. Read `last.md` once, act,
then mark the row done. The watcher closes the window once its text has not
changed for ten minutes (`watch.close_read_runs`); judge a window by its text,
never by the terminal's activity time, which an idle agent interface refreshes
every second. Never kill the tmux server.

If the window closes, or its screen doesn't change for 20 minutes, with no
`last.md`, the watcher writes a fallback `last.md` starting `# NO REPORT` with
the screen's tail, so nobody waits forever. A screen waiting on an approval
dialog is named by the dialog's kind instead, with none of the request's text.
If the agent later writes a real one, the watcher reports it again.


## Roles

Name runs by the job, not the vendor. `[roles.<role>]` in the config says which
kind, model and effort you prefer for a job; `factory run <role> NAME ...` uses
it, and `--model` or `--effort` still override. No role is built in: a common
set is a builder, a cross-reviewer from another model family, and a specialist
reviewer for work where one model is known to be stronger (maths, security).
Change a preference by editing one line, not every brief. Never ban a model in a
script: when a model falls out of favour, change the role line, so it can come
back with one edit.

A review is not finished when its first findings land. Once the builder has
made the fixes, start the next round as a new run with its own name (for
example `<name>-r2`), give it the earlier report, and finish only when a round
passes. Every round is a full review by the [review bar](templates/review-bar.md):
FIX only what is reproduced on a practical path and matters; tails and nits
become a stated LIMIT, never code. A new run per round keeps each round's
report and lets the round be counted.

## Rules

- Don't poll a run. Wait for the watcher's `RUN-DONE` bus wake and read
  `last.md` once.
- A builder's follow-up on the same work resumes its session, so it keeps its
  reasons. Each review round is a fresh run, so it isn't anchored on the builder.
- The reviewer comes from a different model family than the builder.
- Give a review the whole why: the owner's words, the history, the spec and the
  bar to judge by. A narrow brief gets a narrow review.
- The bar: a run whose name contains `review` or `interrogate` gets
  [templates/review-bar.md](templates/review-bar.md) added to its prompt. Each
  finding then says whether it was seen, how to reproduce it on the real path,
  who it reaches, and FIX or LIMIT. LIMITs go in the pull request as stated
  limits, not as code. Paste the same file into any reviewer brief you write by
  hand. Force it with `--review-bar on` or skip it with `off`.
- Never start a run headless (`codex exec` in the background): nobody can read or steer
  it. `factory runs --headless [--hours N]` lists Codex sessions started that way;
  put it in the hourly scan.
- A permission check that denied you an action is not a reason to hand that
  action to a run. Report the denial and stop.
- Briefs for runs carry goal, scope, proof and the secret rules. Keep customer
  names and internal ids out of them.

Template for a run brief: [factory-briefs](../factory-briefs/SKILL.md).

## Lessons

[docs/lessons/runs.md](../../docs/lessons/runs.md)
