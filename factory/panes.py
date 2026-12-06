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
# Each phrase counts only where a menu puts it: at the start of a line, after spaces, box or menu marks and an
# optional option number. Footer words may follow up to three other hints joined by " · ". So an agent's reply
# that quotes "Enter to confirm" inside a sentence is not a menu, while the same menu wrapped in a 40-column
# pane still is. Case matters: some CLIs print a lowercase "esc to cancel" footer on every idle screen.
LEAD = r"^[ \t\xa0│┃|▌▐>❯›•]*(?:\d+\.\s+)?"
HINTS = r"(?:[^\"'`“”‘’·\n]{0,40}·\s*){0,3}"
DIALOG_RE = re.compile(
    LEAD + HINTS + r"(?:Enter to (?:confirm|save)|Esc to cancel|Press enter to (?:confirm|continue))"
    r"|" + LEAD + r"[^\n\"'`“”]{0,60}\((?:Enter to confirm|Esc to cancel)\)\s*$"  # a title: "Select model (Esc to cancel)"
    r"|" + LEAD + r"(?:Do you want to (?:proceed|make|allow|run)|Would you like to (?:run|make|allow|proceed)"
    r"|Run this command\?|Requesting permission|Allow (?:this|command|once)|Yes,? (?:and )?(?:always )?allow"
    r"|Approve\?|Paste the authorization code|Do you trust (?:the contents|the files in this folder)|Trust this folder\?)"
    r"|[(\[](?:y/n|Y/n|y/N)[)\]]\s*:?\s*$"  # a yes/no question ends its line
    r"|^\s*[❯›●]\s*\d+\.\s"  # the cursor on any numbered option, wherever the cursor sits
    r"|^\s*>\s*\d+\.\s+(?:Yes|Allow|Approve)",
    re.MULTILINE,
)
# A usage-limit dialog is a line of its own that names when the limit resets ("You've hit your weekly limit ·
# resets 9am"). Matching the words anywhere held a pane as limited because a reply quoted them. "out of credits"
# is left out: a usage screen prints it on a normal page.
LIMIT_RE = re.compile(
    LEAD + r"(?:⎿\s*)?(?:You've hit your [A-Za-z0-9 -]{1,30}? limit|[A-Za-z0-9 -]{1,30}? limit reached)\s*[·∙•:,-]?\s*(?:it\s+)?resets?\b",
    re.MULTILINE | re.IGNORECASE,
)
BUSY_RE = re.compile(
    r"esc to interrupt|ctrl\+c to interrupt|[⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏]"
    r"|^\s*(?:Thinking|Working|Generating)\b(?:\.\.\.|…|\s*\(\d)|^\s*[·✢✳✶✻✽]\s+\S+…",
    re.MULTILINE | re.IGNORECASE,
)
PROMPT_RE = re.compile(r"^\s*│?\s*(❯|›|>(?!>))(.*?)\s*│?\s*$")
# A bare ">" prompt counts only inside an agent's TUI, not a shell continuation line.
TUI_RE = re.compile(r"esc to cancel|shift\+tab|ctrl\+[a-z]|[╭╰│]", re.IGNORECASE)
EMPTY = {"", "type a message...", "type your message...", "ask anything...", "send a message..."}
SGR_RE = re.compile(r"\x1b\[([0-9;]*)m")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
TAIL = 15


class Refused(Exception):
    def __init__(self, message: str, code: int):
        super().__init__(message)
        self.message, self.code = message, code


TMUX_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin")


def _tmux() -> str:
    # cron runs with a short PATH that often lacks the package manager's bin folder.
    found = shutil.which("tmux") or next((p for d in TMUX_DIRS if os.access(p := os.path.join(d, "tmux"), os.X_OK)), None)
    return found or "tmux"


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


def strip_dim(line: str) -> str:
    """Drop dim text (SGR 2): placeholder text in an input box, not something typed.

    A "2" counts as dim only as its own parameter. Inside a color code
    (38;2;r;g;b, 48;5;n) it is not, and reading it as dim hides real prompts.
    """
    out, dim, pos = [], False, 0
    for m in SGR_RE.finditer(line):
        if not dim:
            out.append(line[pos:m.start()])
        params = m.group(1).split(";") if m.group(1) else ["0"]
        i = 0
        while i < len(params):
            p = params[i]
            if p in ("38", "48", "58") and i + 1 < len(params) and params[i + 1] in ("2", "5"):
                i += 5 if params[i + 1] == "2" else 3
                continue
            if p == "2":
                dim = True
            elif p in ("", "0", "22"):
                dim = False
            i += 1
        pos = m.end()
    if not dim:
        out.append(line[pos:])
    return "".join(out)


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
        m = PROMPT_RE.match(ANSI_RE.sub("", strip_dim(ln)))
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
