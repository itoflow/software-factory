# Lessons: briefs and specs

### Briefs built from digests sent agents after the wrong thing
**What happened.** Briefs written from a summary of a summary pointed runs at the wrong problem.
**Rule.** Before a long run, answer four questions in the brief: what would a top practitioner do, what is the rawest material, which methods, what outside check.
**Check.** The [brief template](../../skills/factory-briefs/templates/thread-brief.md) has a Method section with those four lines.

### A long prompt lost to a short tool message
**What happened.** A long standing prompt was ignored at the moment its rule applied, while a short line in a tool's output changed the next step.
**Rule.** Keep briefs short. Put guidance where it applies: in a tool's output, a hook, a refusal.
**Check.** Prompt rule; the factory's commands print their next step (for example, the watcher's row text says what to do).

### Appended rules fought each other
**What happened.** A prompt grew one clause per symptom until the clauses contradicted.
**Rule.** Edit the rule; don't append. A smaller, edited set did better.
**Check.** Prompt rule.

### Warnings primed the behaviour they named
**What happened.** Prompts full of "don't do X" made agents do X more.
**Rule.** Show the good pattern instead of naming the bad one.
**Check.** Prompt rule.

### A fix for a case that can't happen
**What happened.** A fix for an edge case went through several review rounds, though the case couldn't occur with correct upstream data.
**Rule.** Ask why the state exists before fixing it. Count how often it was seen.
**Check.** Prompt rule.

### A spec measured nothing
**What happened.** A spec planned a stored copy with its size "not measured". A live count reversed the recommendation.
**Rule.** Measure the real data before writing the spec.
**Check.** Prompt rule.

### A change reached more callers than expected
**What happened.** A change described as touching one path was read by many files.
**Rule.** Count every reader and starter of what a spec changes before scoping it.
**Check.** Prompt rule.

### The plan was approved before any code ran
**What happened.** Prose-first specs went through many review rounds; a spec backed by a small working build settled its questions up front.
**Rule.** For work whose approach is unknown, build a slice first, then write the spec for the winner.
**Check.** Prompt rule.

### Specs hid the choices
**What happened.** A spec gave up correctness for speed without saying so, so the owner couldn't choose.
**Rule.** Specs list each case, what is exact and what is approximate, and every case where output goes away.
**Check.** Prompt rule.

### Thin specs left decisions for the build
**What happened.** Builders stopped mid-build to ask design questions the spec should have settled.
**Rule.** Before a spec goes to the owner, a model from another vendor attacks it and lists every choice a builder would have to ask about.
**Check.** Prompt rule; see [third-party skills](../explanation/third-party-skills.md) (interrogate).

### A reminder restarted the plan
**What happened.** A reminder of a standing goal led an agent to re-plan and open new work, throwing away progress.
**Rule.** A reminder is a nudge to continue, not a new plan.
**Check.** Prompt rule.

### A routing brief picked the design
**What happened.** The Router's brief to a design thread listed three layouts, and the thread treated them as the only options. The owner wanted the thread that was researching the topic to own the design.
**Rule.** While a design is open, a brief from the Router carries the problem, the owner's words, principles, hard limits and settled decisions, and the owning thread resolves the open choices (in its spec, when the work needs one). Settled decisions stay settled. Any sketch in a brief is labelled "example, not a requirement".
**Check.** Prompt rule in the briefs skill.
