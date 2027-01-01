# Lessons: tracker, asks and the Router

### An ask in chat is an ask lost
**What happened.** A question for the owner went out in chat, scrolled away, and
nobody raised it again. A context reset dropped another one.
**Rule.** Every question for the owner is a tracker row until they answer it. It
survives resets, and it comes back in the next update, marked "asked again",
until a recorded answer clears it.
**Check.** Asks are rows with a tier; `factory sweep` lists open asks every scan;
only `factory track answer` takes one off the view.

### The owner's list must be generated, not kept by hand
**What happened.** A hand-kept list of what waited on the owner went stale within
days and showed answered and dropped items as open.
**Rule.** The owner's view is rebuilt from the tracker. A new ask enters it the
turn it is sent; an answer closes it the same turn.
**Check.** `factory attention --watch` redraws from the database every 30 seconds.

### A skipped scan looked like a quiet day
**What happened.** The Router's hourly scan lapsed, and the owner's view kept
showing old state as if it were current.
**Rule.** The scan's mechanical half is one command, and it records when it last
finished.
**Check.** `factory sweep` stamps `.last_full_scan` only when every step ran; the
attention view turns yellow and says STALE after two hours.

### Rows owned by closed sessions sat for days
**What happened.** A builder thread closed; its rows kept its name as owner, and
the rows sat until the owner noticed.
**Rule.** Every open row's owner is a live thread or a named person. A row owned
by a closed thread gets a new owner in the scan that finds it.
**Check.** `factory track doctor` lists owners that are not in threads.tsv, and rows
that have not moved in 48 hours.

### "Waiting on X" with no time
**What happened.** Many open rows were past their own next-check time, and many
waits named a condition but no time.
**Rule.** Every wait has a time limit and something that alerts when it runs out.
**Check.** Every row has a required `next_check_utc`; `factory track due` lists rows
past it, and the sweep prints them each hour.

### Slow goals dropped out of sight
**What happened.** Long-term objectives disappeared from the owner's view because
only day-to-day asks were refreshed.
**Rule.** Objectives are their own rows, always shown, with the date each last
moved. Log `heard` only when one really moved, so the age is true.
**Check.** Rows of kind `objective` print on every attention view, yellow after 48 hours unmoved.

### A settled question came back as new
**What happened.** The Router raised an option the owner had rejected days before,
because the old row was never closed.
**Rule.** Before any item goes to the owner, look for an earlier ruling.
**Check.** `factory decided <words>` searches recorded answers, memory and standing
approvals; the Router's scan runs it before each ask.

### Approved work with no builder
**What happened.** Approved plans sat for days with no row, no builder and no
named blocker. When a blocker cleared, nothing picked the work up.
**Rule.** Every approved item gets a row naming a builder or a blocker. A cleared
blocker gets a builder in the same scan.
**Check.** Prompt rule in the Router's scan.

### A gate that can't fire
**What happened.** A wait depended on a signal that nothing would ever deliver,
so it would have sat with nobody owning the gap.
**Rule.** For each waiting row, name who delivers the gate, by when, and how
they'll see it. A gate that can't fire goes back to the Router.
**Check.** Prompt rule.

### Too many "answer now" items
**What happened.** The owner was handed long lists mixing small yeses with big
decisions, and said the small ones were noise.
**Rule.** Tier 1 holds at most three items, each a direction, scope, money or
release call. Small yeses go in one batched line with a default, or the Router
decides them.
**Check.** `factory sweep` warns when more than three rows sit at tier 1.

### One issue per problem
**What happened.** Follow-ups were filed as new issues, and some duplicated
older ones.
**Rule.** A follow-up is a comment on the existing issue. File a new one only
after searching every tracker with two or three wordings, and say what you
searched.
**Check.** A pre-tool hook can refuse an issue-create call whose body has no
"Searched:" line. Not part of this repo.

### A promise with no date
**What happened.** A result promised to the owner had no due time. It slipped for days and only came up when the owner asked.
**Rule.** A row whose result goes to the owner or outside is a promise: it has a due time and an owner. Deliver it on time, or re-date it with a reason.
**Check.** `factory promise`: a row past due tells its owner once a day, rows a day late show in the Router's scan, and a `promise` row with no due time is listed.

### A pause outlived its reason
**What happened.** A decision lifted a pause, and nobody recorded that. The work
stayed stopped for a day, until the person who had paused it noticed.
**Rule.** Write down the end of a pause when it starts: what ends it, and when to
look again.
**Check.** With `pauses.enforce` on, the tracker refuses a parked row without a
reason and a date. `factory pauses end` opens the rows that waited, and the sweep
says when a date has passed.

### The Router blocked on worker chores and hidden subagents
**What happened.** The Router ran multi-step sweeps, polled run panes, and launched opaque subagents in its own session, leaving the owner waiting when they typed into the Router's pane and hiding worker output from view.
**Rule.** The Router stays lean and non-blocking: route real work to standing tmux threads on the bus or to visible `factory run` windows and yield. Never poll run panes — rely on the watcher's push `RUN-DONE` bus wake.
**Check.** `factory watch` pushes `RUN-DONE` bus notices when `last.md` lands; prompt rule in [factory-router](../../skills/factory-router/SKILL.md).

### Owner lessons stayed in one chat
**What happened.** Engineering and process lessons the owner gave in chat (such as property-based testing or clean deletions) helped that turn, then vanished after compaction or on other threads.
**Rule.** When the owner shares an engineering or process lesson, dispatch an update to the owning skill, entry file, or automated check so the factory keeps it permanently.
**Check.** Prompt rule in [factory-router](../../skills/factory-router/SKILL.md); see [keeping current](../keeping-current.md).

### The design lane got routine lookups
**What happened.** The Router sent the design lane a quick operational check. The owner pointed out that the design lane is for critical architectural planning, and that the Router had lost track of which lane does what.
**Rule.** The design lane gets design rulings, cross-system invariants and cross-family spec reviews only. Routine lookups, grant checks and operational triage go to the owning lane or a read-only run.
**Check.** Prompt rule in [factory-router](../../skills/factory-router/SKILL.md), under *Who gets what*.

### A sweep held the write lock across its network calls
**What happened.** The ship sweep updated a row, then went on to ask the code host about the next ship while its write transaction was still open. Other programs that wrote to the tracker in that window waited, gave up with "database is locked", and two rows they were writing were lost until a later sweep made them again.
**Rule.** Commit before any network call or child process. A database write is short and ends before the program waits on anything outside it.
**Check.** `factory ship check` commits after each ship; a test writes from a second connection while the sweep is asking the code host.

### One owner for each question
**What happened.** The Router sent the same question to three leads at once. The owner called it waste.
**Rule.** Send each question to one owning lead (or one read-only run when no lane owns it). That owner reads what it needs and answers; independent review follows when the work calls for it.
**Check.** Prompt rule in [factory-router](../../skills/factory-router/SKILL.md).
