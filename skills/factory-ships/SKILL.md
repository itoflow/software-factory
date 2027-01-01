---
name: factory-ships
description: Follow a feature from merge to the moment users have it, and through a watch period after. Use before asking to merge a feature, after a release, and when a merged change still isn't switched on.
---

# Ships

A merged pull request is not a shipped feature. Between merge and users there
is often one more step (turn on a flag, start a job, run a migration in
production, publish docs), and that step is the one people forget.

```sh
factory pre-ready ../app-builder
factory ship ready 42
factory ship stack 7
factory ship hold 42 "waits for the release"
factory ship add login --title "New login page" --prs 41,42 --owner builder \
  --after-release "turn on the login flag for everyone" --watch "sign-ins per day above last week's"
factory ship check --rows
factory ship staged login --note "signed in on staging; the new page loaded"
factory ship release-check
factory ship launched login --watch-until +7d
factory ship done login
```

- `factory pre-ready`: run in the worktree before `gh pr ready` and before a push
- `factory ship check --rows`: run from cron every 30 minutes


Stages: building, merged, staged (checked on staging after merge), released (the merge commit is on the release ref),
watching (the launch step was seen working), done.

- You take your own pull request to merge-ready: mark it ready, fix CI and
  review feedback, run `ship ready`, add the ship row. If your safety check
  refuses a routine step (marking ready, re-running checks), send it to the
  Router to run. Don't wait on the owner; the merge itself stays theirs.
- A draft pull request skips some CI jobs, and some checks run only in the
  pre-push hook, so their failures arrive after ready, one push each. Before
  you mark a PR ready or push, run `factory pre-ready` in its worktree. It reads the
  gate list from the repo (the CI job named by `preready.job`, the pre-push hooks
  that take no file names, `preready.extra`), not from a list someone keeps by
  hand, and prints PASS, FAIL, SKIP or NOT RUN for each, with at most 8 filtered
  lines per failure. Exit 1 means do not mark ready. A NOT RUN is not a pass:
  fix the setup (a missing environment, an unreadable file) and run it again.
- When a pull request adds text an agent reads (prompts, skills, guides, tool
  descriptions: `ships.agent_text_paths`), `ship ready` prints the added lines and
  warns on ones that look fitted to the test: a quoted user phrase, an "if the
  user says" list, an all-caps name, a number that is also in the test. Fix
  each warning with a general rule. It then blocks until the PR body has a line
  starting `Held-out prompts:` that names runs on prompts you did not tune
  against, and who wrote them. If that line says none, it blocks until a line
  starting `Held-out reader:` names someone who did not build the change and
  agrees none is right. Writing "none" yourself is grading your own work.
  Runs you name need a `Traces read:` line: who read each run's trace, and
  what stalled. Every such PR also needs `Must not degrade:` (the behaviours
  that already worked, and how you rechecked them) and `After release:` (what
  real runs are read, by whom, for how long, and the way back).
- Agent text holds rules that work for any task, never the answer for one kind
  of task: which source to read when a named input is short, or a starter plan
  for one question. When a run fails for want of such a line, fix the general
  cause: what the tool returns, the data, or a rule that holds elsewhere too.
  With `ships.agent_text_recipes` on, `ship ready` blocks the common wording
  of the first kind until someone who did not build the change clears it in
  `Task recipe cleared by:`. The reviewer judges the rest.
- With `ships.description` set, `ship ready` blocks a description a person
  cannot read. Write it for someone who knows nothing of the agents' work: the
  issue link, what was wrong, what changes, how you know, what is not proven.
  Put lines of proof under `<details><summary>For the checks</summary>`.
- With `ships.real_run` on, every pull request that changes production code
  (outside `ships.local_paths`) carries a `Real run: <where, on which real
  data>, <what was run>, <what came out>` line, shown beside the title in
  `ship ready` and automatic merge asks. Missing local data is not a reason to
  skip proof; self-exemptions block, and any exception is a person's decision in
  the review.
- With `ships.outside_read` on, `ship ready` starts a read-only cross-family
  run of the exact diff once nothing else blocks, and blocks until another
  model family than the recorded builder's answers all three questions, marks
  each `FINE`, and ends with `PASS`. The builder's family comes only from
  `ships.builders`; no body line, tracker row, ship row or bus message waives
  it or overrides the builder, and a failed or incomplete reader says
  `not read`, never `pass`. A verdict is good for one head
  commit, its merge base, the title and the description: finish the change
  and its description first, then ask (`--reread` retries a failed read).
- With `ships.size` set, `ship ready` prints the pull request's lines in five
  parts (production with its largest files, test with its ratio to
  production, generated and checked-in data, migrations, docs) and blocks a
  large one until the body has a line starting `Subtraction pass:`: the
  single owner of each new table or rule, what you cut, the smallest version
  you considered, and why this is the minimum. Over a higher limit it also
  needs `Size cleared by: <who> #<message>` from a reviewer who agrees it
  cannot be made smaller or split. Run the pass before the first review round,
  so reviewers read the smaller diff.
- A spec ask on the owner's list carries `Spec by: <family>` and
  `Cross-family review: <run name>` (or `<family>: <who read it>`), from a
  model family other than the author's. `factory sweep` takes one without it
  off the list.
- Before you say "merge-ready", run `factory ship ready N` and paste its first
  line. It must show draft=false, unresolved_threads=0, no running checks, and
  no failing check except ones it prints as `failed, not required by the
  queue, ...` (the base branch fails them the same way). Copy each such line
  into the merge ask; never call that pull request green. `factory ship gate`
  takes an ask off the owner's list when `ready` stops passing or the line is
  missing.
- A code host's "clean" is dated: it judged the head before the base moved.
  With `ships.try_merge`, `ship ready` merges the head with today's base and
  runs `ships.try_merge_command` there. A `not checked` note means the try
  failed to run: it says nothing about the pull request. With
  `ships.required_checks_ran`, a required check that was skipped, cancelled or
  never started blocks too: run it again and wait.
- After you mark a pull request ready, watch its CI in the same turn: one
  background command that waits on the checks and then runs `factory ship
  ready N`, not a sleep loop. The moment it passes, send the merge ask to the
  Router. For a pull request that needs a spec, put the spec link and its
  state beside the ask, and do not hold it in draft or off the list waiting
  for the approval: the owner approves the spec and merges in one pass. If
  `ships.ask_waits_for_spec` is true in your config, your owner wants the
  approval first: for such a pull request, send the ask only once ready
  passes and the spec is approved. A local-only pull request
  (`ships.local_paths`) needs no spec, so its ask goes as soon as ready
  passes either way. The Router puts every merge-ready pull
  request on the owner's list without waiting to be asked. A periodic sweep
  of your own open pull requests that are out of draft and clean on the code
  host, with no merge ask and not already queued, catches any that slipped:
  `factory ship unasked --notify`.
- A reply on the bus does not decide a merge ask. Put the ask on the owner's
  list, or write why it waits: `factory ship hold N "why"` (that head,
  `ships.hold_days` at most). With `ships.open_unasked_after_hours` set, the
  sweep names each undecided pull request again until one of the two happens,
  and opens a thread's old ask on the list in its own words.
- Local development tooling that never ships to production (`ships.local_paths`:
  launchers, their tests) skips the spec: build it, prove it on a real local
  run, get a review from the other model family, mark it ready, and send the
  merge ask. Low risk and easy to prove does not need the path a production
  feature takes. One file outside the list puts the change back on that path;
  split the file out rather than widen the list.
- Screenshots of the hand walk go in with `factory shots PR IMAGE...`, which
  prints tags to paste into the body. `ship ready` counts only images from the
  code host (`ships.ui_paths`, `ships.user_paths`). A change to a server other programs call
  (`ships.interface_paths`) shows real calls to a local run, not unit tests alone.
  `ships.walk_lines` names lines a UI walk must carry, such as "Drill-downs" and
  "Unlabelled marks": what was clicked, hovered and tapped, and what it did.
- During a move from one runtime to another, list the pair in `ships.pairs`:
  `ship ready` then blocks a change to the old side alone unless the PR body
  says why the new side needs nothing.
- With `ships.stacks` on, `factory ship stack STACK_OR_PR` checks every open layer of a code-host stack bottom first against the same bar as `ship ready` (required checks, inherited failures and `try_merge` run against the stack's base branch). It gives one merge ask up to the highest ready layer, so the ones below land with it in order; a loose branch outside a stack and an unreadable stack list both block.
- After a batch of merges, check that every change you queued merged or is
  still queued. A merge queue can drop an entry when others merge first.
- You own what you build through production. Add the ship row with
  `--owner <your bus name>` before you ask for the merge. `--after-release` names the
  launch step; `--watch` names the number that shows users have it.
- When every pull request is merged and on the release ref, `check --rows` opens
  a due row for the owner (the Router when none is set) and sends them one
  line: "released but not launched: do now: ...". Do it and tell the Router.
- Check every shipping change on staging after it merges, on the path a user
  takes, before it goes to production or its flag turns on. A local run before
  merge is required and is never a substitute: staging has the real services,
  data and configuration. Record it with `factory ship staged ID --note "what
  ran and what it showed"`; until then `check --rows` owes you a row. Before
  any release ask, run `factory ship release-check`: it exits 1 while a merged
  ship is unstaged. Tooling in `ships.local_paths` ships nothing and passes to
  staged by itself.
- Mark `launched` only after you saw the step work in production.
- When a change fixes an issue someone filed (a bug report, an agent's own
  escalation), name the issue in `--after-release` ("close issue #N once seen
  fixed in production"). Comment on the issue when the change merges, and close
  it once you see the fix in production. An open issue for a fixed problem
  hides the ones still open.
- When the watch ends, a row asks someone to read the number, then `done`.

Config: `[ships] repo` (where to run git and gh) and `release_ref`
(default `origin/main`).

## Lessons

[docs/lessons/review-and-ship.md](../../docs/lessons/review-and-ship.md)
