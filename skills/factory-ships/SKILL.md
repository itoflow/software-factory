---
name: factory-ships
description: Follow a feature from merge to the moment users have it, and through a watch period after. Use before asking to merge a feature, after a release, and when a merged change still isn't switched on.
---

# Ships

A merged pull request is not a shipped feature. Between merge and users there
is often one more step (turn on a flag, start a job, run a migration in
production, publish docs), and that step is the one people forget.

```sh
factory ship ready 42
factory ship add login --title "New login page" --prs 41,42 --owner builder \
  --after-release "turn on the login flag for everyone" --watch "sign-ins per day above last week's"
factory ship check --rows
factory ship launched login --watch-until +7d
factory ship done login
```

- `factory ship check --rows`: run from cron every 30 minutes


Stages: building, merged, released (the merge commit is on the release ref),
watching (the launch step was seen working), done.

- You take your own pull request to merge-ready: mark it ready, fix CI and
  review feedback, run `ship ready`, add the ship row. If your safety check
  refuses a routine step (marking ready, re-running checks), send it to the
  Router to run. Don't wait on the owner; the merge itself stays theirs.
- Before you say "merge-ready", run `factory ship ready N` and paste its first
  line. It must show draft=false, unresolved_threads=0 and no failing or
  running checks.
- During a move from one runtime to another, list the pair in `ships.pairs`:
  `ship ready` then blocks a change to the old side alone unless the PR body
  says why the new side needs nothing.
- After a batch of merges, check that every change you queued merged or is
  still queued. A merge queue can drop an entry when others merge first.
- You own what you build through production. Add the ship row with
  `--owner <your bus name>` before you ask for the merge. `--after-release` names the
  launch step; `--watch` names the number that shows users have it.
- When every pull request is merged and on the release ref, `check --rows` opens
  a due row for the owner (the Router when none is set) and sends them one
  line: "released but not launched: do now: ...". Do it and tell the Router.
- Mark `launched` only after you saw the step work in production.
- When the watch ends, a row asks someone to read the number, then `done`.

Config: `[ships] repo` (where to run git and gh) and `release_ref`
(default `origin/main`).

## Lessons

[docs/lessons/review-and-ship.md](../../docs/lessons/review-and-ship.md)
