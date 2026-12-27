# Lessons: sweeps and watchers

### A reminder repeated, a lapse repeated
**What happened.** A recurring update from one thread to another kept getting missed, however often the sender was reminded.
**Rule.** When a reminder repeats, write a check.
**Check.** `factory sweep` warns when the Router has sent a thread listed in `router.keep_informed` nothing for too long.

### Unread mail sat for hours
**What happened.** Threads with mail were busy or behind a banner, and nobody noticed for hours.
**Rule.** Deliver mail with a nudge when the pane is idle; alert the Router when it sits.
**Check.** `factory watch`: nudge after 2 minutes, alert after an hour.

### Scheduled scans died with their session
**What happened.** The Router's hourly scan lived inside its session. A resume created a second copy; a restart lost it.
**Rule.** Checks that need no model run from cron. After a resume, list scheduled jobs and delete duplicates.
**Check.** The cron lines in [factory-sweeps](../../skills/factory-sweeps/SKILL.md); the sweep's stamp shows a missed scan.

### A cron line that never ran looks like a quiet day
**What happened.** A recurring check was added but its first run never happened, and nobody could tell.
**Rule.** Read the log after the first run. Every cron job writes a heartbeat.
**Check.** `watch.heartbeat`; the sweep and attention view show when the last pass ran.

### Alerts about internals nobody could act on
**What happened.** An alert was proposed for an internal lock that on-call staff couldn't act on.
**Rule.** An alert names what users see, a threshold, and where to look. Internals become metrics and logs.
**Check.** Prompt rule.

### Heavy watchers
**What happened.** A scheduled check did more work than its job needed, and kept going after its caller gave up.
**Rule.** Watchers stay light: bound the work where it runs, prefer logs to queries, and check that a cancelled job really stopped.
**Check.** Prompt rule.

### Counting only successes
**What happened.** A per-release read counted only successful runs, so refused runs looked like no runs and the wrong cause was named.
**Rule.** Count failures with their error text next to successes, and dedupe retried rows.
**Check.** Prompt rule.

### One line per lane
**What happened.** The owner saw only asks and blocks, and couldn't tell which lanes were moving.
**Rule.** Each update gives one line per active lane before the asks, built from rows, not by waking threads.
**Check.** `factory track list` and the sweep output; prompt rule for the update.

### Findings that never reached the other threads
**What happened.** Threads found things other threads needed: a fault class, a changed default. Each told the Router, and the Router, busy routing, did not cross-link them.
**Rule.** Hand cross-linking to a Planner thread, on a timer, with the raw traffic.
**Check.** `factory digest` from cron writes new bus traffic (and new pull requests) to a file and sends the Planner one fixed line.

### A patch shipped while its replacement was ready
**What happened.** One lane released a tactical patch for a fault while another lane had a structural fix for the same fault built and in review. The patch would be rewritten days later: two reviews, two releases and two rounds of testing for one change. Each lane saw only its own work.
**Rule.** The Planner owns the view across lanes. When a fix that replaces the patch is an open pull request with an expected ship date its owner has confirmed, the Planner links the two and tells the patch's owner and Release. The patch folds into the replacing pull request and closes. Release may let it ship alone only when the request shows harm users suffer each day, states what waiting until the confirmed date costs, and explains why that exceeds a second review, release and test round.
**Check.** Prompt rule in the Planner's charter.

### Trace readers were told what to find
**What happened.** We designed a search of agents' reasoning traces around six fixed fault categories, and the script that checked each quote also refused any finding outside those six. A real, quoted finding of a new kind would have been thrown away as invalid. The owner caught the narrow mandate; no check did. In the first open pass, 197 of 262 kept findings fitted none of the six. The quote check still refused 55, 42 of them only because the reader had named the wrong tool beside a correct quote. A checked quote did not make its label right either: one label was wrong in all five cases someone read.
**Rule.** The first pass is open. A finding stands on its evidence, not on its label. Steps: "Reading traces for what you did not expect" in [factory-sweeps](../../skills/factory-sweeps/SKILL.md).
**Check.** Prompt rule.

### A cap that never fired
**What happened.** The disk kept filling on busy build nights. The clean-up job capped the build cache, but the cache refilled between runs to just under the cap and never reached it. Unused container volumes, which the job never touched, held five times more.
**Rule.** Before tuning a limit, measure what fills the disk, by kind. Remove a new kind of data only with the owner's word, with a dry run first.
**Check.** Prompt rule.

### A guess read as a fact
**What happened.** A scan named the run behind a leaked resource by matching times. The run had made nothing; a database had started and stopped cleanly in the same minutes.
**Rule.** Say how a sweep knows what it reports. When it matches by time, the line says it is a guess, and a resource whose owner still runs is in use, not leaked.
**Check.** Prompt rule.

### An objective that sat still
**What happened.** A thread that owned a long-term objective took on a second job. The objective went a day without moving, and every check stayed green: the thread was busy, its rows had owners, nothing was past due.
**Rule.** The owner of an objective reports progress on that objective at least once a working day. Work on something else does not count, and neither does someone else editing the row.
**Check.** `factory lanes` in the sweep: an owner silent past the limit (24 h, 48 h at the weekend) gets one bus line a day. An objective in state `waiting` on an outside blocker is listed but not nudged.

### A watch that died at night
**What happened.** Threads left scripts watching things overnight: a limit check, a scheduled read. A reboot would have stopped both in silence, and nobody would have known until morning.
**Rule.** Every overnight watch is listed with its log and its command line, so the sweep can see when it stops.
**Check.** `factory liveness` in the sweep: a log quiet past its limit, or a process that is gone, gets one bus line a day to the owner. A watch that writes on a schedule is judged by its process only, and a "done" line in its log means it finished on purpose.

### A keep list that went stale
**What happened.** A clean-up job removed a container image that a paused local stack still needed. The image was not in use by any container at that moment, and it was missing from a hand-kept list of images to keep.
**Rule.** Work out what to keep from live state: anything a container uses, anything built after a still-running stack started, anything a shared booking file names. A hand list is a backstop, not the rule. If the job cannot read live state, it removes nothing.
**Check.** Prompt rule. Our clean-up job does this, with a test that replays the removal.

### A clean-up step that held its lock for an hour
**What happened.** A clean-up job searched whole folder trees for old log files and once took fifty minutes, holding the lock that every later run waited on. Another thread had to free disk by hand.
**Rule.** Bound every step with a timeout. List the exact paths a tool writes to instead of walking trees. Release the main lock before a slow optional step.
**Check.** Prompt rule.

### A crontab rewrite that read a failure as "missing"
**What happened.** A script checked whether a cron line was present with `crontab -l | grep -q` under `pipefail`. `grep -q` exits at its first match, `crontab` got SIGPIPE, the pipe failed, and the script added the line again. Duplicates piled up.
**Rule.** Read the crontab once into a variable and check its exit code. An empty or failed read writes nothing. Append a missing line; never rewrite the whole table from a guess.
**Check.** Prompt rule, with a test in our private copy.

### A test that passed only on the day it was written
**What happened.** A once-a-day check was tested with a simulated "now". The message bus stamps real time, so the test passed on the day it was written and failed the next day.
**Rule.** When a check compares a simulated time with real timestamps, count a stamp later than the simulated time as "already sent".
**Check.** `factory promise`, `lanes` and `liveness` count any message stamped on or after the start of the simulated day.

### Stopped and dead processes counted as running
**What happened.** Watchers asked whether a process was alive with `kill -0` or `pgrep`. A stopped process (state T) and one that had exited but was not yet reaped (a zombie, state Z) passed both, so a watch that had stopped working counted as running and nothing alerted. A wait for a process to exit had the mirror fault.
**Rule.** Ask for the process state, not for its existence. Running means present and neither stopped nor a zombie. "Has it exited" means missing or a zombie; a stopped process is not gone, because it still holds its files.
**Check.** `factory/procstate.py` has `running(pid)` and `gone(pid)`; `factory liveness` counts only running processes. Tests start a live, a stopped and an unreaped zombie process.

### One alert hid the next, different problem — and parked limits spammed on cooldown
**What happened.** Two alerts were keyed too coarsely, while a third repeated too often. A blocked-pane alert was kept per window, and its key outlived a window that closed; a liveness line was sent once per watch per day; and a usage-limit alert re-fired every two hours while the same parked pane stayed at its limit.
**Rule.** Key an alert by what it is about and by its kind. Alert once per episode, and end the episode only when its cause clears or the window closes, so a parked limit stays quiet and a new occurrence alerts anew.
**Check.** `factory watch` raises one row and one bus alert per dialog/limit episode, forgets the episode when the pane clears or closes, never re-alerts a parked limit, and re-alerts a dialog still open after each gap in `watch.dialog_realert_s` (an alert names the pane and the kind of dialog, never text from the request). `factory liveness` keys its daily line by watch and reason (quiet, gone, missing). Tests cover a second dialog, a parked-then-recovered limit, and a new kind of watch problem.

### A product-analytics count was wrong in both directions
**What happened.** A weekly usage count came from a product-analytics tool. A cross-check against the server's own request log disagreed: the analytics project also took events from a test site, and it missed users whose browsers send no analytics.
**Rule.** A number the owner steers by comes from the system of record, with the team's own accounts left out. Analytics serves for paths and behaviour, filtered to the live site.
**Check.** Prompt rule in the measuring lane's brief; the scoreboard line names its source.

### The care sweep called a day quiet after an email went out
**What happened.** The product sent a priority client an email whose headline gave a share of capital and a share of risk. The lane that sweeps client care reported the day as quiet: it read errors, escalations and broken runs, not what was sent. The owner saw the email first and expected the lane to have checked its numbers.
**Rule.** A care sweep reads what was delivered to priority users (emails, notifications, reports) since the last sweep. It re-computes each headline number from the source data and says verified, wrong (with the right number) or could not check (why). A wrong number already sent goes to the Router at once. Without this, the sweep is not quiet.
**Check.** Prompt rule in the care lane's charter.

### A waiting thread was told the pull request was its own
**What happened.** The sweep that finds stalled pull requests named as owner whichever thread had mentioned the number last. A thread that wrote "mine follows after that one lands" got told to fix it, and the real owner heard nothing. On 73 open pull requests, five had the wrong owner.
**Rule.** The owner is the thread that asks for the merge. A thread that only mentions the number counts when nobody has asked.
**Check.** `factory ship stalled` (`ships.pr_owners`), with a test.

### A platform fault would have counted as the agent's mistake
**What happened.** We planned a random draw of agent runs to read for faults. Before the draw, two agents turned out to have run without their instructions, because of a fault in our own storage. Dropping those runs would have bent the draw; reading them as they stood would have blamed the agent.
**Rule.** Leave the draw as it is. Keep a list of known platform faults with their start and end, and mark each drawn run that falls inside one. Save the list when the fault is found: once it is fixed, the query that found it returns nothing.
**Check.** Prompt rule.

### Five waiting panes, 110 copies of one line
**What happened.** A dialog still open was repeated to the Router every 15 minutes. Five waiting panes cost it 110 messages, the same line for 14 hours.
**Rule.** A pane left waiting is repeated ever less often. Its row stays on the owner's list the whole time.
**Check.** `watch.dialog_realert_s` is a list of gaps, the last one repeating, with a test.

### Standing work stopped and the owner found out first
**What happened.** Work with no end date, such as a regular post and a test meant to run every day, stopped without anyone deciding so. No row fell due, and reports still named it as going on. In four days the owner had to bring it up five times.
**Rule.** Read the day of the last real result from where the result is kept: the published post, the finished run, the merged change. Never from what someone wrote about it. Past its limit the owner of the work hears every day, and only a new result ends that.
**Check.** `factory standing` in the sweep, with tests. A date that cannot be read is told the same way.
