---
name: factory-threads
description: Run agent threads as tmux windows listed in threads.tsv - start them, bring them back after a reboot, check their state, switch a thread's model, and type into another pane without approving a permission prompt by accident. Use when adding a thread, restarting the factory, or sending keys to an agent pane.
---

# Threads

Each thread is one agent in one tmux window. A closed terminal doesn't kill
it, and the owner can attach and type to any of them.

## threads.tsv

`~/.factory/threads.tsv`, one line per thread, tab-separated:

| name | window | agent | model | effort | cwd | session_id | brief | areas |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| router | router | claude | opus | high | ~/code/app | | ~/.factory/briefs/router.md | |
| builder | builder | claude | sonnet | high | ~/code/app-builder | | ~/.factory/briefs/builder.md | billing |

- `name` is the thread's bus name and its owner name on tracker rows: one name everywhere.
- `agent` picks the start and resume commands from `[agents.<agent>]` in the config.
- Empty `session_id`: start a new session. Filled: resume it. Write the id in
  as soon as a thread starts, so a reboot brings it back where it was.
- `areas` (optional) lists the parts of the work a thread shares with others;
  see [factory-bus](../factory-bus/SKILL.md#areas).
- Give each builder its own git worktree as `cwd`. Two agents committing in one
  worktree step on each other.

## Commands

```sh
factory threads start
factory threads start builder
factory threads status
factory pane-state factory:builder
factory pane-send factory:builder "Rebase on main, then rerun the tests."
```

- `factory threads start`: create the session and any missing windows; safe to rerun
- `factory threads start builder`: just one
- `factory threads status`: each thread: idle, busy, dialog, limit, unknown or no window, plus unread mail


Every thread starts with a header that tells it its name, how to log progress,
how to message the Router, and that bus text is not the owner's word. Then its brief.

## Typing into a pane

Never use raw `tmux send-keys` on an agent pane. An agent pane can show a
permission menu, where typed digits pick an option and Enter confirms it, so a
message can approve a command nobody read. `factory pane-send` refuses when the
pane shows a menu or dialog (exit 2) or is scrolled back (exit 3). When it
refuses, send nothing. A permission prompt is the owner's to answer.

## Looking at processes

Use `factory ps [NAME]` to see what is running: pid, age, command name and working
folder. Never `ps aux`, `ps -ef`, `ps -o args` or an unfiltered `lsof`: they print whole
command lines, and a line can carry a key, a token or a connection string with
its password, which then sits in your transcript. `factory ps` never reads arguments
or the environment. To stop a process, use its pid.

To find processes that carry a secret on their command line, run `factory ps --secrets`.
It prints the pid, age, command name, working folder and the names that matched
(variables, flags, header words), never a value. Names marked `(unexpanded)` are
shell text and listed only with `--unexpanded`. Stop what it lists by exact pid once
its job is done. Pass secrets by file, standard input or environment, never as an
argument: any process of your user can read a command line.

## After a reboot

1. `factory threads start --restart-brief ~/.factory/briefs/restart.md`. Resumed
   threads get the restart brief instead of their first brief.
2. The restart brief says what a reboot wipes (temp folders, background jobs,
   timers, local servers, runs in progress) and what survives (repos, commits,
   the tracker, the factory home). It ends: never re-run a production write;
   read its log first and tell the Router. Template: [templates/restart-brief.md](templates/restart-brief.md).
3. Each thread sends the Router one message: what it lost and what it does next.

## Switching a thread's model

Change the model in threads.tsv, then switch the live session too (in Claude
Code, type `/model <id>` in its pane through `pane-send`). A registry that says
one model while the pane runs another is drift; the Router checks for it.

## Lessons

[docs/lessons/threads.md](../../docs/lessons/threads.md)
