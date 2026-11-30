# Lessons: memory

### A caution became a rule
**What happened.** A session summary hardened an early caution into a ban that later blocked a check the owner needed.
**Rule.** A rule needs a source: the owner's words with a date, a repo rule, or an approved plan. Label your own cautions as yours.
**Check.** Prompt rule in [factory-memory](../../skills/factory-memory/SKILL.md).

### A one-time pause became policy
**What happened.** A one-time request to pause work was saved as a standing rule, held back real work, and put false questions to the owner.
**Rule.** Record whether an instruction is standing or one-off.
**Check.** Prompt rule.

### Many writers, three copies
**What happened.** A rule broadcast to every thread was saved by many threads at once, leaving several copies.
**Rule.** One writer for shared rules.
**Check.** Prompt rule.

### The same correction, again and again
**What happened.** One rule was corrected several times across notes before anyone merged them.
**Rule.** Update or merge before you add. Keep each original quote and date when merging.
**Check.** Prompt rule.

### The index outgrew its read
**What happened.** The memory index grew past what loads in one read, and later lines were never seen.
**Rule.** One line per note in the index; move older pointers into topic hubs.
**Check.** Prompt rule; the index loads at the start of each session, so its length is visible.

### A reboot wiped the scratch folder
**What happened.** Briefs, logs and runbooks kept in a temp folder were gone after a reboot.
**Rule.** Keep anything a later session needs in a durable place.
**Check.** The factory home (`~/.factory`) holds briefs, prompts and runs.

### Decisions held only in chat were lost
**What happened.** Long sessions were compacted, and decisions that lived only in chat had to be asked again.
**Rule.** Write a decision where it lasts the turn it is made: the tracker row, a memory note, the spec.
**Check.** `factory track answer` and `factory decided`.

### Notes that should have been checks
**What happened.** Rules kept as comments or notes kept lapsing; rules with a check held.
**Rule.** Before adding a note, ask whether a script, hook or CI rule could enforce it.
**Check.** Prompt rule; this lessons folder lists which rules have a check.
