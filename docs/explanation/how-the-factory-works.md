# How the factory works, and why it has this shape

One owner, many agent threads, one machine. The hard part is not getting
agents to write code. It is keeping the owner's attention for the few calls
only they can make, while nothing else gets lost.

## The problem each part solves

| Without it | Part | With it |
| --- | --- | --- |
| The owner is the only one who remembers what is in flight | **Tracker** | Every promise is a row with an owner and a next-check time. Nothing sits unseen. |
| Questions for the owner scroll away in chat | **Asks** on the tracker, **attention view** | One list, ranked, each ask with a pick. It survives resets. |
| The owner relays between agents, or copies output from one to another | **Bus** | Threads message each other with one shell command. |
| Every agent CLI has its own way to message, or none | **Bus** on SQLite | Claude Code, Codex, Gemini and cron jobs all use the same command. |
| An agent asks for approval in its own window and waits for hours | **Watcher** | A pane on a permission prompt goes on the owner's list in three minutes. |
| A message typed into a pane approves a permission menu | **Pane-safe sender** | Typing refuses when a menu shows. |
| A reboot loses every session | **threads.tsv** | Each thread resumes by session id, with a restart brief. |
| Long-lived threads grow expensive and confused | **Runs** | Big jobs go to a fresh agent with one brief; done is a file. |
| "Merged" gets reported as "done" | **Ships** | A feature is followed until users have it. |
| The Router forgets a step of its hourly scan | **Sweep** | The mechanical half is one command, and a skipped scan shows on the owner's screen. |
| Agents keep asking what the owner already answered | **Owner mode**, **decided** | The owner's rules and standing yeses, in their words, read before any ask. |
| A lesson learned is forgotten next week | **Memory**, then a **check** | One fact per file; a lesson that repeats becomes a script or hook. |

## Three ideas underneath

**One list for the owner.** Everything that needs a human funnels into one
view, kept by one agent. The owner never has to ask "what's waiting on me?",
and agents never ask the owner anything twice.

**Mechanical work runs without a model.** Watching panes, nudging threads,
noticing finished runs, checking disk: these need no judgment, so they run
from cron. They are cheap, they don't forget, and they keep running when a
thread is closed. A model is for judgment.

**A rule that failed twice becomes a check.** Most rules here began as a line
in a prompt. The ones that kept failing (typed keys approving a menu, a skipped
scan, a finished run nobody read) became refusals in a script, cron jobs and
rows that open themselves. The [lessons](../lessons/) record which.

## How work flows

1. The owner asks for something in the Router's chat.
2. The Router opens a row, writes a brief, and starts a thread or a run.
3. The thread works in its own worktree. It logs progress on its row with
   `factory track heard`. It messages the Router only for a decision, a block or
   a finish.
4. A question only the owner can answer becomes an ask on the row: plain words,
   a pick, a tier. The owner sees it on the attention view and answers in the
   Router's chat. The Router records the answer.
5. The thread finishes; a second model from another vendor reviews; the owner
   merges.
6. A ship row follows the feature until users have it.

The owner's part: answer asks, merge, and say when something should change.

## What it costs

A long-lived thread re-reads its whole history on every turn, so its cost
grows with its context. A message between threads is small by comparison. So the shape leans toward few
persistent threads, many short runs, and no wake-ups for idle threads. See
[factory-models](../../skills/factory-models/SKILL.md).

<!-- Placeholder: cost and scale figures. -->

## What it is not

- Not a framework. It is a few hundred lines of Python and some skills. Fork it.
- Not a hosted board. A shared SQLite file is enough while every agent runs on
  one machine. When agents on other machines must join, use a real message board.
- Not a substitute for review. Every change still gets a second model and the owner's merge.
