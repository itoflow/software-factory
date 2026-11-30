"""Reading and typing into tmux panes safely.

An agent pane can show a permission menu. Typed digits pick a menu option and
Enter confirms it, so a message typed into that pane can approve a command no
human saw. Every write to a pane goes through safe_send, which refuses when the
pane shows a menu, a dialog or a draft, or is scrolled back.

  factory pane-send TARGET TEXT     exit 2 = refused (menu), 3 = refused (scrolled), 1 = no pane
  factory pane-state TARGET         prints idle, busy, dialog, limit or unknown
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time

# A permission menu, confirm dialog or sign-in prompt. Covers Claude Code, Codex and Gemini CLIs.
DIALOG_RE = re.compile(
    # "Esc to cancel" is matched case-sensitively: some CLIs print a lowercase "esc to cancel" footer on every idle screen.
    r"(?-i:Enter to confirm|Esc to cancel)|Do you want to (?:proceed|make|allow|run)|Run this command\?"
    r"|Requesting permission|Allow (?:this|command|once)|Yes, allow|always allow|Approve\?"
    r"|Paste the authorization code|trust the contents|\(y/n\)"
    r"|^\s*(?:>|❯|›)\s*\d\.\s+(?:Yes|Allow|Approve)",
    re.IGNORECASE | re.MULTILINE,
)
LIMIT_RE = re.compile(r"hit your .*limit|out of (?:usage )?credits|usage limit reached|rate limit.*resets", re.IGNORECASE)
BUSY_RE = re.compile(
    r"esc to interrupt|ctrl\+c to interrupt|[⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏]"
    r"|^\s*(?:Thinking|Working|Generating)\b(?:\.\.\.|…|\s*\(\d)|^\s*[·✢✳✶✻✽]\s+\S+…",
    re.MULTILINE | re.IGNORECASE,
)
PROMPT_RE = re.compile(r"^\s*│?\s*(❯|›|>(?!>))(.*?)\s*│?\s*$")
# A bare ">" prompt counts only inside an agent's TUI, not a shell continuation line.
TUI_RE = re.compile(r"esc to cancel|shift\+tab|ctrl\+[a-z]|[╭╰│]", re.IGNORECASE)
EMPTY = {"", "type a message...", "type your message...", "ask anything...", "send a message..."}
ANSI_DIM_RE = re.compile(r"\x1b\[(?:[0-9;]*;)?2(?:;[0-9;]*)?m.*?(?=\x1b\[(?:0|22)?m|$)")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
TAIL = 15


class Refused(Exception):
    def __init__(self, message: str, code: int):
        super().__init__(message)
        self.message, self.code = message, code


def _tmux() -> str:
    return shutil.which("tmux") or "tmux"


def _env() -> dict:
    # Inside tmux, TMUX points at the caller's server; drop it so -t targets resolve the same way from cron.
    return {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")}


def capture(target: str, ansi: bool = False) -> str | None:
    args = [_tmux(), "capture-pane", "-p", "-t", target] + (["-e"] if ansi else [])
    r = subprocess.run(args, capture_output=True, text=True, env=_env(), timeout=10)
    return r.stdout if r.returncode == 0 else None


def in_copy_mode(target: str) -> bool | None:
    r = subprocess.run([_tmux(), "display-message", "-p", "-t", target, "#{pane_in_mode}"],
                       capture_output=True, text=True, env=_env(), timeout=10)
    return None if r.returncode else r.stdout.strip() == "1"


def type_line(target: str, text: str) -> None:
    subprocess.run([_tmux(), "send-keys", "-t", target, "-l", text], check=True, env=_env(), timeout=10)
    time.sleep(0.4)
    subprocess.run([_tmux(), "send-keys", "-t", target, "Enter"], check=True, env=_env(), timeout=10)


def _tail(text: str) -> tuple[list[str], list[str]]:
    raw = text.splitlines()
    plain = [ANSI_RE.sub("", ln) for ln in raw]
    while plain and not plain[-1].strip():
        plain.pop()
        raw.pop()
    return plain[-TAIL:], raw[-TAIL:]


def state(text: str | None) -> str:
    """Classify a captured pane: dialog, limit, busy, idle or unknown."""
    if not text:
        return "unknown"
    plain, raw = _tail(text)
    joined = "\n".join(plain)
    if DIALOG_RE.search(joined):
        return "dialog"
    if LIMIT_RE.search(joined):
        return "limit"
    if BUSY_RE.search(joined):
        return "busy"
    prompts = []
    for ln in raw:
        m = PROMPT_RE.match(ANSI_RE.sub("", ANSI_DIM_RE.sub("", ln)))
        if m:
            prompts.append((m.group(1), m.group(2).strip()))
    if prompts and prompts[-1][1].lower() in EMPTY and (prompts[-1][0] != ">" or TUI_RE.search(joined)):
        return "idle"
    return "unknown"


def safe_send(target: str, text: str, capture_fn=capture, mode_fn=in_copy_mode, type_fn=type_line) -> None:
    mode = mode_fn(target)
    if mode is None:
        raise Refused(f"cannot read pane {target}", 1)
    if mode:
        raise Refused(f"REFUSED: {target} is scrolled back (copy mode). Keys sent now would go to the scroll view.", 3)
    pane = capture_fn(target)
    if pane is None:
        raise Refused(f"cannot read pane {target}", 1)
    plain, _ = _tail(pane)
    if DIALOG_RE.search("\n".join(plain)):
        raise Refused(f"REFUSED: {target} shows a permission prompt or dialog. Send nothing: answering it is the owner's call.\n"
                      + "\n".join(plain[-8:]), 2)
    type_fn(target, text)


def main_send(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print("usage: factory pane-send TARGET TEXT", file=sys.stderr)
        return 2
    try:
        safe_send(argv[0], argv[1])
    except Refused as e:
        print(e.message, file=sys.stderr)
        return e.code
    print(f"sent to {argv[0]}")
    return 0


def main_state(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: factory pane-state TARGET", file=sys.stderr)
        return 2
    print(state(capture(argv[0], ansi=True)))
    return 0
