"""One config file for every script.

Lookup order: `--config PATH`, then `$FACTORY_CONFIG`, then `$FACTORY_HOME/factory.toml`
(default home: `~/.factory`). A missing file means defaults. Paths in the file may use `~`.
Private data (tracker database, logs, run folders, threads.tsv) lives under `home`,
never in this repo.
"""
from __future__ import annotations

import copy
import os
import tomllib
from pathlib import Path

DEFAULTS: dict = {
    "home": "~/.factory",
    "owner": {
        # Label used in views and messages. Keep it a role, e.g. "owner".
        "name": "owner",
        # Second clock in the attention view, as minutes east of UTC (0 = UTC only).
        "utc_offset_minutes": 0,
    },
    "tmux": {"session": "factory"},
    "router": {"name": "router", "scan_stale_hours": 2, "keep_informed": {}},
    # ask_words: the attention view shows this many words of an ask, then "... detail: factory track show ID".
    "tracker": {"quiet_hours": 24, "stall_hours": 48, "default_next_hours": 24, "ask_words": 60},
    "bus": {
        "max_chars": 4000,
        "nudge_after_s": 120,
        "nudge_cooldown_s": 600,
        # Shorter cooldown once every previously nudged message was read and new mail arrived; set equal to nudge_cooldown_s to disable.
        "new_mail_cooldown_s": 15,
        # Threads whose nudge holds their short messages themselves; ["all"] for every thread. See factory/inline.py.
        "inline_mail": [],
        # Script lines to the Router that wait for 'factory sweep': [{from = "sender", starts = "text"}]. See factory/bus.py.
        "hold": [],
        "stuck_alert_s": 3600,
        "stuck_alert_cooldown_s": 21600,
        # Mailboxes that are not threads but are read (a script that polls its inbox, say).
        "extra_names": [],
    },
    # factory promise: a dated row past due gets one bus line a day to its owner.
    "promise": {"overdue_list_hours": 24},
    # factory pauses. enforce: the tracker refuses a parked row without a reason (waits_on) and a date ahead, at most
    # max_days away, and 'factory sweep' tells owners and the Router when a date passes.
    "pauses": {"enforce": False, "max_days": 31},
    # factory lanes: an objective whose owner has not reported on it for this long gets one bus line a day.
    "lanes": {"weekday_hours": 24, "weekend_hours": 48},
    # factory liveness: overnight watch scripts, [[watches]] with name, owner, log, match, until, quiet_min, done.
    "watches": [],
    # factory standing: work with no end date, [[standing]] with name, owner, what, days, command (prints the last result's day).
    "standing": [],
    # factory digest: hand new bus traffic (and new pull requests) to the Planner thread.
    "digest": {"planner": "planner", "min_messages": 3, "skip_senders": ["watch", "ship-check", "promise", "digest", "lanes", "liveness", "pauses", "standing"], "prs": False},
    # factory traces: agent runs over a waste threshold, added to the digest. See factory/traces.py.
    "traces": {"days": 7, "sources": [], "counters": {}, "spread": ["minutes", "tokens", "turns"], "shares": {}, "splits": {}, "cuts": []},
    "watch": {"dialog_after_s": 180, "dialog_realert_s": [900, 3600, 14400, 43200], "run_idle_s": 1200, "leave_scroll_after_s": 1800, "notify": True, "close_read_runs": True, "close_quiet_s": 600,
              "router_unreached_minutes": 0, "router_unreached_tell": [],
              "loop_poll_s": 1, "loop_full_s": 120, "loop_busy_retry_s": 5, "loop_blocked_retry_s": 30},
    "disk": {"path": "/", "min_free_gb": 20, "alert_cooldown_s": 21600, "recover_margin_gb": 5},
    # factory reap: worktrees with no open PR and no commits younger than this are candidates.
    "reap": {"repos": [], "min_age_days": 7},
    # How to start an agent in a thread window. {prompt_file} is the brief; it is
    # passed with "$(cat ...)" so long briefs survive tmux.
    "agents": {
        "claude": {
            "start": 'claude -n {name} --model {model} --effort {effort}{charter_flag} "$(cat {prompt_file})"',
            "resume": 'claude --resume {session_id} -n {name} --model {model} --effort {effort}{charter_flag} "$(cat {prompt_file})"',
            # A thread with charters/<name>.md gets it in its system prompt, which compaction never summarizes.
            "charter_flag": "--append-system-prompt-file {path}",
            # Prints the session ids a live process holds; 'threads start' never opens one of them twice.
            "live_cmd": "factory threads live-claude",
        },
        "codex": {
            "start": 'codex -m {model} -c model_reasoning_effort={effort} "$(cat {prompt_file})"',
            "resume": 'codex resume {session_id} "$(cat {prompt_file})"',
        },
        # For tests and the quickstart: a plain shell that prints the brief.
        "shell": {"start": 'cat {prompt_file}; exec "$SHELL"', "resume": 'exec "$SHELL"'},
    },
    # threads start: a restart brief older than this is not sent (its rules may be out of date); refresh it.
    "threads": {"restart_brief_max_days": 7},
    # Cross-model runs: one visible tmux window per run, done when last.md exists.
    "runs": {
        "efforts": ["high", "xhigh"],
        "default_effort": "high",
        # Environment variables whose names match this regex are removed before a run starts.
        "strip_env": "KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|DATABASE_URL|REDIS_URL",
        # Runs whose name matches this regex get the review bar added to their prompt.
        # review_bar: a file path, or "builtin" for skills/factory-runs/templates/review-bar.md, or "" for none.
        "review_names": "review|interrogate",
        "review_bar": "builtin",
        # Programs a run may not start (for example a local database server that leaks shared memory on a
        # shared machine). Each gets a stand-in, first on PATH, that prints the message and exits 97.
        "refuse": {"programs": [], "message": ""},
        # Text put before every run's brief, for rules that must hold from the first command (how to list
        # processes without printing other programs' arguments, say). Empty: nothing.
        "first_rules": "",
        # Where Codex keeps its sessions; 'factory runs --headless' reads their first lines.
        "codex_sessions": "~/.codex/sessions",
        "kinds": {
            "codex": {
                "model": "",
                "cmd": 'codex {model_flag} -c model_reasoning_effort={effort} -a never -C {workdir} --add-dir {task_dir} "$(cat {prompt_file})"',
                "model_flag": "-m {model}",
            },
        },
    },
    # pairs: [{touch = "regex", need = "regex", line = "Prefix:"}] for 'ship ready' (see ships.pair_blocks).
    # ci_bases: the base branches CI tests pull requests into; 'ship ready' blocks any other base. [] turns it off.
    # stacks: true lets a layer of an open stack on one of them through, judged against the stack's base, and turns on 'ship stack'.
    # agent_text_paths: regexes for the paths that hold text an agent reads (prompts, skills, guides). 'ship ready' then lists the
    #   added lines, warns on lines that look fitted to the tests, and blocks until the PR body has a 'Held-out prompts:' line.
    #   [] turns the check off.
    # size: {} turns it off. {subtraction = {prod, new_file, test, test_ratio, prod_and_test}, clearance = {prod, prod_and_test}}
    #   line limits for 'ship ready' (see size.py), and optional test_paths / generated_paths / migration_paths / docs_paths
    #   regexes that replace the defaults.
    # tool_description_files: regexes for code files whose added 'description' strings are agent text too.
    # agent_text_recipes: true blocks a sentence in agent text that says what to do when a given input is short or missing,
    #   until the PR body has a 'Task recipe cleared by:' line. Needs agent_text_paths. It matches wording only.
    # agent_text_allow: all-caps words the all-caps-name warning should ignore (it already skips common acronyms).
    # known_base_failures: {check name = [finding ids]} for a check the base branch never runs (an image scan that runs on
    #   pull requests only): 'ship ready' lets it fail when its findings are all listed. Delete an entry once it passes.
    # factory sweep: a spec-approval ask (ask_pattern; empty turns the gate off) stays on the owner's list only with a
    # review by another model family. families: name -> regex of the words (and run kinds) that name it.
    # Model roles (your preferences, none built in): role -> {kind, model, effort, use}. 'factory run ROLE ...' uses them.
    "roles": {},
    "spec_review": {"ask_pattern": r"\bspec[ -]?approv",
                    "families": {"claude": "claude|opus|sonnet|haiku", "codex": "codex|gpt[-.0-9a-z]*",
                                 "gemini": "gemini"},
                    "retired": []},
    "ships": {"repo": ".", "release_ref": "origin/main", "watch_days": 7, "pairs": [], "ci_bases": ["main"], "stacks": False,
              "agent_text_paths": [], "tool_description_files": [], "agent_text_recipes": False, "agent_text_allow": [], "known_base_failures": {},
              "ui_paths": [], "user_paths": [], "interface_paths": [], "activity_paths": [], "activity_view": "", "flag_excuse": False, "this_pr_proof": False, "real_run": False, "outside_read": False, "outside_read_readers": [], "builders": {}, "own_screenshots": False, "call_heading": "Real call proof", "local_paths": [], "ask_waits_for_spec": False, "size": {}, "description": {}, "staging": True, "staging_since": "", "image_hosts": "", "walk_heading": "Local stack walk", "walk_lines": [], "terms": [],
              "author": "@me", "handed_off": {},
              "open_unasked_after_hours": 0, "hold_days": 3, "try_merge": False, "try_merge_command": "", "required_checks_ran": False,
              "stalled_ready_hours": 6, "stalled_draft_hours": 24, "parked_label": "parked"},
    # factory shots: screenshots go to one branch that holds images only; tags point at the commit.
    "shots": {"worktree": "", "branch": "pr-screenshots", "dir": "pr-shots", "slug": ""},
    # factory pre-ready: the gates a draft pull request skips. Paths are relative to the worktree.
    #   job + step_prefix: run every step of that CI job whose name starts with the prefix (read from the workflow file).
    #   Both empty: no CI steps, only pre-push hooks and 'extra'.
    #   skip_entry_words: a pre-push hook whose command contains one of these words (a heavy build tool) is skipped.
    #   extra: [{name = "...", run = "..."}] more commands.
    "preready": {"workflow": ".github/workflows/ci.yml", "job": "", "step_prefix": "", "precommit": ".pre-commit-config.yaml",
                 "skip_entry_words": [], "extra": [], "timeout_s": 900},
    # factory said: search what the owner typed in agent session transcripts. Globs may use ~ and **.
    #   index: the search index, relative to the factory home. hits: shown per phrase.
    #   not_owner: more line starts that mean another program or agent typed the text (the bus nudge and the usual
    #   injected starts are always skipped).
    "said": {"claude": "~/.claude/projects/*/*.jsonl", "codex": "~/.codex/sessions/**/*.jsonl",
             "index": "said/index.sqlite", "hits": 10, "not_owner": []},
    "memory": {"dir": "", "approvals": ""},
    # Price per million tokens, per model family. Empty means the cost sweep shows tokens only.
    "cost": {"prices": {}, "transcripts": "~/.claude/projects"},
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


class Config(dict):
    @property
    def home(self) -> Path:
        return Path(os.path.expanduser(self["home"]))

    def path(self, *parts: str) -> Path:
        return self.home.joinpath(*parts)

    @property
    def db(self) -> Path:
        return Path(os.environ.get("FACTORY_DB") or self.path("tracker.sqlite"))

    @property
    def threads_file(self) -> Path:
        return self.path("threads.tsv")

    @property
    def session(self) -> str:
        return os.environ.get("FACTORY_SESSION") or self["tmux"]["session"]


def load(path: str | None = None) -> Config:
    home = os.environ.get("FACTORY_HOME")
    cfg_path = path or os.environ.get("FACTORY_CONFIG")
    if not cfg_path:
        base = home or DEFAULTS["home"]
        cfg_path = os.path.join(os.path.expanduser(base), "factory.toml")
    data: dict = {}
    p = Path(os.path.expanduser(cfg_path))
    if p.exists():
        with p.open("rb") as fh:
            data = tomllib.load(fh)
    cfg = Config(_merge(DEFAULTS, data))
    if home:
        cfg["home"] = home
    return cfg
