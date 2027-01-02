# Config and files

## Where things live

Everything private lives in the **factory home**: `$FACTORY_HOME`, default
`~/.factory`. Nothing private lives in this repo.

| Path | What |
| --- | --- |
| `factory.toml` | Config. All keys optional. Example: [examples/factory.example.toml](../../examples/factory.example.toml) |
| `threads.tsv` | One line per thread. Example: [examples/threads.example.tsv](../../examples/threads.example.tsv) |
| `tracker.sqlite` | Rows, events, bus messages, ships. SQLite in WAL mode. |
| `TRACKER.md` | Rendered by `track render` and `sweep`. Don't edit. |
| `briefs/` | Your briefs. `briefs/restart.md` is used by `threads start` for resumed threads. |
| `charters/<name>.md` | A thread's standing mandate, put in its system prompt at every start and resume. |
| `threads/<name>/prompt.md` | The header plus brief each thread was started with. |
| `runs/<name>/` | One folder per run: `prompt.md`, `started`, `owner`, `kind`, `last.md`, and the watcher's marks `reported`, `fallback`. |
| `watch_state.json`, `watch.heartbeat`, `watch.lock`, `.bus_wake` | The watcher's memory, last pass time, single-pass lock, and wake marker touched by `bus send`, `bus inbox`, and `board` transitions. |
| `.last_full_scan` | When the last full sweep finished. The attention view reads it. |
| `.digest_state.json`, `digests/` | The digest's last message id and pass time, and the digest files. |
| `traces/` | `pointers.json` maps each example pointer to its run (keep it private); `last_day` keeps the digest to one cohort section a day. |
| `said/index.sqlite` | The search index `factory said` builds over the owner's typed turns. Safe to delete; the next run rebuilds it. |

## Environment

| Variable | Does |
| --- | --- |
| `FACTORY_HOME` | The factory home. |
| `FACTORY_CONFIG` | A config file elsewhere. |
| `FACTORY_DB` | A tracker database elsewhere. |
| `FACTORY_SESSION` | The tmux session name; overrides `[tmux] session`. |
| `FACTORY_WHO` | Who is writing. Set per thread window by `threads start`. |
| `FACTORY_PYTHON` | The Python the `bin/factory` shim runs (default `python3`). |
| `FACTORY_DENYLIST` | The deny-list for `leakcheck`. |

## factory.toml

| Key | Default | Meaning |
| --- | --- | --- |
| `home` | `~/.factory` | The factory home. |
| `owner.name` | `owner` | How views and messages name the human. |
| `owner.utc_offset_minutes` | `0` | Adds a local clock to the attention view. |
| `tmux.session` | `factory` | The tmux session for threads and runs. |
| `router.name` | `router` | The Router's bus name. |
| `router.scan_stale_hours` | `2` | The attention view turns yellow after this. |
| `router.keep_informed` | `{}` | Thread name to hours. The sweep warns when the Router has sent that thread nothing for longer. |
| `tracker.quiet_hours`, `tracker.stall_hours` | `24`, `48` | For `quiet`, `doctor` and objective rows. |
| `bus.max_chars` | `4000` | Longer messages are refused: send a file path. |
| `bus.nudge_after_s`, `bus.nudge_cooldown_s`, `bus.new_mail_cooldown_s` | `120`, `600`, `15` | Minimum age before nudging, repeat ceiling while nudged mail stays unread, and shorter cooldown for brand-new mail once prior nudged mail has been read (set equal to `nudge_cooldown_s` to disable). |
| `bus.inline_mail` | `[]` | Threads whose nudge holds their short messages themselves, marked read on delivery; `["all"]` for every thread. The others get a fixed line that names the inbox command. |
| `bus.hold` | `[]` | Script lines to the Router that wait for the next sweep: `{from = "ship-check", starts = "STALLED:"}` (no `starts`: every line from that sender). Nothing is nudged or alerted for them; `factory sweep` prints them in one list and marks them read. List only lines that can wait an hour. |
| `bus.stuck_alert_s` | `3600` | Unread this long: alert the Router, also when the pane is idle and gets the notices. The Router's own stuck mail goes to the owner as a notification instead (needs `watch.notify`). |
| `bus.extra_names` | `[]` | Mailboxes that are not threads but are read, such as a script that polls its inbox. Other names are refused. |
| `promise.overdue_list_hours` | `24` | `promise` lists rows this late for the Router. |
| `pauses.enforce` | `false` | `true`: the tracker refuses a parked row without a reason (`waits_on`) and a next check ahead, or one naming a pause that is not on, and `sweep` tells owners and the Router when a date passes (`pauses tell`). |
| `pauses.max_days` | `31` | The furthest ahead a parked row's date, or a pause's `--by`, may be. |
| `lanes.weekday_hours`, `lanes.weekend_hours` | `24`, `48` | How long an objective's owner may go without reporting on it before `lanes` asks. |
| `watches` | `[]` | `[[watches]]` entries for `liveness`: `name`, `owner`, `log`, `match` (text in the command line), optional `until` (UTC), `quiet_min` (default 45; 0 judges the process only) and `done` (a regex for a line meaning it finished). |
| `standing` | `[]` | `[[standing]]` entries for `standing`: `name` (its own for each entry), `owner`, optional `what` (what counts as a result), `days` (how many may pass without one) and `command` (read-only; the newest `YYYY-MM-DD` it prints is the last result). It runs in a shell, as you, so list only commands you would type yourself. |
| `tracker.ask_words` | `60` | The attention view shows this many words of an ask, then where to read the rest. |
| `digest.planner` | `planner` | Who gets the digest line. |
| `digest.min_messages` | `3` | Fewer new messages (and no new pull requests): wait for the next pass. |
| `digest.skip_senders` | watch, ship-check, promise, digest, lanes, liveness, pauses, standing | Machine senders left out of the digest. |
| `digest.prs` | `false` | Also list pull requests opened since the last pass (`gh pr list` in `ships.repo`). |
| `traces.sources` | none | Read-only commands, `{name, command}`, that print one JSON array of the runs started in the last 2 x `{days}` days: `run`, `kind`, optional `runtime`, `week` (`this` or `prior`), and `traced: 1` on the runs whose trace the source could read and one number per counter or spread column. Optional: `aliases` (the run's other ids, such as a restarted segment's), `stale_copy: 1` (a row from an older copy, dropped when a newer row of the run exists), `group` (the machine or session that ran it) and `started` (epoch seconds). |
| `traces.counters` | none | `NAME = {bad_at, by_source, caught_by, since}`: the section counts runs at or above `bad_at` (or the value in `by_source` for `source:kind`, then for `source`). A line with 3 or more hits from rows that carry `group` and `started` adds `top group-day X/N`. `caught_by` is `owner` or `digest`. |
| `traces.spread` | minutes, tokens, turns | Columns shown as p50/p90, this week and the week before. |
| `traces.shares` | none | `LABEL = [part, whole]`: a share summed over the cohort, such as a reviewer's share of tokens. |
| `traces.splits` | none | `LABEL = {outcome, by, at}`: the outcome's rate (a 0 or 1 column) for runs with `by` at or above `at`, and below it. Use it to put work that looks wasteful, such as reading before acting, beside the result it should buy. |
| `traces.cuts` | `[]` | `{source, at, label}` (`source` may be `*`, `at` an ISO time): a change inside the week. Each counter line adds its rate before and after it. Remove one once it is older than the comparison week. |
| `traces.days` | `7` | The cohort window; the week before is the comparison. |
| `watch.dialog_after_s` | `180` | A pane on a dialog this long goes on the owner's view, and the Router gets one alert that names the pane and the kind of dialog (and the fixed title of a picker such as "Select model"), never text from the request. |
| `watch.dialog_realert_s` | `[900, 3600, 14400, 43200]` | A dialog still open this long after its alert gets another, worded "STILL BLOCKED". Each gap in the list is used once, in turn, and the last one repeats: 15 minutes, 1 hour, 4 hours, then every 12. One number repeats at that interval; `0` turns the repeat off. A different dialog in the same pane (another question or other options) starts a new episode instead. |
| `watch.leave_scroll_after_s` | `1800` | A pane left scrolled back takes no messages. Once the watcher has seen the scroll for this long, and no terminal showing it was touched in that time, the watcher returns it to the live view and sends the nudge. A tmux picker is left alone. `0`: never. |
| `watch.run_idle_s` | `1200` | A run window unchanged this long, without `last.md`, gets a fallback. |
| `watch.close_read_runs`, `watch.close_quiet_s` | `true`, `600` | The watcher closes a finished run's window once its owner marked the run-done row done and the window's text has not changed for `close_quiet_s`. Text decides, not the terminal's activity time, which an idle agent interface keeps fresh. |
| `watch.router_unreached_minutes`, `watch.router_unreached_tell` | `0`, `[]` | When mail waits for the Router and no mail has reached it for this many minutes, each listed thread gets one bus line, again every hour while it lasts. No mail reaches it through a menu or draft, a long turn, a usage limit, or a scrolled or missing window. The minutes start again once the Router reads its mail. `0` or an empty list turns it off. The notification under `bus.stuck_alert_s` stays as it is. |
| `watch.notify` | `true` | macOS notifications for blocked panes and finished runs. |
| `watch.loop_poll_s`, `watch.loop_full_s` | `1`, `120` | For `factory watch --loop`: how often to check `.bus_wake`, and how often to run a full pass (blockers, runs, disk). |
| `watch.loop_busy_retry_s`, `watch.loop_blocked_retry_s` | `5`, `30` | For `factory watch --loop`: how soon to re-check a busy pane, or a dialog/limit/scrolled/missing pane, that has waiting mail or board work. |
| `disk.path`, `disk.min_free_gb` | `/`, `20` | The sweep warns below this, and the watcher alerts the Router. |
| `disk.alert_cooldown_s`, `disk.recover_margin_gb` | `21600`, `5` | The watcher repeats a low-disk alert this often, and says "recovered" once free space is this far above the floor. |
| `reap.repos`, `reap.min_age_days` | `[]`, `7` | Repos `reap` checks (default: `ships.repo`); a branch with no pull request is kept until its last commit is this old. |
| `agents.<name>.start`, `.resume` | claude, codex, shell | Commands to start or resume a thread. Placeholders: `{name} {model} {effort} {session_id} {prompt_file} {charter_flag}`. |
| `agents.<name>.charter_flag` | claude: `--append-system-prompt-file {path}` | How the agent takes `charters/<name>.md` into its system prompt. `{charter_flag}` is empty when the thread has no charter or its agent has no flag. |
| `agents.<name>.live_cmd` | claude: `factory threads live-claude` | Prints the session ids a running process holds, one per line. `threads start` skips a thread whose session is listed. Empty: no check. |
| `threads.restart_brief_max_days` | `7` | A restart brief older than this is not sent; resumed threads are told to read their rows instead, and `threads start` says the brief needs rewriting. |
| `runs.efforts` | `["high", "xhigh"]` | Efforts a run may use; anything else is refused. |
| `runs.default_effort` | `high` | |
| `runs.strip_env` | `KEY\|TOKEN\|SECRET\|...` | Regex on variable names removed before a run starts. |
| `runs.review_names` | `review\|interrogate` | Runs whose name matches get the review bar. |
| `runs.review_bar` | `builtin` | The bar's file: `builtin` (the template in `skills/factory-runs/templates/`), a path, or empty for none. |
| `runs.refuse.programs`, `runs.refuse.message` | `[]`, `""` | Programs a run may not start. Each gets a stand-in, first on `PATH` (and again after zsh's startup files), that prints the message and exits 97. |
| `runs.first_rules` | `""` | Text put before every run's brief: rules that must hold from the run's first command, such as how to list processes. |
| `runs.codex_sessions` | `~/.codex/sessions` | Where Codex keeps its sessions. `factory runs --headless` reads the first line of each file here. |
| `runs.kinds.<kind>.cmd` | codex | Placeholders: `{model_flag} {model} {effort} {workdir} {task_dir} {prompt_file}`. |
| `runs.kinds.<kind>.trust_prompt` | `""` | Optional extended regex matched against a newly launched run pane; when set, `factory run` watches asynchronously in the background and presses Enter once if a first-seen folder trust prompt appears, returning immediately. |
| `roles.<role>.kind`, `.model`, `.effort`, `.use` | none | Your model preference for a job: `factory run <role> ...` starts that kind with that model and effort. `use` says what the role is for. No role is built in. |
| `ships.repo`, `ships.release_ref`, `ships.watch_days` | `.`, `origin/main`, `7` | For `ship check`. |
| `ships.ci_bases` | `["main"]` | For `ship ready` and `ship stack`: the base branches CI tests pull requests into. A pull request on any other base is blocked unless `ships.stacks` is true and it sits in an open stack on one of them. `[]` turns off the base-branch check and lets `ship stack` accept stacks on any base. |
| `ships.stacks` | `false` | For `ship ready`: accept a layer of an open stack on one of `ships.ci_bases`, and judge it against the stack's base (skipping only landed layers with `merged_at` set; a layer closed without merging blocks everything above it). Turns on `ship stack`. A branch on a branch without a stack, and a stack list that can't be read, still block. |
| `ships.pairs` | `[]` | For `ship ready`: each `{touch, need, line}` blocks a PR that changes `touch` paths and no `need` path, unless its body has a line starting with `line`. |
| `ships.agent_text_paths` | `[]` | For `ship ready`: regexes for the paths that hold text an agent reads (prompts, skills, guides). When a PR adds text there, `ship ready` prints the added lines (at most 40), warns on lines that look fitted to the tests, and blocks until the body has a line starting `Held-out prompts:` (and, when that or `Traces read:` says none, one starting `Held-out reader:`; when it names runs, one starting `Traces read:`), plus `Must not degrade:` and `After release:` lines, the second naming a way back. `[]` turns the check off. |
| `spec_review.ask_pattern` | `\bspec[ -]?approv` | For `factory sweep`: an owner's-list row whose title or ask matches is a spec ask, and stays on the list only with `Spec by: <family>` and `Cross-family review: <run name>` (or `<family>: <who>`) from another family. Empty turns the gate off. |
| `spec_review.families` | claude, codex, gemini | Family name to a regex of the words and run kinds that name it. |
| `spec_review.retired` | `[]` | Families that may neither write nor review a spec. |
| `ships.tool_description_files` | `[]` | Regexes for code files whose added `description` strings count as agent text too. |
| `ships.known_base_failures` | `{}` | For `ship ready`: `{check = [finding ids]}` for a check the base branch never runs (an image scan run on pull requests only). The check may fail when every finding in its result tables is listed. Delete an entry once the check passes. |
| `ships.ui_paths`, `ships.user_paths` | `[]`, `[]` | For `ship ready`: a PR that changes `ui_paths` needs a `walk_heading` section (default "Local stack walk") with at least one screenshot embedded from the code host. One that changes `user_paths` (other code whose output a user sees) needs a body line `User-visible: yes` (then the same section) or `User-visible: no - <why>`. Badges and local paths do not count as screenshots. Both empty turn the check off. |
| `ships.terms` | `[]` | For `ship ready`: `[{"pattern": regex, "say": "what to write instead"}]`. Added lines in `ui_paths` and `user_paths` files (tests excluded) that match print as a NOTE; it never blocks. Code comment lines are skipped; every line of a prose file (`.md`, `.mdx`, `.txt`, `.rst`, `.html`) is checked. For words a project has replaced with a standard term, such as "points" for a percentage. Empty turns it off. |
| `ships.description` | `{}` | For `ship ready`: `{words = 500, names = "<regex>", link = "<regex>"}`. Blocks a pull request whose description shows more than `words` words, uses one of your own names for work (`names`: batches, sessions, message numbers; the title counts too), or holds no `link` to an issue or spec (a line `Issue: none, <why>` will do). It reads the page as GitHub renders it: what is inside a closed fold (`<details>`) does not count, not even a link, and every other check still reads it. A link must be one a reader can click. Leave out a key to skip that part. |
| `ships.walk_lines` | `[]` | For `ship ready`: lines a `ui_paths` change's walk section must carry, each as `<label>: <what was tried and what happened>` (a dozen characters at least; `none - <why>` counts), for example `["Drill-downs", "Unlabelled marks"]`. Empty turns it off. |
| `ships.interface_paths`, `ships.call_heading` | `[]`, `"Real call proof"` | For `ship ready`: a PR that changes `interface_paths` (a server other programs call) needs a `call_heading` section (or the walk section) with the loopback endpoint it called and the calls in a code block or a table of three or more rows, or a line `Interface-visible: no - <why>`. `User-visible: no` does not cover it. |
| `ships.activity_paths`, `ships.activity_view` | `[]`, empty | For `ship ready`: paths whose steps users read in an activity view (an agent's log of what it did), and that view's name, or several names (a list, or comma-separated) when one runtime drives runs read in different views. A change there counts as a user-visible path, and its 'User-visible: no' must name one of the views. |
| `ships.own_screenshots` | `false` | For `ship ready`: block an embedded screenshot stored under another pull request's folder (`shots.dir/<N>/`). In a stack, each pull request shows what it changes against its own base; a `Screenshot reuse: <why>` body line accepts a deliberate reuse. |
| `ships.this_pr_proof` | `false` | For `ship ready`: block testing text that admits the evidence is not a passing run of this change: runs on a combined or sibling branch, "not this function", the outcome never scored, or "no re-run". |
| `ships.real_run` | `false` | For `ship ready` and `ship unasked`: require every pull request that changes production code (using `size.kind`, excluding `ships.local_paths`; tests, docs, generated files and migrations alone need none) to carry a `Real run: <where, on which real data>, <what was run>, <what came out>` line, refusing empty templates and self-exemptions (`none`, `not`, `n/a`, `pending`, `later`, `tbd`, `skipped`, `cleared by`). Prints the claim beside the title in `ship ready` and carries it beside the title on automatic merge asks so whoever decides on the merge judges whether the run supports the title; any exception is a person's decision in the review. |
| `ships.outside_read`, `ships.outside_read_readers`, `ships.builders` | `false`, `[]`, `{}` | For `ship ready`, `ship gate` and `ship unasked`: require a model from another family than the builder's (recorded in `ships.builders[PR]`, mapped via `[spec_review.families]`; never from the PR description, branch name, tracker row, ship row or bus) to read the exact diff and write answer text before each of the three `FINE` dispositions and a standalone `PASS`. `outside_read_readers` lists roles or run kinds to try in order (empty means all `[runs.kinds]`); the builder's own family and retired families are never picked. No body line waives it; a failed, incomplete or contradictory read says `not read`, never `pass`. A verdict is good for one head commit, its merge base, the title and the description; any push (a merge of the base too) or edit of the description needs a fresh read. Whether a pull request needs a read comes from the no-renames git diff, not the code host's file list. |
| `ships.flag_excuse` | `false` | For `ship ready`: block testing text that skips the walk because a flag is off locally, or that forces the flag on in a working copy and calls that proof. A change to `ships.local_paths` is exempt. |
| `ships.local_paths` | `[]` | Regular expressions for local development tooling that never ships to production. A pull request whose every file matches needs no spec or spec approval; `ship unasked --notify` says so in its notice. One file outside the list puts it back on the spec path. |
| `ships.ask_waits_for_spec` | `false` | The order of a merge ask and the spec approval, for a pull request that needs a spec. By default a thread sends the ask as soon as `ship ready` passes, with the spec link and its state beside it. When true, it waits for the approval first. `ship unasked --notify` puts the matching instruction in its notice to the Router (see `factory ship unasked` in the CLI reference for which pull requests it covers). |
| `ships.staging`, `ships.staging_since` | `true`, `""` | A merged ship owes a staging check (`ship staged ID --note ...`) before release; `check --rows` opens a row for its owner, a release without it prints RELEASED WITHOUT STAGING CHECK, and `ship release-check` exits 1. `staging_since` (UTC, e.g. `2026-01-01T00:00Z`) exempts ships merged earlier, for an existing tracker. |
| `ships.image_hosts` | GitHub | Regex for image URLs that count as screenshots. Empty means GitHub blob, raw and attachment URLs. |
| `ships.author`, `ships.handed_off` | `"@me"`, `{}` | For `ship unasked` and `ship stalled`: whose pull requests to sweep, and `{number = "why"}` for ones handed to someone else (a hand-off with no reason still counts). |
| `ships.open_unasked_after_hours` | `0` (off) | For `ship unasked`. The sweep covers pull requests the code host calls clean; it skips blocked, behind and unstable ones. Above 0, each clean, out-of-draft pull request that is off the owner's list stays open as a question until a merge ask or a `ship hold` decides it. A thread's ask is a bus message to the Router that begins `MERGE ASK`, `READY to merge`, `READY:` or `READY #N`. It is for the first pull request number after those words, and no other. `re #N` there names a bus message when an earlier message has that id and no open pull request of ours has that number. An ask this many hours old goes on the list by itself (tier 2) in the thread's words, if `ship ready` passes. It does not when a tracker row for the pull request exists, or an answered row names it by number or link. A `ship hold`, or a message from an asking thread or the Router that speaks of a hold beside its number, sets aside every ask before it: the hours count from the first ask after it. Asks sent before the first run with this setting on are listed, never opened. The Router gets the rest in one message, at once when one joins them and again after this many hours. |
| `ships.hold_days` | `3` | How long a `ship hold` lasts. A new head ends it sooner. |
| `ships.try_merge`, `ships.try_merge_command` | `false`, `""` | For `ship ready`, the merge gate and the scheduled sweep (`ship unasked`). The code host judged a clean pull request before its base moved. With `try_merge`, merge the head with today's base in a temporary worktree of `ships.repo` (remote: the one `release_ref` names, else `origin`). A conflict blocks. The command, if set, runs with `bash` in the merged tree. Compare with `HEAD^`, which is today's base. Exit 0 means it fits. Exit 1 blocks, so it must mean a real finding: wrap a tool so that its own crash gives another code. Anything else, or 900 s, means not checked and only prints a note. **The command runs code from the pull request.** It runs for any open, non-draft pull request number given to `ship ready`, forks included, and from the scheduled sweep. It gets your environment without the variables `runs.strip_env` matches, `GIT_DIR`, `GIT_WORK_TREE` and `GIT_INDEX_FILE`. The worktree shares the repository's `.git`, and your files stay readable. Set the command only where you trust every author. |
| `ships.required_checks_ran` | `false` | For `ship ready` on a pull request out of draft: block a required check (from the base branch's rulesets) that was skipped, cancelled or never started, and any cancelled check that no other run of it passed on this head. Turn it on only when every required check runs on every pull request. |
| `ships.stalled_ready_hours`, `ships.stalled_draft_hours`, `ships.parked_label` | `6`, `24`, `"parked"` | For `ship stalled`: hours without a commit before an out-of-draft pull request that is blocked (failing check, open thread or conflict), or a draft, counts as stalled; a pull request with the label is left out. |
| `shots.worktree`, `shots.branch`, `shots.dir`, `shots.slug` | `""`, `pr-screenshots`, `pr-shots`, from origin | For `factory shots`: the worktree of the images-only branch, the branch, the folder inside it, and the `owner/repo` the tags point at. |
| `ships.agent_text_recipes` | `false` | For `ship ready`: `true` blocks a sentence in agent text that says what to do when a given input is short, missing or failing. A body line `Task recipe cleared by:` naming someone who did not build it clears a false hit; as with the other body lines, nothing checks who wrote it. It matches wording only, needs `ships.agent_text_paths`, and cannot read a file whose diff the API leaves out. |
| `ships.agent_text_allow` | `[]` | All-caps words the all-caps-name warning ignores, besides its built-in list of common acronyms. |
| `preready.workflow`, `preready.job`, `preready.step_prefix` | `.github/workflows/ci.yml`, empty, empty | `pre-ready` runs every step of this job whose name starts with the prefix, read from the workflow file. Empty `job` means no CI steps. A step that uses a CI expression is skipped. |
| `preready.precommit` | `.pre-commit-config.yaml` | Its pre-push hooks that take no file names run too. A missing file means no hooks. |
| `preready.skip_entry_words` | `[]` | A hook whose command contains one of these words (a heavy build tool) is listed as SKIP. |
| `preready.extra` | `[]` | `[[preready.extra]]` entries `name`, `run`: more commands to run. |
| `preready.timeout_s` | `900` | A gate running longer than this fails. |
| `said.claude`, `said.codex` | `~/.claude/projects/*/*.jsonl`, `~/.codex/sessions/**/*.jsonl` | Transcript globs per harness. Codex sessions are kept only when interactive and not started by `factory run` (their first line names `<home>/runs`). |
| `said.index`, `said.hits` | `said/index.sqlite`, `10` | The search index (relative to the home) and the hits shown per phrase. |
| `said.not_owner` | `[]` | More line starts that mean a program or another agent typed the text. Always skipped: `<`, `[Request interrupted`, `This session is being continued`, `Caveat:`, `# AGENTS.md` and the bus nudge. |
| `memory.dir`, `memory.approvals` | empty | Where `decided` also searches. |
| `cost.transcripts` | `~/.claude/projects` | Claude Code's transcript folder. |
| `cost.prices.<family>` | empty | `input`, `output`, `cache_read`, `cache_write` per million tokens. |

## threads.tsv

Tab-separated: `name window agent model effort cwd session_id brief areas`.
Lines starting with `#` are comments. Only `name` and `window` are required.
`areas` is a comma-separated list for `factory bus send @area`. Names
must be unique; they are the bus name and the tracker owner name.

## Database tables

- `items`: one row per tracked thing. Columns as in the CLI fields list, plus `created_utc`, `updated_utc`.
- `events`: `n, item_id, at_utc, who, text`. Every change logs one.
- `messages`: `id, at_utc, sender, recipient, row_id, text, read_at`.
- `pauses`: `n, name, since_utc, stops, ends, by_utc, ended_utc`. An ended pause stays, with the time it ended.
- `ships`: `id, title, prs, after_release, watch, stage, merged_utc, released_utc, launched_utc, watch_until`.
- `ship_holds`: `pr, head, at_utc, why`, the latest `ship hold` per pull request.
- `ship_state`: `key, value`, when `ship unasked` first ran with its setting on and when it last told the Router.
