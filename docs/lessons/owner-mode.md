# Lessons: the owner

### The owner was asked what they had already answered
**What happened.** Agents guessed the owner's answers or asked again, relying on the owner's memory.
**Rule.** Before any ask, check whether it was already answered.
**Check.** `factory decided <words>`; the owner-mode skill is read before any ask.

### The decision was in no note
**What happened.** The owner had decided something, in their own chat messages only. No note held it, so agents asked again and the answer was found only by reading transcripts by hand.
**Rule.** Search the owner's own typed words before you ask: they are the raw record, and notes written at the time leave things out.
**Check.** `factory said PHRASE` searches an index of the owner's typed turns across Claude Code and Codex transcripts; `factory decided` prints the hits as "Owner said before". Text other agents typed into the owner's pane, bus nudges and runs the factory started are left out.

### A personal rule went into the repo's docs
**What happened.** A rule the owner holds for how their own agents work went into a pull request against a repo's shared docs, where it bound every contributor.
**Rule.** Before opening a pull request that writes a rule into repo docs, ask whether it is the owner's rule or the repo's. The owner's goes in their owner-mode skill and in thread briefs.
**Check.** Prompt rule in [factory-owner-mode](../../skills/factory-owner-mode/SKILL.md).

### Operational calls waited on the owner
**What happened.** Branch targets, reruns and sequencing waited hours for the owner across time zones.
**Rule.** Decide operational calls, log them, and report. Ask only what can't be undone or is the owner's by rule.
**Check.** The owner-mode skill lists what is theirs.

### An overloaded decision briefing
**What happened.** The owner got a long list of dense items mixing today's merges with old questions.
**Rule.** One decision at a time, most urgent first, in plain words, each with a pick.
**Check.** `factory sweep` warns when more than three rows sit at tier 1.

### A blocker held for the end-of-day summary
**What happened.** A quick step only the owner could do was held for the end-of-day summary.
**Rule.** Blockers only the owner can clear go to them at once.
**Check.** Prompt rule; tier 1 exists for this.

### Standing yeses asked again
**What happened.** The owner gave standing approvals for recurring steps, but threads kept asking per case, or read them wider than given.
**Rule.** Write each standing approval with its exact scope, date and words.
**Check.** `standing-approvals.md` in the owner-mode skill; `factory decided` searches it.

### An agent's rule presented as the owner's
**What happened.** A ban an agent invented was presented as the owner's rule.
**Rule.** Quote the owner before calling a rule theirs.
**Check.** Prompt rule.

### A teammate's work raised to the owner
**What happened.** Decisions inside a teammate's work were relayed to the owner, and holds were proposed on a teammate's changes.
**Rule.** A teammate's work is the teammate's to decide.
**Check.** Prompt rule.

### A loss offered before the cause was known
**What happened.** The owner was asked to accept lost output, or pause failing work, before anyone looked for the cause.
**Rule.** Find the cause before offering a loss or a pause.
**Check.** Prompt rule.

### Questions about one item
**What happened.** The owner was asked whether to pause one run that kept failing.
**Rule.** Turn a question about one item into a general fix; don't ask the owner to rule on single items.
**Check.** Prompt rule.

### Objection read as "drop it"
**What happened.** The owner objected to the shape of one fix; the agent reverted the work and churned.
**Rule.** Ask what is objected to before reversing work.
**Check.** Prompt rule.

### Manual approval for every step
**What happened.** A multi-day job needed a human yes for each step, and agents proposed grinding through it.
**Rule.** A job that needs a yes per step is a design problem. Flag it; don't polish the workaround.
**Check.** Prompt rule.

### An ask that recorded facts already answered
**What happened.** A thread said two environments shared one key and asked the owner to rule on the risk. The notes already recorded the opposite, and the Router passed the ask on without checking.
**Rule.** Before raising an ask, check the thread's claim against recorded facts: memory, earlier answers, the config. An ask built on a wrong claim costs the owner a reply and their trust.
**Check.** `factory decided WORDS` searches recorded answers and memory; the Router runs it before any ask goes on the owner's view.

### What a thread does while the owner is away
**What happened.** Threads parked choices they could have settled and kept busy with filler while waiting on things only the owner could do.
**Rule.** A choice between options is settled by testing the options locally and recording the evidence; it is not parked. A step only the owner can take is written on the row with the thread's pick, and the thread stops: no filler work. Otherwise the next piece comes from the thread's own objective.
**Check.** Prompt rule.

### Finished pull requests held for a spec approval
**What happened.** Pull requests that were built, proven and reviewed sat in draft or off the owner's list because their spec had not been marked approved. The owner had to ask for them.
**Rule.** For a pull request that needs a spec, send the merge ask as soon as the ready checks pass, with the spec link and its state beside it. The owner approves the spec and merges together; merges stay the owner's. An owner who wants approval first sets `ships.ask_waits_for_spec`, and threads then wait for it on such pull requests. A local-only pull request needs no spec and is asked for as soon as it is ready.
**Check.** `factory ship unasked --notify` (see [the CLI reference](../reference/cli.md) for which pull requests it covers) tells the Router about a ready pull request that has no ask, with the instruction that matches the setting.

### Asking twice to drop work the owner already doubted
**What happened.** The owner questioned whether two agent-made draft pull requests were needed. Review then reached the same view, and the Router came back to ask whether to close them. The owner had to say no a second time.
**Rule.** When the owner opposed an agent-made draft and review agrees, close it and report it in one line. Keep the ask for pull requests a person wrote, ones already approved, and ones where review disagrees with the owner.
**Check.** Prompt rule in the Router skill.

### An idea became work before anyone argued against it
**What happened.** The owner dropped ideas in chat. One was a standing goal within a minute. Others were written up and handed back for the owner to choose.
**Rule.** An idea gets a page with the case for it and the case against it, written under two different names and weighed against the product and the plans in place. Then the Router decides (drop, later, test or do), acts, and tells the owner what and why. What only the owner may decide stays with the owner.
**Check.** With `ideas.enforce` on, `factory track` refuses a new `objective` row, or a row changed into one, until its [idea page](../../skills/factory-tracker/templates/idea.md) is filled and says test or do. It cannot check that the two names wrote the two cases. It is off by default.
