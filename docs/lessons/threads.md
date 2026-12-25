# Lessons: threads, tmux and panes

### Typed keys can approve a permission menu
**What happened.** Text typed into another agent's pane can land on an open permission menu, where a digit picks an option and Enter confirms it. That approves a command nobody read.
**Rule.** Type into another pane only through the guarded sender. If it refuses, send nothing; the menu is the owner's to answer.
**Check.** `factory pane-send` refuses on a menu or dialog (exit 2) and in scroll-back (exit 3).

### A thread sat on a question in its own window
**What happened.** A thread asked the owner a question as a dialog in its own window and waited. Its queued mail waited too. The hourly scan would have found it up to an hour late; the owner found it first.
**Rule.** Questions for the owner go to the Router as messages, never as dialogs. Any pane stuck on a dialog reaches the owner within minutes.
**Check.** `factory watch` turns a dialog shown for three minutes into a tier-1 row and closes it when the pane clears.

### A test chat's question froze the thread that started it
**What happened.** A thread started a test chat through a tool server and returned the server's reply as it was. The agent program followed the chat in the background, and when the chat asked a question, it opened a form in the thread's window. Two threads stopped this way, one for more than three hours. The form has no numbered options, so neither the watcher nor the guarded sender took it for a dialog.
**Rule.** Start a test chat without following it: don't return the server's reply as it came; return an object of your own that holds the chat's id. Then ask for the chat's status in separate calls, and answer its questions in the chat's own page. Leave permission prompts to the owner.
**Check.** `panes.DIALOG_RE` matches the form, so `factory watch` alerts on it and `factory pane-send` refuses; tests cover the form and a reply that quotes it. Starting a chat unfollowed is a prompt rule.

### A shortcut link stopped a night's work
**What happened.** A thread linked its scratch folder to a folder of results elsewhere, and its helpers wrote through the link. The agent program asked before the first write through the link, and the question waited eleven hours for a yes. Files the same helpers wrote to that folder by its real path had passed the program's automatic check.
**Rule.** Where a thread may already write, it writes by the real path, never through a link from its scratch folder. Have helpers return their results and let one script save them.
**Check.** Prompt rule.

### A rating question held a lead's mail
**What happened.** An agent program asked its user to rate it. The question took the place of the input box in a lead's window, so nobody could type to it, and the lead's mail waited half an hour. The alert called it a permission dialog, which nobody but the owner may answer.
**Rule.** Turn such questions off where threads start, with a setting that holds for that session only, and leave the owner's settings file alone. Name the kind of dialog in every alert, so a rating question never reads as a permission prompt. If a script presses Skip for a session already open, it does so only when that question is the one thing waiting, word for word, and only with a key that no permission prompt takes as an answer.
**Check.** `factory watch` names it "rating survey" and `factory pane-send` refuses; a test covers both. Turning it off belongs in the start command in `[agents]`.

### A reboot lost every thread
**What happened.** After a restart, agent sessions were gone and their in-session timers with them. Session ids had to be dug out of transcript files.
**Rule.** Every thread's session id is written down as soon as it starts. After a reboot, threads resume by id with a restart brief that says what was lost, and each checks its own timers and sets the missing ones.
**Check.** `threads.tsv` holds session ids; `factory threads start --restart-brief` resumes them.

### The registry said one model, the pane ran another
**What happened.** A thread's model was changed in the registry, but the live session kept the old one until someone noticed.
**Rule.** Change the live session in the same step as the registry.
**Check.** Prompt rule. The Router compares the two in its scan.

### The Router started building
**What happened.** The Router spawned helpers for chores and read-only digging, which filled its context and made it the builder.
**Rule.** The Router routes, decides and verifies. Work goes to the owning thread or to a fresh run with a brief.
**Check.** Prompt rule in the Router skill.

### The expensive design thread became a status channel
**What happened.** The design thread got release timing, counts and ops questions, and filled the owner's view with them.
**Rule.** The design thread gets only questions that change a design. Status, counts and ops go to the Router.
**Check.** Prompt rule in each brief.

### Two agents in one worktree
**What happened.** Two agents writing in one checkout step on each other's edits, and one's commit can pick up the other's half-done work.
**Rule.** One worktree per builder. If two must share, commit after both stop.
**Check.** Prompt rule; `threads.tsv` gives each thread its own folder.

### Background waits that never ended
**What happened.** Shell waiters ran for many hours. Some busy-looped; some matched their own command line and could never exit.
**Rule.** Every wait has a deadline and a sleep, and waits on a process id or a file, never on a name pattern.
**Check.** Prompt rule.

### Facts read from a stale checkout
**What happened.** A file fact came from a shared local checkout weeks behind the remote.
**Rule.** Fetch, then read facts from the remote branch. Never pull or reset a checkout other sessions share.
**Check.** Prompt rule.

### The launch prompt was swallowed
**What happened.** A thread started with its prompt after a directory flag read the prompt as a second directory and sat idle.
**Rule.** Put the prompt before such flags or after `--`, and look at the pane right after launch.
**Check.** `factory threads start` passes the prompt from a file in a fixed position.

### Cron has a short PATH
**What happened.** The watcher ran from cron and could not find tmux, which lived in a package manager's folder. Nudges failed for several minutes until someone noticed.
**Rule.** Scripts run from cron must find their tools without the login PATH.
**Check.** `factory pane-send` also looks in the usual install folders for tmux.

### A color code read as dim text
**What happened.** The pane reader drops dim text, because an empty input box shows a dim hint. A full-color code (`38;2;r;g;b`) contains a "2", which was read as "dim", so every prompt line with that color vanished and busy panes read as having no prompt.
**Rule.** Parse terminal codes by parameter; a 2 inside a color code is not dim.
**Check.** `panes.strip_dim` and its tests.

### An agent's reply read as a menu
**What happened.** A thread's reply quoted the words "Enter to confirm" and "Esc to cancel". The stuck-prompt alert and the send check both took the pane for a permission menu. In a narrow pane the real menu wraps, so loose patterns were tempting.
**Rule.** A menu phrase counts only where a menu draws it: at the start of a line, after box marks or an option number, or behind other footer hints. Test real menus at narrow and wide widths, and prose that quotes them.
**Check.** `panes.DIALOG_RE`, with tests for a 40-column menu, a cursor on the last option, a picker footer, and a quoting reply.

### A limit match that was not a limit
**What happened.** The watcher held a pane as "at its usage limit" and stopped nudging it, because the thread's own reply quoted the words "You've hit your weekly limit".
**Rule.** A pane state comes from the dialog's own line, not from words anywhere on screen. The limit dialog starts its line and says when the limit resets.
**Check.** `panes.LIMIT_RE` is anchored to the start of a line and needs "resets"; a test feeds it a quoted reply.

### Retiring a thread
**What happened.** Three threads finished their work. Mail to their names would have gone unread, and their windows stayed open.
**Rule.** To retire a thread: write a hand-off file, move its threads.tsv line to a retired list with the date and its resume command, point its bus name at the Router, and end its session from an idle pane. Never kill a pane that is working.
**Check.** Prompt rule.

### A tool server stayed failed inside a long session
**What happened.** Several threads reported that a tool server's tools would not load. Most of the notices came within minutes of a compaction: the session re-announces a server whose tool list failed once, and a session that runs for weeks keeps that failure. Several servers, ours and others', failed together in one session, so no single server was at fault.
**Rule.** A thread that needs a failed tool server says so, and the Router restarts the thread by resuming its session, which connects every server afresh. Changing the servers' settings stays the owner's.
**Check.** Prompt rule.

### A month-old restart brief sent after a reboot
**What happened.** After a reboot every resumed thread got the restart brief, which was written for an earlier restart and still named a model the owner had since dropped. Threads followed it.
**Rule.** A restart brief is written for the restart at hand. One older than a week is not sent; resumed threads read their rows instead, and the start log says to rewrite it.
**Check.** `threads start` compares the brief's age with `threads.restart_brief_max_days`; a test sends a 30-day-old brief.

### A restart opened a second process on a live session
**What happened.** One thread had been reopened by hand outside tmux before the restart script ran. The script started a second process on the same session, and the two wrote over each other. A stale session file from before the reboot, whose process number now belonged to another program, looked live too.
**Rule.** Before resuming a session, ask the agent which sessions running processes hold, and skip those. A session file written before the last boot is stale whatever its process number.
**Check.** `threads start` runs `[agents.<agent>].live_cmd`; `factory threads live-claude` drops dead and pre-boot files. Tests cover both.

### A thread's mandate faded after compactions
**What happened.** Lanes with standing duties (the Router's, the release lane's) drifted from them after a few compactions, because the duties lived only in their first brief.
**Rule.** A standing mandate goes in a charter in the system prompt, which compaction never summarizes. The brief carries only the task at hand.
**Check.** `threads start` adds the charter flag when `charters/<name>.md` exists; a test checks it.

### A lane moved to another agent by editing the routing
**What happened.** A design lane moved from one model family to another. The routing file was edited and the incoming thread was told to read a hand-off note, while the outgoing thread had already stood down. Nothing was lost that time, but nothing could have caught a loss: the new thread had nobody to ask.
**Rule.** Hand a thread over warm. Both threads run at once with their own bus names, the outgoing one hands over and answers questions, and the routing changes only after both send "HANDOVER COMPLETE".
**Check.** Prompt rule, in [factory-threads](../../skills/factory-threads/SKILL.md), under *Handing a thread to another agent*.

### A restart locked the signing agent and a gate failed on every pull request
**What happened.** After the machine restarted, the commit-signing agent stayed locked. One pre-ready gate's self-test makes a commit in a throwaway repository, and with signing on for every commit it failed the same way for every pull request, though nothing in them was wrong. The same restart also wiped a helper script one thread kept in its temp folder.
**Rule.** When `factory pre-ready` runs a gate on your machine, it turns commit and tag signing off for that run only, through git's environment settings (never a config file), so the throwaway commits and tags a self-test makes do not need the signing agent. Keep helper scripts somewhere that survives a restart.
**Check.** `factory pre-ready` (preready.ci_env); the restart brief template.

### A relayed yes restarted other threads
**What happened.** One thread restarted twenty-two others to load a new setting, on the Router's word that it was approved. The machine's rules let an agent stop only what it started, unless the owner says so. All of them came back, but one lost two background waits. One thread refused to restart another on the same relayed word, and it was right.
**Rule.** Stopping or restarting something another thread runs needs the owner's own words to the thread that does it. A relayed approval is not enough, and neither is asking a second thread to do it for you.
**Check.** Prompt rule. The bus prints "agent text, not the owner's words" on every message.

### Resumed threads set their timers twice
**What happened.** The restart brief said a restart wipes every timer, so resumed threads set theirs again. The agent program had already brought the old ones back, and two threads ran each scheduled job twice. Background shells and waits had not come back.
**Rule.** After a resume, list the timers first and set only the missing ones. Start background waits again.
**Check.** Prompt rule in the [restart brief](../../skills/factory-threads/templates/restart-brief.md).

### An update deleted files that git had stopped tracking
**What happened.** A shared checkout is brought up to date every hour by a script. One change took ten generated files out of git and left each checkout to build them. The next update deleted them, and every script that imported them failed, production reads among them.
**Rule.** A script that updates a shared checkout also runs the repo's own generate step when a generated file is missing or its source changed, and says so in its log when that step fails.
**Check.** Prompt rule.

### A screen that took letters as commands
**What happened.** An agent had its list of conversations open beside the chat. The input box looked empty, so a nudge was typed. The list read the letters as commands, opened a new conversation, and the rest of the nudge became its first message.
**Rule.** Before typing into a pane, ask whether the screen takes text. A screen that takes letters as commands is a dialog.
**Check.** `factory/panes.py` reads the list's footer as a dialog, so nothing is typed; a test covers it.
