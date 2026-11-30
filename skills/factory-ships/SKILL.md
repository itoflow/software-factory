---
name: factory-ships
description: Follow a feature from merge to the moment users have it, and through a watch period after. Use before asking to merge a feature, after a release, and when a merged change still isn't switched on.
---

# Ships

A merged pull request is not a shipped feature. Between merge and users there
is often one more step (turn on a flag, start a job, run a migration in
production, publish docs), and that step is the one people forget.

```sh
factory ship add login --title "New login page" --prs 41,42 \
  --after-release "turn on the login flag for everyone" --watch "sign-ins per day above last week's"
factory ship check --rows
factory ship launched login --watch-until +7d
factory ship done login
```

- `factory ship check --rows`: run from cron every 30 minutes


Stages: building, merged, released (the merge commit is on the release ref),
watching (the launch step was seen working), done.

- Add the ship row before you ask for the merge. `--after-release` names the
  launch step; `--watch` names the number that shows users have it.
- When every pull request is merged and on the release ref, `check --rows` opens
  a due row for the Router: "released but not launched: do now: ...".
- Mark `launched` only after you saw the step work in production.
- When the watch ends, a row asks someone to read the number, then `done`.

Config: `[ships] repo` (where to run git and gh) and `release_ref`
(default `origin/main`).

## Lessons

[docs/lessons/review-and-ship.md](../../docs/lessons/review-and-ship.md)
