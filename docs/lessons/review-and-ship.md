# Lessons: review, CI and shipping

### Merged was reported as done
**What happened.** Merged changes sat for days with their last step (a flag, a job, a migration) not done, while they were reported as shipped.
**Rule.** A feature is shipped when users have it. Name the launch step before the merge.
**Check.** `factory ship add --after-release`; `factory ship check --rows` opens a Router row when a release needs its launch step.

### Skipped looked like passed
**What happened.** Some CI setups skip jobs on draft pull requests, so a change can look green when its main checks never ran.
**Rule.** Skipped is not passed. Say which jobs skipped and why.
**Check.** `ships.required_checks_ran`: `factory ship ready` blocks a required check that was skipped, cancelled or never started.

### Ready on unit tests alone
**What happened.** Fixes were called done on unit tests alone, or waived local runs because "the local setup lacks real data".
**Rule.** Prove it on the real path, on real data, on the current head, before asking to merge.
**Check.** `ships.real_run`: `factory ship ready` requires a `Real run:` line on every pull request that changes production code (outside `ships.local_paths`), refuses empty templates and self-exemptions, and shows the claim beside the title in `ship ready` and automatic merge asks. See [real-run.md](real-run.md).

### Patches for cases nobody had seen
**What happened.** Reviewers forced guards for unlikely inputs, adding branches for things that had never happened.
**Rule.** For each finding: has it been seen, can you reproduce it on the real path, and who does it reach? Fix those that pass with the simplest change; state the rest as limits on the pull request. Check the base branch first; many are already fixed.
**Check.** `factory run` adds the [review bar](../../skills/factory-runs/templates/review-bar.md) to every run named for a review; paste it into reviewer briefs you write by hand.

### Findings cut from scope
**What happened.** Findings from a failed check were cut from the change instead of fixed.
**Rule.** Fix what a review finds. Cut scope only when the finding is outside it.
**Check.** Prompt rule.

### The review loop never ended
**What happened.** A review loop ran for many rounds with no stop. In one week, one pull request had 19 review rounds and another had 13; builders coded each round's findings, nits included. A first fix capped the reviewer instead, scoping later rounds to earlier findings. That was the wrong lever: some late rounds had caught real bugs that shipped. In the same loops, one file was flagged in 10 or more rounds, which said more about its design than any single finding did.
**Rule.** Reviewers review in full every round. The builder decides what to act on: reproduce each finding on a real path, fix what reproduces, decline nits and unreachable cases as stated limits. When findings keep landing in the same place, diagnose the design there (an architectural or ownership smell, or a local fix, and why) before another patch.
**Check.** `factory run` refuses round 2 or later without the builder's triage, and round 3 or a repeated file without a smell diagnosis (`factory/review_rounds.py`); `factory review-rounds audit` lists untriaged rounds and repeated files.

### The same finding, reader by reader
**What happened.** Each review round fixed the same shared fact in one more place, and the rounds never converged.
**Rule.** Repeated findings mean a missing owner. Move the fact to one owner.
**Check.** Prompt rule.

### Prompt text fitted to the test
**What happened.** Agents that tuned a prompt until a test passed put hard-coded phrases in it: a quoted user request, a list of "if the user says" cases, the test's names and numbers. The text passed the test's prompts and failed on any other.
**Rule.** A pull request that adds text an agent reads says how it did on prompts the builder did not tune against, who wrote them, and who read the text. "None" needs a reader who did not build it.
**Check.** `factory ship ready` with `ships.agent_text_paths` prints the added lines, warns on lines that look fitted, and blocks without a `Held-out prompts:` line (and a `Held-out reader:` line when it says none).

### Gates that a draft skips failed after ready
**What happened.** A draft pull request skips some CI jobs, and some checks run only in the pre-push hook. Their failures arrived after the pull request was ready or pushed, and each cost another push. A hand-kept list of the gates went stale.
**Rule.** Before marking ready or pushing, run every gate the draft skips, with the list read from the repo's CI file and hook file, not from memory.
**Check.** `factory pre-ready` reads the CI job's steps and the pre-push hooks, adds `preready.extra`, and exits 1 on any FAIL or NOT RUN. It resolves its paths before it changes folder: a relative path once made it look in the wrong place.

### A checker waited on input and looked hung
**What happened.** A checker that read the pull request body from stdin sat waiting when run by hand, and looked hung.
**Rule.** A check gets its input from the tool it checks. It reads stdin only when told to, and never waits on a terminal.
**Check.** `factory ship ready` fetches the body from GitHub; `factory pre-ready` runs each gate with no stdin, so a gate that waits for input fails.

### Paged output split on its brackets
**What happened.** A check split GitHub's paged JSON with a regex on `][`, which also appears inside a diff, and cut a patch in half. A large pull request failed to parse.
**Rule.** Read paged JSON by decoding one array at a time, never by splitting text.
**Check.** `ships.paged_json` walks the pages with `json.JSONDecoder.raw_decode`; its test feeds a patch that holds `][`.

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

### Merge-ready with open review threads
**What happened.** A pull request was reported merge-ready while three review threads were still unresolved. The owner found them.
**Rule.** Before saying "merge-ready", run the check and paste its first line: not a draft, no unresolved threads, no failing or running checks, no conflicts.
**Check.** `factory ship ready N` exits 1 and names each blocker.

### Merged is not the end of the job
**What happened.** Features reached production and nobody ran the check that showed users had them, because the thread that built it thought the Router would.
**Rule.** Whoever builds a feature owns it through release, launch and the watch after.
**Check.** `factory ship add ... --owner NAME`; `ship check --rows` opens the owed row for that owner and sends them one line.

### A repo-wide failure you didn't cause
**What happened.** A security scan and a CI job failed on every branch for a reason no open change caused. A thread picked its own fix and added an exception to get its change through.
**Rule.** A repo-wide CI or security failure you didn't cause goes to its owner as a flag, with the evidence. Don't pick the fix and don't add an exception.
**Check.** Prompt rule.

### A merge queue can drop an entry
**What happened.** Several changes were queued to merge together. When others merged first, the queue quietly dropped one entry, and it sat unmerged while everyone thought it was done.
**Rule.** After each batch of merges, read the queue and check that every change you queued either merged or is still in it.
**Check.** Prompt rule; `factory ship check` shows a ship still "building" after its batch.

### Half a change during a move
**What happened.** While the product's agents moved from one runtime to another, changes kept landing on the old runtime alone, so the new one fell behind.
**Rule.** While a move runs, build for the new side first. A change to the old side alone isn't done: change the new side in the same pull request, or say in it why the new side needs nothing.
**Check.** `ships.pairs` in the config; `factory ship ready` blocks the pull request until one of the two is there.

### Pull requests that waited on the owner for routine steps
**What happened.** Threads left their pull requests as drafts, or stopped when a safety check refused a routine step such as marking a PR ready or re-running checks, and asked the owner to do it.
**Rule.** The thread that opens a pull request takes it to merge-ready itself: marks it ready, fixes CI and review feedback, runs the ready check and registers the ship. If its own safety check refuses a routine pipeline step, it sends the step to the Router, which runs it. Merges, production writes, releases, keys and spend stay the owner's.
**Check.** Prompt rule; `factory ship ready N` shows what is still open.

### A second copy of a shared rule
**What happened.** A change needed a rule another module already owned. It wrote its own copy, which handled one case differently. Looking only for a local helper missed sibling copies elsewhere in the repo; only a later check caught it.
**Rule.** Every domain concept has one owner module. Before writing or approving code or a spec, run a whole-repository concept-duplication sweep rather than stopping at local helpers. When two or more areas express the same concept (Rule of Two), design and extract one shared owner now — or require a neutral seam plus a filed consolidation row when sweeping every caller exceeds scope.
**Check.** The review bar and entry-file template ask builders and reviewers to sweep the whole repository and name the single owner of each shared rule.

### The prompt was given the answer
**What happened.** An agent gave up when one input was short. The fix added a sound general rule (name what is missing, show what you tried) and, beside it, a starter plan that said which other source to read in that exact case. The check printed a warning, and the change merged with its proof still open. The owner sent it back: the agent should work that out itself, and text like this teaches one task, not how to handle the next one.
**Rule.** Keep the general rule and delete the recipe. Prove the rule in runs without the recipe, on other kinds of task. A reviewer asks of each added line: would it help on a different kind of task?
**Check.** `factory ship ready` with `ships.agent_text_recipes` blocks a sentence that says what to do when a given input is short, missing or failing, until a `Task recipe cleared by:` line from someone who did not build it. It matches wording only; the reviewer's question covers starter plans and other phrasings.

### A merge restarted a long job
**What happened.** A long job ran on a service that redeploys whenever files under its watch paths change. A merge that touched those paths redeployed the service and ended the job partway through.
**Rule.** While a long job runs, check each merge against the watch paths of the service running it, and hold the merges that touch them, or plan the restart.
**Check.** Prompt rule; a small script can compare a pull request's files with the service's watch paths.

### An agent-text fix broke what already worked
**What happened.** A change to an agent's prompt fixed the fault it targeted and passed its held-out runs, but nobody rechecked the behaviours that already worked, and nobody watched real runs after release. A wording like "not applicable" also let a change through with no runs and no second reader, and runs were cited by their pass lines while some had stalled.
**Rule.** A pull request that adds agent text names the working behaviours it rechecked ('Must not degrade:') and the read of real runs after release, with who reads, for how long and the way back ('After release:'). Named runs need a 'Traces read:' line; either line saying no runs needs a 'Held-out reader:'.
**Check.** `factory ship ready` (`factory/agenttext.py`), with tests for each line.

### The local gate ran a CI step differently from CI
**What happened.** A CI step that defined shell functions and wrote its logs under the runner's temp folder failed in the local pre-ready gate on every branch, though it passed in CI. The gate had run the step without that folder set, so the step wrote to the filesystem root; an earlier version also joined the step's lines with '&&', which breaks any function.
**Rule.** Run a CI step locally the way the runner does: the whole script, with -e and pipefail, and the runner's variables the step reads set to local equivalents.
**Check.** `factory pre-ready` (`run_gate`), with a test of a step that uses functions, the temp folder and a failing pipe.

### A stacked pull request looked green
**What happened.** CI ran its test workflows only on pull requests into the main branches. A pull request stacked on another feature branch showed one passing check and four skipped, so the merge-ready check passed it with its tests never run. Several pull requests sat in that state.
**Rule.** A pull request is merge-ready only on a base CI tests. Retarget it once the one below merges, or link the two as a stack on the code host: GitHub tests every layer of a stack as if it went into the stack's base. Then bring the owner one request for the whole stack.
**Check.** `factory ship ready` blocks any base outside `ships.ci_bases`. With `ships.stacks` on it accepts a layer of an open stack on one of them (skipping only landed layers with `merged_at` set; a layer closed without merging blocks everything above it), and `factory ship stack N` writes the one request for stack N.

### A large change passed a check unread
**What happened.** A pull request with 360 changed files passed a check that looks at which files changed. The file list it read stopped at the first 100.
**Rule.** Read every changed file name. `gh pr view --json files` stops at 100; the REST list, paged, has them all.
**Check.** `factory ship ready` reads the paged list, with a test of a 360-file change.

### Evidence through the owner's browser
**What happened.** A thread that walked a feature in the owner's own browser recorded a GIF. The recording left temporary files, and maybe a save box, in the owner's downloads.
**Rule.** In the owner's browser, evidence is screenshots only: no recordings, downloads or save dialogs. A dialog blocks the browser for every session until the owner closes it.
**Check.** Prompt rule.

### A merge ask reached the owner with open review threads
**What happened.** A thread put a merge ask on the owner's list while its pull request still had unresolved review threads. The merge-ready check would have blocked it, but nothing made the ask run the check, and a push after the ask could break a ready pull request without anyone noticing.
**Rule.** A merge ask stays on the owner's list only while the merge-ready check passes on the pull request's current head. One that stops passing comes off the list and goes back to its owner; one whose pull request merged closes itself.
**Check.** `factory ship gate`, run by `factory sweep`.

### The ready check passed a merged pull request and a conflicting one
**What happened.** GitHub answers UNKNOWN for a pull request's merge state until it has worked it out. The merge-ready check treated UNKNOWN as "no conflicts" and never looked at whether the pull request was still open, so it passed one that had already merged and one that conflicted with its base. The owner got a wrong list.
**Rule.** A pull request that is not open is not merge-ready. Read an UNKNOWN merge state again a few times; if it stays unknown, block. A "conflicting" answer blocks as "dirty" does.
**Check.** `factory ship ready`, with tests for each case.

### The base branch's failure blocked every pull request
**What happened.** A check the merge queue does not require started failing on the base branch itself: once from a security scan's findings in a shared image, once from a teammate's merge that broke a test-hygiene gate. Every pull request then failed the same check, and the merge-ready check blocked all of them for a fault none of them made. The first fix let the scan through by job name, which would also have let through any new finding.
**Rule.** A failing check passes only when the queue does not require it, the base branch fails it too, and everything the pull request's job log names (files, finding ids) is also named by the base's failing log, with none of those files in the pull request's diff. An unreadable log blocks. A check the base never runs needs its accepted findings listed by id, counted one per table row: a scan table merges the id cell when one finding hits several packages, so counting ids reads such a log as unreadable. The merge ask carries the printed line, never "green".
**Check.** `factory ship ready` (`factory/inherited.py`), and `ship gate` refuses an ask without the line.

### Example tests missed invariant bugs
**What happened.** Hand-picked example tests passed while mathematical and state invariants (conservation, caching, conversions, calendars) broke on edge combinations the examples never tried.
**Rule.** For mathematical and state invariants, pair example tests with property-based tests (e.g. Hypothesis or fast-check).
**Check.** Prompt rule in the entry-file template (`START_HERE.md`).

### Dead code left tombstones behind
**What happened.** Cleanups deleted behavior but left behind "removed X" / "do not use old Y" comments, unused stubs, and negative prose that confused later agents and primed the old pattern.
**Rule.** Delete cleanly: remove dead code, flags, and prose outright with zero negative tombstones or unused stubs.
**Check.** Prompt rule in the entry-file template (`START_HERE.md`).

### Mid-layer fixtures hid an assembler bug
**What happened.** A fix passed tests built from hand-stamped mid-layer fixtures while the real caller/assembler path still produced broken inputs in production.
**Rule.** Prove fixes end-to-end through the real caller/assembler path, not only hand-stamped mid-layer fixtures.
**Check.** Prompt rule in the entry-file template (`START_HERE.md`).

### A specialist reviewer caught what the usual pair missed
**What happened.** A quantitative spec passed the usual cross-family review. The owner asked for one more review by a model strong at maths, and it found a real error. A local-stack run then showed the fix on its real path.
**Rule.** Prove a change twice before ready: a review from another model family (plus a specialist reviewer for work in its field), and a run on a local stack. Which model fills each role is the factory owner's preference, set in config, never in briefs or code.
**Check.** `[roles]` in the config and `factory run <role>`; the proof bar in the entry-file template.

### A ban on a model outlived its reason
**What happened.** One vendor's runs were refused in the launch script after a bad stretch. When that vendor's model became the best reviewer for one kind of work, the ban blocked it, and lifting it meant editing scripts and rules in several places.
**Rule.** Model choice lives in one editable place, the role config. Scripts never refuse a vendor outright.
**Check.** `[roles]` in the config; `factory run <role>`.

### More output, not better output
**What happened.** Agents produced many pull requests that passed CI. Several grew the code where a smaller change would do, repeated a concept the repository already had, or padded docs with filler. Each passed review because the checks were green.
**Rule.** Judge work on craft, reuse, subtraction and how the product feels. Green checks and volume are not quality.
**Check.** The craft line in the review bar and the engineering bar in the entry-file template.

### Screenshot proof quietly stopped
**What happened.** Pull requests used to carry screenshots of the local run, and the owner liked them. A week later most carried none, and the check still passed. It counted any image in the section, so a review badge appended to the end of the body passed as a screenshot, and so did a link to a file on the agent's own disk. Each thread had also made its own screenshots branch by hand, so there was no easy way to do it right.
**Rule.** Count only images the reader can open: embedded from the code host. Give agents one command that uploads screenshots and prints the tags to paste. A change outside the UI folders that a user still sees says so, and carries the same proof.
**Check.** `ship ready` counts only code-host images in the walk section and names local paths (`ships.ui_paths`, `ships.user_paths`); `factory shots` uploads screenshots and prints the tags.

### A pull request ready to merge waited unseen
**What happened.** A thread marked a pull request ready and moved on. Its checks passed a few minutes later, and nothing told the Router. The owner found it by asking. The merge-ask check re-checked only asks already on the owner's list, so a ready pull request with no ask was invisible to it.
**Rule.** Whoever marks a pull request ready watches its checks and sends the merge ask the moment it passes. The Router brings merge-ready work to the owner without being asked. A sweep finds clean, out-of-draft pull requests of ours that no merge ask covers.
**Check.** The watch rule in [factory-ships](../../skills/factory-ships/SKILL.md); `factory ship unasked --notify` in the Router's scan.

### A blocked pull request dropped off every list
**What happened.** A pull request marked ready had a failing check and two open review threads. Nobody pushed to it for more than a day. The merge-ready sweep looked only at clean pull requests, so nothing named it until the owner remembered it.
**Rule.** No open pull request goes quiet unseen. One that is blocked with no commit for hours, or a draft quiet for a day, is named to its owner and the Router daily until someone pushes, answers, hands it off or parks it on purpose.
**Check.** `factory ship stalled --notify` in the Router's scan (`ships.stalled_ready_hours`, `ships.stalled_draft_hours`, `ships.parked_label`).

### Most pull requests of one day went back to their builders
**What happened.** In one day the owner sent most pull requests back. A fix rested on a fault seen only on a local run. Screenshots were embedded but nobody had looked at them: one showed a raw internal id, another an unexplained error banner. "Not walked" lines were taken on trust, and agent-behaviour changes were walked only with seeded data or direct calls. Two changes went untested because their feature flag was off on the local run; one of them forced the flag on in a working copy and called that proof.
**Rule.** Specs and reviews of fixes and guards carry 14 to 30 days of production and staging counts. Reviewers open every screenshot. "Not walked" names a blocker the reviewer checks. Agent-behaviour changes get a plain-words walk on a real model. A flag off locally is a local-run gap to fix, never a reason to skip proof.
**Check.** The review bar template (production premise, open every screenshot, "not walked" is a claim). `ship ready` with `ships.flag_excuse` blocks testing text that skips the walk because a flag is off locally, or forces the flag on in a working copy.

### Ended stacks left their sidecar containers running
**What happened.** Each local run of the product started a sandbox container and a proxy beside it. Ending the stack removed the sandboxes but not the proxies, and hundreds piled up. The repo's clean-up script matched container names with a pattern that a rename had made stale months earlier, so it reported nothing to remove.
**Rule.** Whoever ends a stack removes, by id, every container it made, sidecars included, and says the count in the end note. A clean-up script that matches by name has a test with today's real names.
**Check.** The end note in the stack hand-off; the name test in the product repo's clean-up script.

### A screenshot tag pointed at a commit the host never had
**What happened.** Two threads uploaded screenshots at the same moment from different worktrees. Each worktree had its own lock, so one push lost, and its commit stayed local. A rerun found nothing new to stage, skipped the push, and printed tags for that local commit. The pull request showed broken images.
**Rule.** One lock covers every worktree of the repo. Local commits are rebased onto the host's branch and pushed whenever the host lacks them, even with nothing new to stage. No tag prints until the host holds the commit.
**Check.** `factory shots` and its test with a commit left local and a second thread pushing first.

### A tool server change reached a merge ask with unit tests only
**What happened.** Two pull requests that changed a server other programs call reached the owner's merge ask with no real call to a local run in their bodies. The screenshot check covered only web pages, and one body said "User-visible: no" because its new capability sat behind a flag that was off.
**Rule.** A change to such a server shows real calls to a local run: the loopback endpoint and the calls, with the flag on. A caller is a user, so "User-visible: no" does not excuse it; only a reasoned "Interface-visible: no" does.
**Check.** `ship ready` blocks a change to `ships.interface_paths` without a "Real call proof" section or that line.

### An agent fix said "User-visible: no" while users watch the agent's steps
**What happened.** A fix to how a scheduled agent hands work to a helper reached the owner with no screenshots and "User-visible: no". The product shows each run's steps to its users in an activity view, so the failure and the fix were both on screen.
**Rule.** When users can read an agent's steps, a fix to those steps is user-visible: show the activity view before and after. "User-visible: no" must name that view and say why it does not show the change.
**Check.** `ship ready` blocks a change to `ships.activity_paths` whose "User-visible: no" does not name `ships.activity_view`.

### Specs for changes that never reach production
**What happened.** Fixes to the local development stack each waited on a written spec and the owner's approval, the same path as a production feature, while the gaps they fixed kept interrupting the owner's own testing.
**Rule.** Local development tooling that never ships skips the spec: build it, prove it on a local run, get a cross-family review, and ask to merge. The list of such paths stays narrow; one file outside it means the spec path.
**Check.** `ships.local_paths`; `ship unasked --notify` names a local-only pull request as needing no spec.

### Speed came from running steps side by side
**What happened.** The owner pressed for a fix to move faster. The Router kept the cross-family review, the architecture check and a short local walk, and the owner said that was right: speed should come from parallel work, never from dropped steps.
**Rule.** Under time pressure, start the independent proof steps at once. Never skip a review, a re-review after fixes, or the real local run.
**Check.** Prompt rule in the Router skill and the START_HERE template.

### A local run counted as the last check
**What happened.** Changes proved on a local stack were treated as tested. A local stack lacks staging's real services, data and configuration, and the owner ruled that every change is tested on staging after merge, with local testing no substitute.
**Rule.** Local proof before merge, staging proof after merge, both before production or a flag turns on.
**Check.** Ship rows have a staged stage between merged and released: `check --rows` owes the owner a row until `ship staged` records the check, and `ship release-check` exits 1 while a merged ship is unstaged.

### The code worked; the feature was never used
**What happened.** A pull request added a reader so an agent would stop misreading a file. Unit tests passed on dozens of inputs, and the body said so. But no real run read that file through the reader: the only run used it once on another input and then fell back to the old way. It was nearly called merge-ready.
**Rule.** Code working and feature working are different claims. Before ready or a merge ask, show a real run where the target user or agent takes every shipped path and the problem improves. A path that rests on unit tests, or a tool the agent ignores, keeps the pull request in draft until the fix is rethought.
**Check.** The review bar template's "Feature working, not code working".

### One set of screenshots proved three pull requests
**What happened.** A stack of three pull requests each carried the same four screenshots, all taken of the stack top. The owner noticed the repeat; none of the three showed the part its own pull request changed.
**Rule.** Each pull request's screenshots show what it changes against its own base, taken for it and stored under its own number. A reused image says why it shows this change.
**Check.** `ship ready` with `ships.own_screenshots` blocks an image stored under another pull request's folder.

### Size was only questioned for one kind of change
**What happened.** The review bar asked numerical code for the smallest design, and nothing asked the same of anything else. A first step that added one table and one writer reached about 2,000 lines, most of them tests; another pull request passed 9,000. No one asked what the smallest version was until the owner saw the size.
**Rule.** Once you set size limits, every pull request shows its production, test, generated, migration and docs lines, and a large one (production or test lines over your limits; generated, migration and docs lines never count) carries a subtraction pass: the single owner of each new rule, what was cut, and why the rest is the minimum. A very large one also needs a reviewer to confirm it cannot be split. Set the limits from your own merged pull requests.
**Check.** `ship ready` once `ships.size` sets the limits (off by default); the review bar template's "Size".

### Seventeen screenshots never showed a dead button
**What happened.** A report redesign passed ten review rounds and carried seventeen screenshots. The first person to use it gave up within minutes: the "Show all" buttons were gone from new and old sections alike, leaving "Showing 10 of 13" with no way to see the rest, and a chart of small unlabelled boxes did nothing on hover or click, so nobody could tell what they were.
**Rule.** A UI walk uses the screen as a user digging into the data: for every "Showing X of Y" or "+N more" count it opens the control that shows the remaining rows (no such control is a finding), it clicks every expander, sort and switcher, and hovers, focuses, clicks and taps every chart mark without a label that fits. Removing an existing drill-down is a regression even when the new section looks better. A check that was skipped goes on the "not walked" line, not in the walk's lines. Static screenshots alone never sign off a screen.
**Check.** `ship ready` once `ships.walk_lines` names the lines (for example "Drill-downs" and "Unlabelled marks"); the review bar template's "Use the screen".

### The testing evidence proved that we tested, not that it worked
**What happened.** A pull request that added one library function reached a merge ask with held-out runs as its evidence. The runs were on a combined branch with three sibling changes; two of four used a sibling's helper, none used this change's function, and nobody scored the answers. A later edit was waved through with "carries, no re-run". Every line was true, and none of it showed this change working.
**Rule.** Testing evidence is a run on this pull request's head where the behaviour it ships was triggered and met its outcome bar. It names the shipped path, the head, how many runs took the path, and the verdict. A run on another branch, a run that used something else, activity with no verdict, or a carried-over result keeps the pull request in draft.
**Check.** `ship ready` once `ships.this_pr_proof` is on; the review bar template's "Proof that this change passed".

### Plain English invented words the readers did not know
**What happened.** Agents told to write plain English and avoid jargon wrote an investment report full of phrases they had coined, with figures given in "points against the benchmark". Its readers are investment professionals; the first one to read it could not tell what the terms meant and expected the field's own words: active weight, active return, return contribution, and figures in percent or basis points.
**Rule.** Plain English cuts filler and vague prose. It keeps the standard terms of the reader's field, and where none fits, it shows the formula ("holding weight - benchmark weight") rather than coining a word.
**Check.** The review bar template's "Standard terms"; `ship ready` notes added lines that match `ships.terms`. It skips code comments, which only developers read: on the first real pull request they were most of the notes. Headings in prose files still count.

### The gates moved to another CI job
**What happened.** The check run before every push read its gates from one named CI job. A change to the repo moved those steps to a new job. The check found none, ran the rest and printed ALL PASS for seven hours.
**Rule.** A check that reads its work from another file fails when it finds none. An empty list is a fault, not a pass.
**Check.** `factory pre-ready` reports NOT RUN and exits 1 when the job has no matching step, and names the job that has them now.

### A whole-repo check blamed every branch for the base branch
**What happened.** We added a local gate that compares the whole repo's lint findings with their recorded counts. Three lines already failed on the base branch, so run as it stood the gate would have failed every branch for them.
**Rule.** Run a whole-repo gate on the branch and on the commit it started from. Fail on what the branch adds, and name what was there before.
**Check.** Prompt rule.

### An answered message was not a decision
**What happened.** Threads asked for merges on the bus. The Router replied to each message, and nothing recorded what became of the pull request. Ready work waited for days, off the owner's list.
**Rule.** An ask stays open until it is on the owner's list or has a written reason to wait. A reply does neither.
**Check.** `ships.open_unasked_after_hours`: `factory ship unasked --notify` names each undecided pull request again, and opens an old ask by itself. `factory ship hold` writes the reason, for one head and a few days.

### The description was written for the checks
**What happened.** Each check asked for one more line of proof in the pull request's text, and nobody had said where the lines go. Descriptions grew to thousands of words of fault lists, commands and the agents' own names for their batches and sessions. The owner opened one and could not tell what it did, nor find its issue.
**Rule.** The page is for a person who knows nothing of the agents' work: the issue link, what was wrong, what changes, how you know, what is not proven. Proof for the checks is folded.
**Check.** `ships.description`: `factory ship ready` blocks too many visible words, your own names for work, and a missing link. It reads folded proof as before.

### "Clean" was dated
**What happened.** The base branch gained new checks. Pull requests that broke them still showed as clean, because the code host had judged them before the base moved.
**Rule.** "Clean" holds for the base it was judged against. Before a merge ask, try the merge with today's base.
**Check.** `ships.try_merge` and `ships.try_merge_command`: `factory ship ready` blocks a head that no longer fits.

### A broken tool gave a verdict
**What happened.** A check ran a repo's own tool on a merged tree. When the tool itself failed, the result had to mean something, and "fails" would have blamed a sound change while "fits" would have passed an untested one.
**Rule.** A tool that fails says "not checked". It never says "failed", and never "fine".
**Check.** `factory ship ready` blocks on exit 1 of `ships.try_merge_command` only; any other failure prints `not checked`.

### Make the product more capable than the factory
**What happened.** Agents testing the product reset a stuck run from outside, which no user can do, so the product stayed unable to free itself.
**Rule.** Don't reset a stuck product run from outside. What the product lacks to free itself is the work.
**Check.** Prompt rule.

### A cache hid slow work
**What happened.** Agents put a cache in front of a slow job and cut two hours to one. The fault was in how the job spread its work; done in batches, it took seconds.
**Rule.** Before you add a cache, ask what makes the work slow: the algorithm, the way the data is fetched, or the concurrency. Fix that and time it again. A cache over work that is already done well is fine.
**Check.** The [review bar](../../skills/factory-runs/templates/review-bar.md) asks for the time without the cache.

### Workarounds and first-working hot paths stopped short of hardware limits
**What happened.** Under pressure, agents masked slow or flaky paths with caches, raised timeouts, or artificial caps, or stopped as soon as a hot-path change first turned green without comparing measured speed to what the hardware can do — while occasionally over-optimizing cold bugfixes.
**Rule.** Fix root causes instead of adding workaround caches, raised timeouts, limits, or caps that mask slow or broken code (keep genuine safety, correctness, and external-dependency bounds). On hot paths and scale work, never stop at the first working result: agree on the representative workload and metric, compute the relevant hardware bound (bandwidth, cycles, cores, or frame time), iterate on measured gains until near that bound or explain what accounts for any material remaining gap, and keep only measured gains. Leave cold bugfixes simple.
**Check.** The [review bar](../../skills/factory-runs/templates/review-bar.md) flags workaround caches/timeouts/caps that mask a fault or duplicate a fast uncached path, hot-path changes without a hardware bound and measured gains, and hot-path complexity added to cold bugfixes.
