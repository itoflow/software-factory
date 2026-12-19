# Lessons: runs on other models

### Tracebacks print the environment
**What happened.** A failing test can print the whole process environment into a run's output, which goes to another vendor's model.
**Rule.** Every run starts with secret-looking variables removed from its environment.
**Check.** `factory run` unsets every variable whose name matches `runs.strip_env`.

### Hidden runs nobody could steer
**What happened.** Headless runs wrote to sessions the owner couldn't see, and finished ones piled up.
**Rule.** Every run is a visible tmux window the owner can type into, with one result file. Close the window once its result is read.
**Check.** `factory run` opens `run-<name>`; the watcher opens a row when `last.md` lands. `factory runs --headless [--hours N]` lists Codex sessions started with `codex exec` in the last N hours, so a hidden run shows up in the hourly scan.

### Threads polled their runs
**What happened.** Threads re-read a run's output again and again while it built, spending their own context on waiting.
**Rule.** A run owns its loop: build, test, fix. The thread does not poll; the watcher pushes a wake when the run finishes, and the thread reads `last.md` once.
**Check.** `factory watch` opens the due `run-done-<name>` row and pushes one compact `RUN-DONE` bus message (summary + path, once per run) to the owner when `last.md` lands.

### A run finished without its result file
**What happened.** A worker wrote its report to the screen but not to the file the waiter watched, and the waiter ran to its time limit.
**Rule.** The brief names the result file. Anything waiting on a run also has a deadline.
**Check.** The watcher writes a fallback `last.md` with the screen's tail when the window closes or freezes for 20 minutes. A window frozen on an approval dialog gets the dialog's kind instead, never the request's text, and the run-done message never quotes the screen.

### Follow-ups lost the builder's reasons
**What happened.** Follow-up rounds started fresh runs that re-read everything and lost why earlier changes were made.
**Rule.** Follow-ups resume the builder's session. An independent review gets a fresh one so it isn't anchored.
**Check.** Prompt rule; the run's session id is kept in its folder.

### Same-family reviews missed things
**What happened.** Builds reviewed only by the family that wrote them let judgment errors through. Specs then reached the owner's approval list with no record of who had reviewed them, or with a review from the family that wrote them.
**Rule.** A build or a spec by one model family gets a review from another. The spec ask names the author's family and the review: a finished run, whose kind gives its family, or a named session review.
**Check.** Prompt rule for builds; for specs, `factory sweep` runs the spec gate (`factory/specgate.py`), which takes an ask without that record off the owner's list.

### A reviewer's habits became the change
**What happened.** One model family's reviews kept raising theoretical edge cases, and the builders adopted them, adding guards and settings for cases nobody had seen. The owner retired that family from the factory.
**Rule.** A reviewer's finding is a hypothesis. A theoretical edge case, or a guard for something never seen, is a LIMIT, stated in the pull request, not code. Adopt a FIX only when its Seen, Repro and Reach lines hold up. A retired family neither writes nor reviews.
**Check.** The review bar says so; `spec_review.retired` refuses a spec written or reviewed by a retired family; remove the family's entry from `runs.kinds` so `factory run` refuses it.

### A narrow brief got a narrow review
**What happened.** A design review was launched with a narrow brief and tight limits, and its verdict missed the point.
**Rule.** Give a review the whole why: the owner's words, history, spec, findings, and the bar to judge by. Run it with default settings.
**Check.** Prompt rule; the run brief template has a Context section.

### A denied action handed to a run
**What happened.** After a permission check denied an action, a thread suggested another session run it.
**Rule.** A denial ends the attempt. Report it; don't route around it.
**Check.** Prompt rule in every brief.

### Prompt files can run their own text
**What happened.** An unquoted heredoc runs backticked text as commands while writing a prompt file.
**Rule.** Write prompt files from a file or a quoted heredoc.
**Check.** `factory run` takes a prompt file, never inline text.

### Effort crept up
**What happened.** A build ran at an effort the owner hadn't set.
**Rule.** Efforts are capped in config, not in prompts.
**Check.** `factory run` refuses an effort outside `runs.efforts`.

### A rule in the brief did not stop a local database
**What happened.** Every run brief said not to start a local test database on the shared machine. Runs started them anyway, and each left behind one of the machine's few shared-memory slots. When they filled, every thread's database tests failed. A first fix that only put stand-ins on `PATH` did nothing: the agent CLI runs each command in a login shell, which rebuilds `PATH` from the user's startup files. A later oversight applied the prompt guard only to one run CLI, letting a second CLI hit the same limit.
**Rule.** When a brief rule fails once, make the action fail, and apply sandbox guards uniformly to every run kind. Test the block inside a real run, not only in your own shell.
**Check.** `runs.refuse` gives each listed program a stand-in that prints where to run instead and exits 97, and `runs.first_rules` puts standing rules first — both apply to every configured run kind in `factory/runs.py`.

### Launching a run blocked on a trust prompt
**What happened.** A CLI launched in a fresh worktree asked once whether to trust the folder. Polling for that prompt synchronously inside the launcher blocked the Router for 12 seconds on every launch.
**Rule.** Accept first-seen trust prompts for your own worktrees asynchronously in a detached background step so launch returns immediately.
**Check.** `runs.kinds.<kind>.trust_prompt` in `factory/runs.py`, with a test proving `launch()` returns in under 1.5s while the background watcher sends Enter.

### A shared virtual environment ran another branch's code
**What happened.** To save an install, a thread linked its new worktree's `.venv` to the main checkout's environment. A hook in the worktree ran the package installer, which re-pointed that shared environment's editable packages at the worktree. For half an hour every session using the main checkout imported the worktree's branch.
**Rule.** Every checkout builds its own environment. Never link or share one between checkouts. When it happens, re-sync the environment in its home checkout, and tell every session that used it in that window to re-run what it reported.
**Check.** `factory pre-ready` refuses a worktree whose `.venv` is a link.

### A log count read 0 for events that fire
**What happened.** A thread counted a rare production log event over seven days and got 0, and 0 again for events it knew fire. The log service samples long time ranges and counted totals, about one in ten: one real event read as 10, and eight events in one hour read as 1 over the week.
**Rule.** Count a rare event one day per query, listing the events, not asking for a total. Check the method against an event you know fired before trusting a 0.
**Check.** Prompt rule.

### A rule at the end of the brief came too late
**What happened.** A run listed every process on the machine, with their full command lines, which can hold other programs' keys. The rule against it was in the run's brief, but far down; the run acted on its first steps before it read that far. The launcher put every brief's standing rules at the end.
**Rule.** A rule that must hold from the first command goes at the top of every run's prompt, before the task.
**Check.** `runs.first_rules` in the config; `factory run` puts it first.

### A finished run reported to a name nobody reads
**What happened.** A thread started runs with its window name, in capitals, as the owner. The finished-run notices went to a mailbox no thread reads, and the reports sat unseen.
**Rule.** A run's owner resolves to a thread's bus name, matched on bus name or window name in any case; anything else goes to the Router.
**Check.** `factory watch` resolves the owner before it opens the row and sends the notice; a test covers a window name and an unknown name.

### Finished run windows piled up because the idle check read the wrong clock
**What happened.** The cleanup kept a finished, read run window open while its pane had changed in the last ten minutes, judged by the terminal's activity time. An idle agent interface writes to the terminal every second without changing a character, so almost every window looked active and the hourly pass closed none: dozens of finished windows stayed open until the owner noticed.
**Rule.** Judge a window idle by its visible text: unchanged since a snapshot taken at least ten minutes ago. Close finished windows whose result the owner has read.
**Check.** `factory watch` closes a run window once its run-done row is done and its text has held for `watch.close_quiet_s`.

### A tight cap set before any run crossed it
**What happened.** A hop limit on agent messages was set low before any agent had looped. Ordinary work started to hit it, and the owner asked why it was not higher.
**Rule.** Start a new cap or guardrail (message hops, turns, polls, read budgets) as a generous circuit breaker that stops an unbounded run without choking ordinary work. Measure where real runs land, such as a trace cohort's p90, and tighten only when runs cross it again and again. Do not fence before you see the cattle run.
**Check.** Prompt rule. `factory traces` gives the distribution to set a cap from.
