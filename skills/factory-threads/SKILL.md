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
| router | router | claude | <top model> | high | ~/code/app | | ~/.factory/briefs/router.md | |
| builder | builder | claude | <build model> | high | ~/code/app-builder | | ~/.factory/briefs/builder.md | billing |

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

## Charters

A brief is the first message, and compaction summarizes it away. A thread's
standing mandate (what it owns, what it never does, who it answers to) goes in
`~/.factory/charters/<name>.md` instead. `threads start` passes it to the agent's
system prompt (`[agents.<agent>].charter_flag`), which survives every compaction.
Keep a charter to a header line and a few bullets; put the current task in the
brief or the tracker, not the charter. An agent with no system-prompt flag can
load it through a rules file the agent reads at start, if it has one; then
open each charter with the one thread it applies to, since such a file reaches
every session.

To give a running thread a new charter, resume it from an idle pane (see
*Switching a thread's model*): the flag is read only at start.

## Typing into a pane

Never use raw `tmux send-keys` on an agent pane. An agent pane can show a
permission menu, where typed digits pick an option and Enter confirms it, so a
message can approve a command nobody read. `factory pane-send` refuses when the
pane shows a menu or dialog (exit 2) or is scrolled back (exit 3), and says so
when the line was typed but never sent (exit 5). When it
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

1. Rewrite the restart brief for this restart, then
   `factory threads start --restart-brief ~/.factory/briefs/restart.md`. Resumed
   threads get the restart brief instead of their first brief. A brief older than
   `threads.restart_brief_max_days` is not sent: old rules in it would be read as
   current. A thread whose session a live process already holds (an agent the
   owner reopened by hand, say) is skipped, since two processes on one session
   overwrite each other.
2. The restart brief says what a reboot wipes (temp folders, background jobs,
   local servers, runs in progress) and what survives (repos, commits,
   the tracker, the factory home). A resumed session can bring its timers back, so
   each thread lists them before it sets any. It ends: never re-run a production write;
   read its log first and tell the Router. Template: [templates/restart-brief.md](templates/restart-brief.md).
3. Each thread sends the Router one message: what it lost and what it does next.

## Switching a thread's model

Change the model in threads.tsv, then switch the live session too (in Claude
Code, type `/model <id>` in its pane through `pane-send`). A registry that says
one model while the pane runs another is drift; the Router checks for it.

## Handing a thread to another agent

Moving a standing thread to another agent (another model family, or a fresh
session after a long one) is a warm handover, never an edit alone:

1. Start the incoming thread in its own window with its own bus name. The
   outgoing thread keeps its name and keeps working; new asks still go to it.
2. The outgoing thread writes the hand-off file: every open item, its state,
   the exact wording it gave, who waits on it, and pointers. It then sends
   the incoming thread whatever the file leaves out.
3. Both ask and answer questions on the bus until each is satisfied.
4. Each sends the other and the Router `HANDOVER COMPLETE (<its name>)`. Only
   after both: point the role's bus names at the new window, swap the lines
   in threads.tsv, and close the outgoing window.

An agent that runs every shell command past a confirmation prompt needs its
tracker commands behind one allowlisted wrapper, with its identity taken from
its window and never from an argument, before it can hold a standing lane.

## Lessons

[docs/lessons/threads.md](../../docs/lessons/threads.md)
