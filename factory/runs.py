"""Cross-model runs: a Codex (or other CLI) agent in its own visible tmux window.

  factory run KIND NAME WORKDIR PROMPT_FILE [--effort high] [--model M] [--owner NAME]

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
import sys
from pathlib import Path

from . import config as cfgmod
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
    return strip_env_prefix(cfg["runs"]["strip_env"], environ) + cmd


BUILTIN_BAR = Path(__file__).resolve().parent.parent / "skills" / "factory-runs" / "templates" / "review-bar.md"


def review_bar(cfg, name: str, mode: str = "auto") -> str:
    """The review bar text for this run, or "". mode: auto (by name), on, off."""
    src = cfg["runs"].get("review_bar", "builtin")
    if mode == "off" or not src:
        return ""
    if mode == "auto" and not re.search(cfg["runs"].get("review_names") or "$^", name):
        return ""
    path = BUILTIN_BAR if src == "builtin" else Path(os.path.expanduser(src))
    return path.read_text()


def launch(cfg, kind: str, name: str, workdir: str, prompt_file: str, effort: str | None = None,
           model: str = "", owner: str | None = None, bar: str = "auto") -> str:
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
    task_dir.mkdir(parents=True)
    body = Path(prompt_file).read_text()
    extra = review_bar(cfg, name, bar)
    if extra:
        body = body.rstrip() + "\n\n" + extra
    (task_dir / "prompt.md").write_text(
        body + f"\n\nWhen you finish, write your final report to {task_dir}/last.md, then stop and wait. "
        f"The {cfg['owner']['name']} may type to you in this window; those messages are instructions.\n")
    (task_dir / "started").write_text(fmt_s(now()) + "\n")
    (task_dir / "owner").write_text((owner or os.environ.get("FACTORY_WHO") or cfg["router"]["name"]) + "\n")
    (task_dir / "kind").write_text(kind + "\n")
    cmd = build_command(cfg, kind, workdir, task_dir, effort, model, environ=_env_with_tmux_globals())
    _tmux("new-window", "-d", "-t", f"{session}:", "-n", win, "-c", workdir, cmd)
    return f"started {session}:{win} in {workdir} ({kind}, {effort}); done when {task_dir}/last.md exists"


def main(argv=None, cfg=None) -> int:
    cfg = cfg or cfgmod.load()
    p = argparse.ArgumentParser(prog="factory run", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("kind"); p.add_argument("name"); p.add_argument("workdir"); p.add_argument("prompt_file")
    p.add_argument("--effort"); p.add_argument("--model", default=""); p.add_argument("--owner")
    p.add_argument("--review-bar", choices=("auto", "on", "off"), default="auto",
                   help="add the review bar to the prompt (auto: when the name matches runs.review_names)")
    a = p.parse_args(argv)
    try:
        print(launch(cfg, a.kind, a.name, a.workdir, a.prompt_file, a.effort, a.model, a.owner, a.review_bar))
    except (ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0
