# CLI reference

One command, `factory`, with subcommands. Every subcommand has `-h`.
Times are UTC. Inputs for times: `now`, `+90m`, `+4h`, `+2d`, `HH:MM`,
`YYYY-MM-DD`, `YYYY-MM-DDTHH:MM`.

Who is writing: `--who NAME` or `FACTORY_WHO=NAME`. Required for every write.

## Tracker

| Command | Does |
| --- | --- |
| `factory track add ID --title T [--owner X] [--waits-on W] [--next +4h] [--due T] [--kind K] [--tier N --ask A --pick P] [--link URL]` | New row. Default next check: 24 h. |
| `factory track set ID field=value ... [--note TEXT]` | Change fields. `next` and `due` are short for `next_check_utc` and `due_utc`. |
| `factory track heard ID TEXT [--next T]` | Progress. Moves "last heard"; a past next check moves to +24 h unless `--next` is given. A parked row keeps its date until you give a new one; so does `bus send --row`. |
| `factory track checked ID [--note TEXT]` | Looked, nothing moved. Doesn't reset "quiet". |
| `factory track done ID TEXT` / `drop ID TEXT` | Close, with a reason. Clears the tier. |
| `factory track answer ID TEXT` | The owner's own answer. Takes the row off their view. |
| `factory track due` | Open rows past their next check or due time. |
| `factory track quiet [--hours 24]` | Open rows with nothing heard for N hours. |
| `factory track doctor [--hours 48]` | Owners that aren't in threads.tsv; rows not moved in N hours. |
| `factory track list [--all] [--owner X]`, `show ID` | Read. |
| `factory track render [--out PATH]` | Write `TRACKER.md`. |
| `factory track batch` | Commands on stdin, one per line, in one transaction. |
| `factory attention [--watch] [--answered]` | The owner's view. `--watch` redraws every 30 s; Ctrl-C leaves. |
| `factory decided WORD ...` | Recorded answers, memory notes and standing approvals that mention every word, then an "Owner said before" block from `said` (left out when there are no transcripts). |
| `factory said PHRASE [PHRASE ...]` | What the owner typed in agent session transcripts (Claude Code and Codex), newest first, `said.hits` per phrase. The first run builds the search index (minutes for many gigabytes); later runs read only added bytes. Skips tool results, injected text, bus nudges and runs the factory started. |

Fields: `title kind state owner waits_on link due_utc next_check_utc last_heard_utc
last_checked_utc flag tier ask pick rank answer answered_utc notes`.
States: `open waiting parked done dropped`. Kinds: `build run ask decision gate
watch cleanup handover objective review promise`. Tiers: `0` not the owner's, `1` answer
now, `2` next, `3` later, `4` waiting.

## Bus

| Command | Does |
| --- | --- |
| `factory bus send TO TEXT [--row ID] [--from NAME] [--any]` | Send. With `--row`, also logs on the row. Max 4,000 characters. Refuses (exit 2) a name that is not a thread, the Router, the owner or in `bus.extra_names`, unless `--any`. |
| `factory bus inbox NAME [--peek]` | Read and mark read, oldest first. `--peek` shows them and leaves them unread. |
| `factory bus who` | Unread counts and the oldest age per recipient. |
| `factory bus send @AREA TEXT [--row ID]` | One copy to every other thread listed for that area in threads.tsv. |
| `factory bus areas [AREA]` | Areas and their threads. |

## Board

Work goes on the board; the bus stays for interrupts (pause, resume, stop, an incident, the owner's answers).
A task belongs to a lane, which is a thread's name. A free thread claims the oldest ready task of its lane
and holds a lease on it; a lease that runs out puts the task back for the lane and tells the poster once.
The watcher tells an idle thread with no live lease that work waits for it, and renews the leases of a
thread whose run is still working.

| Command | Does |
| --- | --- |
| `factory board post --lane L --title T [--brief TEXT \| --brief-file P] [--after ID,ID] [--id ID]` | Add a task. With `--after`, it is ready only once those tasks are done. |
| `factory board claim --lane L [--wait 10m] [--lease 30m]` | Take the oldest ready task and print its brief. One SQL statement, so two threads never get the same task. Exit 3 when nothing is ready. |
| `factory board renew ID \| --mine [--lease 30m]` | Extend your lease on one task, or on all of yours. |
| `factory board done ID TEXT` / `release ID TEXT` | Finish, or hand the task back to its lane. |
| `factory board ready [--lane L] [--count]`, `who`, `lapsed`, `list [--all]`, `show ID` | What could be claimed now, live leases, leases that ran out, the open board, one task with its history. |

## Pauses

A pause names what ends it and when to look again. One row on its own is parked with
`factory track set ID state=parked waits_on="what ends it" next=+7d`. A pause over several rows is one record, and
its rows wait on `pause:NAME`. With `pauses.enforce` on, `track add`, `set` and `heard --next` refuse a parked row
without a reason in `waits_on` and a next check ahead, at most `pauses.max_days` away. They also refuse a waiting or
parked row whose `waits_on` names a `pause:NAME` that is not on.

| Command | Does |
| --- | --- |
| `factory pauses start NAME --stops WHAT --ends WHEN --by T` | Record a pause: what it stops, what ends it, and when to look again (at most `pauses.max_days` ahead). A name has 40 characters at most. |
| `factory pauses end NAME` | End it. Every waiting or parked row that names `pause:NAME` opens, due now, and its owner is told. If a message cannot be written, nothing changes and the pause stays on. `FACTORY_WHO` names who ended it on the rows. |
| `factory pauses list` | Pauses still on, and parked rows past their date. |
| `factory pauses tell [--dry-run]` | An owner is told when a parked row's date passes (once for each date). The Router gets, once a day, each pause past its date and the rows 3 days or more past theirs; a pause stays in that list until it is ended, as no command moves its `--by`. `factory sweep` runs it when `pauses.enforce` is on. |

A list too long for `bus.max_chars` goes out as several messages, with every row id whole.

## Threads and panes

| Command | Does |
| --- | --- |
| `factory threads start [NAME ...] [--restart-brief PATH]` | Create the tmux session and missing windows from threads.tsv. Safe to rerun. |
| `factory threads status` | Each thread's pane state and unread mail. |
| `factory pane-state TARGET` | `idle`, `busy`, `dialog`, `limit` or `unknown`. |
| `factory pane-send TARGET TEXT` | Type one line and Enter. Exit 2: refused, the pane shows a menu or dialog. Exit 3: refused, the pane is scrolled back. Exit 1: no such pane. |

## Runs

| Command | Does |
| --- | --- |
| `factory run KIND NAME WORKDIR PROMPT_FILE [--effort E] [--model M] [--owner NAME] [--review-bar auto\|on\|off] [--pr N\|none] [--triage FILE] [--smell TEXT]` | Start a run in window `run-NAME`. Done when `<home>/runs/NAME/last.md` exists. Review runs get the review bar and are counted per pull request. Every round is a full review; round 2 or later needs `--triage` (one line per finding, `REPRODUCED FIX` or `REJECTED LIMIT`), shown to the reviewer; round 3, or a file flagged in two or more rounds, needs `--smell 'SMELL: <area>: architectural\|ownership\|local - <why>'`. |
| `factory review-rounds audit [--days 7]` | Pull requests with rounds run without a triage, or files flagged in several rounds, with the smell diagnosis given. |
| `factory runs --headless [--hours N]` | Codex sessions started headless (`codex exec`) in the last N hours (default 2): start time and working folder, one per line; nothing when none. Runs belong in visible windows. Reads the first line of each session file under `runs.codex_sessions`. |

## Cron jobs and sweeps

| Command | Does |
| --- | --- |
| `factory watch [--dry-run] [--loop]` | Watcher pass (cron every 2 min, or event-driven daemon with `--loop`, serialized by `watch.lock`). In `--loop`, `.bus_wake` triggers fast mail/board passes (re-checking busy panes every `watch.loop_busy_retry_s` and blocked ones every `watch.loop_blocked_retry_s`), and a full pass runs every `watch.loop_full_s`. Ignored unread mail keeps `bus.nudge_cooldown_s`; brand-new mail after prior nudged mail was read uses `bus.new_mail_cooldown_s`. A pane that stops showing a dialog or limit, or whose window closes, ends that episode: the next one alerts anew. A different dialog in the same pane also starts a new episode, and a dialog that stays open alerts again after each gap in `watch.dialog_realert_s`, the last one repeating. An alert names the pane and the kind of dialog, never text from the request. A list of conversations open beside the chat counts as a dialog. With `watch.router_unreached_minutes` set, it tells `watch.router_unreached_tell` when nothing can be typed to the Router. |
| `factory sweep [--no-ships] [--no-cost]` | The Router's mechanical scan. Exit 1 if a step failed (then it doesn't stamp). With ships on, it runs the merge gate, `ship unasked --notify`, `ship stalled --notify` and the spec gate (`spec_review`): a spec ask without a review by another model family comes off the owner's list and its owner hears. It ends with the script lines `bus.hold` kept back, and marks them read once the report is written. |
| `factory ship add ID --title T [--prs N,N] [--owner NAME] [--after-release S] [--watch S]` | Register a ship before asking for the merge. The owner (default: the Router) gets its owed rows. |
| `factory ship set ID [--prs N,N] [--after-release S] [--watch S] [--title T] [--owner NAME]` | Change an existing ship's fields. An unknown id is refused. |
| `factory ship gate` | Re-run `ship ready` for every merge ask on the owner's list (a `merge-N` row, or a PR number beside "merge" or "queue"). One that no longer passes, or whose ask lacks a `failed, not required by the queue` line that `ready` printed, comes off the list and its owner hears; a merged one closes. `factory sweep` runs it. |
| `factory ship unasked [--notify]` | Our open pull requests (`ships.author`) that are out of draft and clean on the code host, not set to merge or queued, and named by no merge ask on the owner's list. `--notify` tells the Router once per pull request head. `ships.handed_off` leaves out pull requests someone else now owns. A held one prints as `held:`. With `ships.open_unasked_after_hours` set, `--notify` instead puts overdue asks on the list and names the rest to the Router in one message, at once when one joins them and again every that many hours; without `--notify` nothing is opened or sent. |
| `factory ship hold N "why"` | Write why a ready pull request of ours waits. It lasts for the head it has now, `ships.hold_days` at most. |
| `factory ship stalled [--notify]` | Our open pull requests that are out of draft, blocked (failing check, open review thread or conflict) and without a commit for `ships.stalled_ready_hours`, and drafts quiet for `ships.stalled_draft_hours`. Hand-offs and the `ships.parked_label` label are left out. `--notify` sends the Router one digest and each owner one line, once per pull request head a day. The owner is the owner of the row that asks for its merge, else the last thread that began a bus message with `MERGE ASK` or `READY` for it in 7 days, else the owner of the newest open row whose title, then whose notes, name it. |
| `factory shots PR IMAGE...` | Commit screenshots to the images-only branch (`shots.branch`, checked out at `shots.worktree`), push, and print `<img>` tags pinned to that commit for the PR body. Refuses non-image files on the branch and a pre-push hook in its worktree. |
| `factory ship launched/done/list/check [--rows]` | Ship rows. Cron `check --rows` every 30 min; it opens owed rows for the owner and sends them one line. |
| `factory ship ready N [--reread]` | What "merge-ready" must show for pull request N. Exit 1 names each blocker: merged or closed, draft, a base CI doesn't test (`ships.ci_bases`; with `ships.stacks`, a layer of an open stack on one of them is judged against the stack's base), unresolved threads, running checks, failing checks the base branch does not fail the same way (`factory/inherited.py`), conflicts, a merge state GitHub still has not computed after four reads. With `ships.required_checks_ran`, it blocks checks that did not run. With `ships.try_merge`, it blocks a head that does not fit today's base, and prints `not checked` when it could not try. With `ships.real_run`, every pull request that changes production code (outside `ships.local_paths`) needs a `Real run:` line (refusing empty templates and self-exemptions), printed beside the title and carried onto automatic merge asks. With `ships.outside_read`, a model from another family than the builder's (recorded in `ships.builders`) reads the exact diff via `factory run` once nothing else blocks and must give answer text before each of the three `FINE` dispositions and a standalone `PASS`; a verdict is good for one head commit, its merge base, the title and the description, so any push or edit needs a fresh read (`--reread` retries after a failed read; no body line, tracker row, ship row or bus message waives it or picks the builder's lab). With `ships.agent_text_paths` set, it also lists the agent text the PR adds, warns on lines fitted to the tests, and blocks without the body lines the agent-text check needs (`Held-out prompts:`, `Traces read:` or `Held-out reader:`, `Must not degrade:`, `After release:`). Needs `gh`. |
| `factory ship stack N` | With `ships.stacks`: `ship ready` on each unmerged layer of stack N, bottom first, up to the first that fails or is closed without merging. Prints one `MERGE ASK` (carrying any inherited-failure lines the gate requires) for the layers that pass, naming the top one. Exit 1 when a layer is not ready or closed without merging, 2 when stacks are off, no open stack N matches, or the code host could not be read. |
| `factory pre-ready [WORKTREE] [--list]` | Run the gates a draft pull request skips: the steps of one CI job (`preready.job`, `step_prefix`), every pre-push hook that takes no file names, and `preready.extra`. Prints PASS, FAIL, SKIP or NOT RUN per gate and at most 8 filtered lines per failure. Exit 1 on any FAIL or NOT RUN. `--list` shows the gates without running them. |
| `factory lanes [--dry-run]` | Objectives whose owner has not reported on them for `lanes.weekday_hours` (`weekend_hours` on Saturday and Sunday): one bus line a day to the owner. Rows in state `waiting` are listed, not nudged. In the hourly scan. |
| `factory liveness [--dry-run]` | Overnight watch scripts listed under `[[watches]]`: a log quiet past `quiet_min` or a process that is gone gets one bus line a day per watch and per kind of problem (quiet, gone, missing), so a new kind the same day still sends. A stopped or zombie process does not count as running. In the hourly scan. |
| `factory standing [--dry-run]` | Work with no end date listed under `[[standing]]`: when the last result its command prints is older than `days`, the owner gets one bus line a UTC day until there is a new result; an answer does not stop it. A command that fails, runs over 60 s, prints no date or prints one more than a day ahead of UTC is told the same way. In the hourly scan, so its commands run each time. |
| `factory promise [--dry-run] [--list]` | Dated rows past due: one bus line a day to each row's owner; lists rows a day late and `promise` rows with no due time. In the hourly scan. |
| `factory digest [--dry-run]` | New bus messages (and, with `digest.prs`, new pull requests) to a file; one line to the Planner. Cron every few hours. |
| `factory traces [--days N]` | Each waste pattern as X of N agent runs this week against the week before, with example pointers, p50/p90 spread and shares. The digest adds it once a day when `traces.sources` is set. |
| `factory reap [--apply] [--repo DIR ...]` | List git worktrees nobody needs; `--apply` removes them (clean, HEAD on a remote branch, not in use, PRs merged or closed, or no PR and older than `reap.min_age_days`). Cron once a day. |
| `factory cost [--hours 4] [--json]` | Turns, tokens, compactions per Claude Code session; flags. |

## Other

| Command | Does |
| --- | --- |
| `factory init` | Create the factory home with an example config and threads.tsv. |
| `factory ps [NAME]` | Your processes: pid, age, command name, working folder. Never their arguments or environment, which can hold keys. `NAME` keeps commands whose name contains it. |
| `factory ps --secrets [--unexpanded] [NAME]` | Only the processes whose command line carries a secret, with the names that matched and never a value: `NAME=` pairs whose name holds KEY, TOKEN, SECRET, PASSWORD or CREDENTIAL; flags such as `--token`, `--api-key`, `--password`, `--secret`; header words such as `x-...-api-key`, `authorization:`, `bearer`. A name whose value starts with `$` is shell text, marked `(unexpanded)` and left out unless `--unexpanded` is given. Its own process is never listed. |
| `factory leakcheck [--denylist PATH] [--staged] [--no-history] [--repo DIR]` | Scan a repo against a private deny-list. Exit 1 on any finding. |
