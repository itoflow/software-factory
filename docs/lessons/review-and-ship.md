# Lessons: review, CI and shipping

### Merged was reported as done
**What happened.** Merged changes sat for days with their last step (a flag, a job, a migration) not done, while they were reported as shipped.
**Rule.** A feature is shipped when users have it. Name the launch step before the merge.
**Check.** `factory ship add --after-release`; `factory ship check --rows` opens a Router row when a release needs its launch step.

### Skipped looked like passed
**What happened.** Some CI setups skip jobs on draft pull requests, so a change can look green when its main checks never ran.
**Rule.** Skipped is not passed. Say which jobs skipped and why.
**Check.** Prompt rule.

### Ready on unit tests alone
**What happened.** Fixes were called done on unit tests alone.
**Rule.** Prove it on the real path, on the current head, before asking to merge.
**Check.** Prompt rule.

### Patches for cases nobody had seen
**What happened.** Reviewers forced guards for unlikely inputs, adding branches for things that had never happened.
**Rule.** For each finding: has it been seen, can you reproduce it on the real path, and who does it reach? Fix those that pass with the simplest change; state the rest as limits on the pull request. Check the base branch first; many are already fixed.
**Check.** `factory run` adds the [review bar](../../skills/factory-runs/templates/review-bar.md) to every run named for a review; paste it into reviewer briefs you write by hand.

### Findings cut from scope
**What happened.** Findings from a failed check were cut from the change instead of fixed.
**Rule.** Fix what a review finds. Cut scope only when the finding is outside it.
**Check.** Prompt rule.

### The review loop never ended
**What happened.** A review loop ran for many rounds with no stop.
**Rule.** Cap review rounds; list the known limits and move on.
**Check.** Prompt rule.

### The same finding, reader by reader
**What happened.** Each review round fixed the same shared fact in one more place, and the rounds never converged.
**Rule.** Repeated findings mean a missing owner. Move the fact to one owner.
**Check.** Prompt rule.

### Behaviour changes merged like code
**What happened.** Changes to prompts and skills were queued like low-risk code, though they are hard to test locally.
**Rule.** Changes to agent behaviour are never merged without the owner.
**Check.** Prompt rule.

### A rule in a comment was broken again and again
**What happened.** A design rule kept in a comment kept breaking; a rule with a check held.
**Rule.** A rule ships with the check that keeps it.
**Check.** Prompt rule, and the reason this repo has a `leakcheck` in CI rather than a note.

### The Router merged on its own
**What happened.** The Router queued a merge before a required review had run.
**Rule.** The Router drives to merge-ready. The owner merges.
**Check.** Prompt rule; set repo permissions to match.

### One release, no owner
**What happened.** Releases were handed to feature threads, and nobody checked the whole production surface afterwards.
**Rule.** One thread owns releases and checks every changed surface on staging, then production.
**Check.** Prompt rule; see [roles](../explanation/roles.md).
