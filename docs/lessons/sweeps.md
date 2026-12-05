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

### A cap that never fired
**What happened.** The disk kept filling on busy build nights. The clean-up job capped the build cache, but the cache refilled between runs to just under the cap and never reached it. Unused container volumes, which the job never touched, held five times more.
**Rule.** Before tuning a limit, measure what fills the disk, by kind. Remove a new kind of data only with the owner's word, with a dry run first.
**Check.** Prompt rule.

### A guess read as a fact
**What happened.** A scan named the run behind a leaked resource by matching times. The run had made nothing; a database had started and stopped cleanly in the same minutes.
**Rule.** Say how a sweep knows what it reports. When it matches by time, the line says it is a guess, and a resource whose owner still runs is in use, not leaked.
**Check.** Prompt rule.
