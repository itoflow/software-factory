"""Reading and typing into tmux panes safely.

An agent pane can show a permission menu. Typed digits pick a menu option and
Enter confirms it, so a message typed into that pane can approve a command no
human saw. Every write to a pane goes through safe_send, which refuses when the
pane shows a menu, a dialog or a draft, or is scrolled back.

  factory pane-send TARGET TEXT     exit 2 = refused (menu), 3 = refused (scrolled), 1 = no pane, 5 = typed, not sent
  factory pane-state TARGET         prints idle, busy, dialog, limit or unknown
"""
from __future__ import annotations

import hashlib
import os
import re
import shlex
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
FORM_TITLE = r"MCP server [“\"][^”\"\n]{1,60}[”\"] requests your input"   # a tool server's question form
# The footer of a list of conversations some agents open beside the chat. While it is open letters are commands: a
# typed line is lost up to the first letter that starts a new conversation, and the rest becomes its first message.
# The hint ends at the line's end, a middle dot or a box border: a sentence that goes on is not the footer.
CONVERSATION_LIST = HINTS + r"\? all keys(?=[^\S\n]*(?:$|[·│┃|▌▐]))"
# An agent program's own rating question. It takes the place of the input box, so a typed line would be an answer. The whole
# question must end the screen, with at most the hint line below it: the same words over an input box or another menu are old text.
SURVEY = (r"How(?:'s|’s)\s+the\s+CLI\s+experience\s+so\s+far\?\s+Help\s+us\s+improve:\s+\[1\]\s+Good\s+\[2\]\s+Fine\s+\[3\]\s+Bad\s+\[0\]\s+Skip"
          r"(?=\s*(?:\n\s*(?:\? for shortcuts|esc to cancel)[^\n]*)?\Z)")
DIALOG_RE = re.compile(
    LEAD + HINTS + r"(?:Enter to (?:confirm|save)|enter Confirm|Esc to cancel|Press enter to (?:confirm|continue))"
    r"|" + LEAD + r"[^\n\"'`“”]{0,60}\((?:Enter to confirm|Esc to cancel)\)\s*$"  # a title: "Select model (Esc to cancel)"
    r"|" + LEAD + FORM_TITLE + r"\s*$"
    r"|" + LEAD + HINTS + r"esc to answer later\s*$"
    r"|" + LEAD + SURVEY +
    r"|" + LEAD + CONVERSATION_LIST +
    r"|" + LEAD + r"(?:Do you want to (?:proceed|make|allow|run)|Would you like to (?:run|make|allow|proceed)"
    r"|Run this command\?|Requesting permission|Allow (?:this|command|once)|Yes,? (?:and )?(?:always )?allow"
    r"|Approve\?|Paste the authorization code|Do you trust (?:the contents|the files in this folder)|Trust this folder\?"
    r"|Is this a project you created or one you trust\?|Yes, I trust this folder|Allow execution of:|Apply this change\?"
    r"|Do you want to (?:create|overwrite|delete) \S*[./]\S*\?)"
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
BOX_RULE_RE = re.compile(r"^\s*─{10,}(?:.*─)?\s*$")   # an input box's top and bottom line; some write the session's name into it
HELD_WAITS = (1, 2, 4)   # seconds before each look at whether our line was sent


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
    return None if r.returncode else r.stdout.strip() != "0"   # any tmux mode, and modes can stack: 2, 3


def leave_stale_scroll(target: str, idle_s: float, now: float | None = None) -> bool:
    """Return a scrolled pane to its live view once no attached terminal showing it was touched for idle_s.

    A person who scrolls back and walks away leaves the pane refusing every message. Only a plain scroll is left: a
    tmux picker opened on the pane stays. This sends no key; the caller still goes through safe_send, which looks again.
    """
    def ask(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run([_tmux(), *args], capture_output=True, text=True, env=_env(), timeout=10)

    pane = ask("display-message", "-p", "-t", target, "#{window_id} #{pane_in_mode} #{pane_mode}")
    clients = ask("list-clients", "-F", "#{window_id} #{client_activity}")
    if pane.returncode or clients.returncode or pane.stdout.split()[1:] != ["1", "copy-mode"]:
        return False
    window = pane.stdout.split()[0]
    now = time.time() if now is None else now
    touched = [int(at) for wid, at in (ln.split() for ln in clients.stdout.splitlines()) if wid == window]
    if any(now - at < idle_s for at in touched):
        return False
    # tmux checks the mode again as it acts, so a picker opened a moment ago stays.
    ask("if-shell", "-F", "-t", target, "#{==:#{pane_mode},copy-mode}", f"copy-mode -q -t {shlex.quote(target)}")
    return in_copy_mode(target) is False


def type_line(target: str, text: str) -> bool:
    """Type one line and send it. True when the box was seen without it, False when that cannot be told."""
    subprocess.run([_tmux(), "send-keys", "-t", target, "-l", text], check=True, env=_env(), timeout=10)
    time.sleep(0.4)
    enter = lambda: subprocess.run([_tmux(), "send-keys", "-t", target, "Enter"], check=True, env=_env(), timeout=10)
    enter()
    # Some agents take an Enter that arrives with the text as part of a paste, so on a busy machine the line stays in the box.
    for wait in HELD_WAITS:
        time.sleep(wait)
        if not (held := holds_only(capture(target), text)):
            return held is False
        enter()
    time.sleep(1)
    if held := holds_only(capture(target), text):
        raise Refused(f"{target} still holds the line unsent", 5)
    return held is False


def holds_only(screen: str | None, text: str) -> bool | None:
    """The input box holds this text and nothing else, so our own Enter did not send it. Every letter must be the same: a
    draft, a menu or a longer text is a no. Spaces and line breaks do not count, because the box wraps the line itself.
    None when it cannot be told: the screen ends in no box drawn between two rules, or someone wrote more beside our text."""
    lines = [ANSI_RE.sub("", ln) for ln in (screen or "").rstrip().splitlines()]
    rules = [i for i, ln in enumerate(lines) if BOX_RULE_RE.match(ln)]
    if len(rules) < 2 or len(lines) - rules[-1] > 6:
        return None
    box = lines[rules[-2] + 1:rules[-1]]

    def bare(s: str) -> str:
        return re.sub(r"\s+", "", s)
    typed = bare("".join(box))[1:] if box and PROMPT_RE.match(box[0]) else ""
    if not bare(text) or bare(text) not in typed:
        return False
    return True if typed == bare(text) else None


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


def _tail(text: str, n: int = TAIL) -> tuple[list[str], list[str]]:
    raw = text.splitlines()
    plain = [ANSI_RE.sub("", ln) for ln in raw]
    while plain and not plain[-1].strip():
        plain.pop()
        raw.pop()
    return plain[-n:], raw[-n:]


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
    return "idle" if empty_box(text) else "unknown"


def empty_box(text: str) -> bool:
    """The input box, the last prompt line on the screen, holds no typed text."""
    plain, raw = _tail(text)
    prompts = [m for ln in raw if (m := PROMPT_RE.match(ANSI_RE.sub("", strip_dim(ln))))]
    return bool(prompts) and prompts[-1].group(2).strip().lower() in EMPTY and (
        prompts[-1].group(1) != ">" or bool(TUI_RE.search("\n".join(plain))))


# What a dialog asks, by the fixed words of its question, which may wrap at any word. The bottom-most one names the
# kind. Alerts carry the kind and the fixed title of a picker, never other text from the screen: a request holds
# commands, queries, paths and file contents.
WRAP = r"[\s│┃|▌▐]+"
KINDS = tuple((kind, re.compile(LEAD + "(?:" + rx.replace(" ", WRAP) + ")", re.MULTILINE)) for kind, rx in (
    ("folder trust", r"Do you trust|Trust this folder\?|Is this a project you created"),
    ("file access", r"Do you want to (?:make this edit|create|overwrite|delete)|Would you like to make the following edits|Apply this change\?"),
    ("picker", r"(Select (?:model|reasoning effort))\s*(?:\(Esc to cancel\))?\s*$"),
    ("tool permission", r"Do you want to (?:proceed|make|allow|run)|Would you like to (?:run|make|allow|proceed)|Run this command\?"
                        r"|Requesting permission|Allow execution of:|Allow (?:this|command|once)|Approve\?"),
    ("question form", FORM_TITLE),
    ("rating survey", SURVEY),
    ("conversation list", CONVERSATION_LIST),
    ("sign-in", r"Paste the authorization code"),
    ("confirmation", r".{0,80}[(\[](?:y/n|Y/n|y/N)[)\]]\s*:?\s*$"),
))
OPTION_RE = re.compile(r"^\s*[❯›●>]?\s*\d+\.\s")
BLOCK_CHARS = 120


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" \t│┃|❯›●>"))


def dialog(text: str | None) -> tuple[str, str, str]:
    """(kind, title, fingerprint) of the bottom-most dialog in a capture.

    The block is its question line down to its last control line (an option or a footer) and the lines that wrap
    from it. The fingerprint hashes the first BLOCK_CHARS letters and digits of the block, so another pane width, a
    redraw, a moved cursor, output above it, an older dialog scrolling off or a status bar below it leave it alone, and
    another question or other options change it. Only the hash is kept.
    """
    plain, _ = _tail(text or "", 40)
    joined = "\n".join(plain)
    hits = [(m.start(), kind, m) for kind, rx in KINDS for m in rx.finditer(joined)]
    if hits:
        at, kind, m = max(hits, key=lambda h: h[0])
        start, title = joined.count("\n", 0, at), " ".join(re.findall(r"[A-Za-z]+", m.group(1))) if m.groups() else ""
    else:   # no question we know: start at the last footer, or at the last option
        marks = [i for i, ln in enumerate(plain) if DIALOG_RE.search(ln)]
        kind, title, start = "other", "", ([i for i in marks if not OPTION_RE.match(plain[i])] or marks or [0])[-1]
    end = max((i for i in range(start, len(plain)) if DIALOG_RE.search(plain[i]) or OPTION_RE.match(plain[i])), default=start)
    if hits:   # a question that wraps over several lines is one block at any width
        end = max(end, start + m.group(0).count("\n"))
    while end + 1 < len(plain) and plain[end + 1].strip() and _indent(plain[end + 1]) > _indent(plain[end]):
        end += 1
    block = re.sub(r"[^a-z0-9]", "", "".join(plain[start:end + 1]).lower())[:BLOCK_CHARS]
    return kind, title, hashlib.sha1(block.encode()).hexdigest()[:12]


def safe_send(target: str, text: str, capture_fn=capture, mode_fn=in_copy_mode, type_fn=type_line) -> bool | None:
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
    return type_fn(target, text)


def main_send(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print("usage: factory pane-send TARGET TEXT", file=sys.stderr)
        return 2
    try:
        seen = safe_send(argv[0], argv[1])
    except Refused as e:
        print(e.message, file=sys.stderr)
        return e.code
    print(f"sent to {argv[0]}" if seen else f"typed into {argv[0]}; could not see that it was sent, so look")
    return 0


def main_state(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: factory pane-state TARGET", file=sys.stderr)
        return 2
    print(state(capture(argv[0], ansi=True)))
    return 0
