"""Cross-model runs: a Codex (or other CLI) agent in its own visible tmux window.

  factory run KIND|ROLE NAME WORKDIR PROMPT_FILE [--effort high] [--model M] [--owner NAME]

A ROLE is a line in [roles] of the config (builder, cross-reviewer, a specialist
reviewer for maths or security...): it names the run kind, model and effort you
prefer for that job. --model and --effort still win over the role's.

The run gets a folder under <home>/runs/NAME with prompt.md, started and owner.
It is done when the agent writes last.md there; the prompt asks it to. The window
stays open so the owner can read it or type to the agent. The watcher opens a
tracker row for the run's owner when last.md lands, and writes a fallback
last.md when the window closes or sits unchanged without one.

Secret-looking environment variables are removed before the agent starts, so a
test traceback in the run cannot print one.
"""
from __future__ import annotations

import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from . import config as cfgmod
from . import panes, review_rounds
from .threads import _tmux, windows
from .timeutil import fmt_s, now

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")


def strip_env_prefix(pattern: str, environ: dict | None = None) -> str:
    env = os.environ if environ is None else environ
    rx = re.compile(pattern)
    names = sorted(k for k in env if rx.search(k))
    return "env " + " ".join(f"-u {shlex.quote(n)}" for n in names) + " " if names else ""


def _env_with_tmux_globals() -> dict:
    """The launcher's environment plus the tmux server's global one, which new windows inherit."""
    env = dict(os.environ)
    out = _tmux("show-environment", "-g", check=False).stdout
    for ln in out.splitlines():
        name = ln.lstrip("-").split("=", 1)[0]
        if name and not ln.startswith("-"):
            env.setdefault(name, "")
    return env


def refuse_prefix(cfg) -> str:
    """Environment that puts the refusing stand-ins first on PATH, or "" when runs.refuse lists no programs.

    A rule in the prompt ("don't start a local database") was not enough: a run started one anyway and
    leaked a shared machine resource. The stand-ins make the program fail fast with the configured message.
    Agent CLIs run each command in a login shell, which rebuilds PATH from the user's startup files, so PATH
    alone does not hold; ZDOTDIR points zsh at startup files that load the user's own and then put the
    stand-ins first again. Bash login shells are not covered.
    """
    if not cfg["runs"].get("refuse", {}).get("programs"):
        return ""
    d = cfg.path("runs", ".refuse")
    return f"FACTORY_USER_ZDOTDIR=\"${{ZDOTDIR:-$HOME}}\" ZDOTDIR={shlex.quote(str(d / 'zdotdir'))} PATH={shlex.quote(str(d / 'bin'))}:\"$PATH\" "


def write_refuse(cfg) -> None:
    """Write the stand-ins and the zsh startup files that refuse_prefix points at."""
    r = cfg["runs"].get("refuse", {})
    if not r.get("programs"):
        return
    d = cfg.path("runs", ".refuse")
    shutil.rmtree(d / "bin", ignore_errors=True)  # a program taken off the list must work again
    (d / "bin").mkdir(parents=True, exist_ok=True)
    (d / "zdotdir").mkdir(parents=True, exist_ok=True)
    msg = r.get("message") or "refused in factory runs (runs.refuse in factory.toml)"
    for prog in r["programs"]:
        if not re.match(r"^[A-Za-z0-9._-]+$", prog):
            raise ValueError(f"runs.refuse.programs: not a program name: {prog!r}")
        p = d / "bin" / prog
        p.write_text(f'#!/bin/sh\necho "${{0##*/}}: "{shlex.quote(msg)} >&2\nexit 97\n')
        p.chmod(0o755)
    first = f'export PATH={shlex.quote(str(d / "bin"))}:"$PATH"\n'
    # Load the user's own file from where zsh would have looked, then put the stand-ins first again.
    for name in (".zshenv", ".zprofile", ".zshrc", ".zlogin"):
        (d / "zdotdir" / name).write_text(f'[ -f "$FACTORY_USER_ZDOTDIR/{name}" ] && . "$FACTORY_USER_ZDOTDIR/{name}"\n' + first)


def build_command(cfg, kind: str, workdir: str, task_dir: Path, effort: str, model: str, environ=None) -> str:
    kinds = cfg["runs"]["kinds"]
    if kind not in kinds:
        raise ValueError(f"no [runs.kinds.{kind}] in the config; have: {', '.join(kinds)}")
    k = kinds[kind]
    q = shlex.quote
    model = model or k.get("model", "")
    model_flag = k.get("model_flag", "").format(model=q(model)) if model else ""
    cmd = k["cmd"].format(model_flag=model_flag, model=q(model), effort=q(effort), workdir=q(workdir),
                          task_dir=q(str(task_dir)), prompt_file=q(str(task_dir / "prompt.md")))
    return strip_env_prefix(cfg["runs"]["strip_env"], environ) + refuse_prefix(cfg) + cmd


BUILTIN_BAR = Path(__file__).resolve().parent.parent / "skills" / "factory-runs" / "templates" / "review-bar.md"


def prompt_text(cfg, name: str, body: str, bar: str, task_dir: Path, scope: str = "", bar_text: str | None = None) -> str:
    """The run's prompt: runs.first_rules first, then the brief, the review bar when it applies, a later review round's
    scope, and where to write the result. A rule that must hold from the first command goes in first_rules: a run acts on its first steps
    before it reads to the end of a long brief."""
    first = (cfg["runs"].get("first_rules") or "").strip()
    text = (first + "\n\n" if first else "") + body
    resolved_bar = review_bar(cfg, name, bar) if bar_text is None else bar_text
    for extra in (resolved_bar, scope):
        if extra:
            text = text.rstrip() + "\n\n" + extra.rstrip()
    return (text + f"\n\nWhen you finish, write your final report to {task_dir}/last.md, then stop and wait. "
            f"The {cfg['owner']['name']} may type to you in this window; those messages are instructions.\n")


def review_bar(cfg, name: str, mode: str = "auto") -> str:
    """The review bar text for this run, or "". mode: auto (by name), on, off."""
    src = cfg["runs"].get("review_bar", "builtin")
    if mode == "off" or not src:
        return ""
    if mode == "auto" and not re.search(cfg["runs"].get("review_names") or "$^", name):
        return ""
    path = BUILTIN_BAR if src == "builtin" else Path(os.path.expanduser(src))
    return path.read_text()


def accept_trust_prompt_bg(
    target: str,
    pattern: str,
    attempts: int = 6,
    interval_s: float = 2.0,
    tmux_bin: str | None = None,
) -> None:
    """Watch a new run pane in the background and press Enter once if a first-seen trust prompt appears.

    Runs detached with stdio redirected so `factory run` returns immediately instead of blocking the caller.
    """
    if not pattern:
        return
    tmux = tmux_bin or panes._tmux()
    script = (
        'i=0; while [ "$i" -lt "$4" ]; do '
        'sleep "$5"; '
        'if "$1" capture-pane -p -t "$2" 2>/dev/null | grep -Eq "$3"; then '
        '"$1" send-keys -t "$2" Enter; break; '
        'fi; i=$((i + 1)); done'
    )
    subprocess.Popen(
        ["/bin/sh", "-c", script, "accept-trust", tmux, target, pattern, str(attempts), str(interval_s)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        start_new_session=True,
        env=panes._env(),
    )


def launch(cfg, kind: str, name: str, workdir: str, prompt_file: str, effort: str | None = None,
           model: str = "", owner: str | None = None, bar: str = "auto", pr: str | None = None,
           triage_file: str | None = None, smell: str = "",
           extra_files: dict[str, str] | None = None) -> str:
    effort = effort or cfg["runs"]["default_effort"]
    if effort not in cfg["runs"]["efforts"]:
        raise ValueError(f"effort must be one of {', '.join(cfg['runs']['efforts'])}")
    if not NAME_RE.match(name):
        raise ValueError("name: lowercase letters, digits and dashes")
    workdir = os.path.abspath(os.path.expanduser(workdir))
    if not os.path.isdir(workdir):
        raise ValueError(f"no workdir {workdir}")
    task_dir = cfg.path("runs", name)
    if task_dir.exists():
        raise ValueError(f"run {name} already exists: {task_dir}")
    win = f"run-{name}"
    session = cfg.session
    live = windows(session)
    if live is None:
        _tmux("new-session", "-d", "-s", session, "-n", "home")
    elif win in live:
        raise ValueError(f"window {session}:{win} exists")
    brief = Path(prompt_file).read_text()
    triage = Path(triage_file).read_text() if triage_file else ""
    explicit_pr = bool(pr and pr.lstrip("#").isdigit())
    if bar == "auto" and explicit_pr:
        bar = "on"   # a pull request named on the command line makes this a review whatever its name
    bar_text = review_bar(cfg, name, bar)
    is_review = bar == "on" or explicit_pr or review_rounds.is_review(name, brief, cfg["runs"].get("review_names") or "$^")
    rounds = {"key": "", "round": 1, "text": ""}
    if is_review:   # decide review mode independently of whether bar text is appended (--pr none opts out)
        try:
            rounds = review_rounds.plan([str(cfg.path("runs"))], name, brief, pr, triage, smell)
        except review_rounds.Refused as e:
            raise ValueError(str(e)) from None
    task_dir.mkdir(parents=True)
    for fname, content in (extra_files or {}).items():
        (task_dir / fname).write_text(content, encoding="utf-8")
    (task_dir / "prompt.md").write_text(prompt_text(cfg, name, brief, bar, task_dir, rounds["text"], bar_text=bar_text))
    if rounds["key"]:
        review_rounds.record(str(task_dir), rounds["key"], rounds["round"], triage, smell, rounds["text"])
    else:
        (task_dir / "review_key").write_text("none\n")
    (task_dir / "started").write_text(fmt_s(now()) + "\n")
    (task_dir / "owner").write_text((owner or os.environ.get("FACTORY_WHO") or cfg["router"]["name"]) + "\n")
    (task_dir / "kind").write_text(kind + "\n")
    write_refuse(cfg)
    cmd = build_command(cfg, kind, workdir, task_dir, effort, model, environ=_env_with_tmux_globals())
    _tmux("new-window", "-d", "-t", f"{session}:", "-n", win, "-c", workdir, cmd)
    trust_prompt = cfg["runs"]["kinds"][kind].get("trust_prompt", "")
    if trust_prompt:
        accept_trust_prompt_bg(f"{session}:{win}", trust_prompt)
    return f"started {session}:{win} in {workdir} ({kind}, {effort}); done when {task_dir}/last.md exists"


def resolve_role(cfg, kind: str, model: str = "", effort: str | None = None) -> tuple[str, str, str | None]:
    """A role name from [roles] becomes its kind, model and effort; a run kind passes through unchanged."""
    role = cfg.get("roles", {}).get(kind)
    if role is None:
        return kind, model, effort
    if "kind" not in role:
        raise ValueError(f"[roles.{kind}] needs a kind (one of: {', '.join(cfg['runs']['kinds'])})")
    return role["kind"], model or role.get("model", ""), effort or role.get("effort")


def main(argv=None, cfg=None) -> int:
    cfg = cfg or cfgmod.load()
    p = argparse.ArgumentParser(prog="factory run", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("kind"); p.add_argument("name"); p.add_argument("workdir"); p.add_argument("prompt_file")
    p.add_argument("--effort"); p.add_argument("--model", default=""); p.add_argument("--owner")
    p.add_argument("--review-bar", choices=("auto", "on", "off"), default="auto",
                   help="add the review bar to the prompt (auto: when the name matches runs.review_names)")
    p.add_argument("--pr", help="the pull request a review run is about, when the brief does not name it; "
                                     "none: the review is not about one (a spec that mentions one)")
    p.add_argument("--triage", help="round 2 and later: the builder's triage of the last round, one line per finding "
                                    "starting REPRODUCED FIX or REJECTED LIMIT")
    p.add_argument("--smell", default="", help="round 3 and later, or a file flagged in several rounds: 'SMELL: <area>: "
                                               "architectural|ownership|local - <why>'")
    a = p.parse_args(argv)
    try:
        kind, model, effort = resolve_role(cfg, a.kind, a.model, a.effort)
        print(launch(cfg, kind, a.name, a.workdir, a.prompt_file, effort, model, a.owner, a.review_bar,
                     a.pr, a.triage, a.smell))
    except (ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0
