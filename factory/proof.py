"""Proof that a change was used by hand: the 'Local stack walk' section of a pull request body.

Screenshots of the local run quietly stopped appearing in pull requests, and the check still passed: it counted any
image, so a review badge appended to the body passed as a screenshot, and so did a link to a file on the agent's own
disk. Only an image embedded from the code host counts here (ships.image_hosts), and a local path is named so the
builder can upload it ('factory shots').

  - A change to ships.ui_paths needs the walk section with at least one such screenshot.
  - A change to ships.user_paths (other code whose output a user sees: an API that renders in a dialog, chat cards)
    needs a body line 'User-visible: yes' (then the walk applies) or 'User-visible: no - <why>'.
  - A change to ships.interface_paths (a server other programs call: a tool server, a public API) needs a section
    (ships.call_heading, default "Real call proof") showing real calls to a local run: the endpoint on a loopback
    address and the calls in a code block or a table. Or a line 'Interface-visible: no - <why no caller sees a change>'.
    'User-visible: no' does not cover it: a caller is a user, and a capability behind a flag that is off still needs a
    run with the flag on. Unit tests alone do not count.
  - A change to ships.activity_paths (code whose steps users read in an activity view, such as a log of what an agent
    did: ships.activity_view names it) counts as a user_paths change, and its 'User-visible: no' must name that view
    and say why it does not show the change. An agent fix whose failure the activity view showed is user-visible: show
    the view before and after.
All lists empty: the check is off. This checks the shape of the evidence; it cannot prove the walk happened.
"""
from __future__ import annotations

import re

# ![alt](url) or <img src="url">
EMBED = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)|<img\b[^>]*?\bsrc\s*=\s*[\"']?([^\"'\s>]+)", re.IGNORECASE)
GITHUB = (r"^https://(?:github\.com/[\w.-]+/[\w.-]+/(?:blob|raw)/[0-9a-f]{7,40}/\S+\.(?:png|jpe?g|webp|gif)(?:\?raw=true)?"
          r"|github\.com/user-attachments/assets/[\w-]+|(?:private-user-images|raw)\.githubusercontent\.com/\S+)$")
NO_LINE = re.compile(r"^\s*\**\s*user-visible\s*:?\**\s*:?\s*no\b(.*)$", re.IGNORECASE | re.MULTILINE)
VISIBLE = re.compile(r"^\s*\**\s*user-visible\s*:?\**\s*:?\s*(yes|no)\b", re.IGNORECASE | re.MULTILINE)
IFACE_NO = re.compile(r"^\s*\**\s*interface-visible\s*:?\**\s*:?\s*no\b\s*[-:–—,.]\s*\S.{8,}", re.IGNORECASE | re.MULTILINE)
LOOPBACK = re.compile(r"\b(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?", re.IGNORECASE)
FENCE = re.compile(r"^\s*(?:```|~~~)", re.MULTILINE)
ROW = re.compile(r"^\s*\|(.+)\|\s*$", re.MULTILINE)
NEXT = re.compile(r"^\s*(?:#{1,6}\s+\S|\*\*[^*\n]+\*\*\s*$)", re.MULTILINE)


def images(text: str, hosts: str = GITHUB) -> tuple[int, list[str]]:
    """(screenshots embedded from the code host, image targets on a local path). Other https images count for nothing."""
    ok, local = 0, []
    host = re.compile(hosts, re.IGNORECASE)
    for m in EMBED.finditer(text):
        url = m.group(1) or m.group(2)
        if host.match(url):
            ok += 1
        elif not url.startswith(("https://", "http://")):
            local.append(url)
    return ok, local


def section(body: str, title: str) -> str | None:
    m = re.compile(r"^\s*(?:#{1,6}\s*|\*\*)\s*" + re.escape(title) + r"\b", re.IGNORECASE | re.MULTILINE).search(body)
    if not m:
        return None
    rest = body[m.end():]
    nxt = NEXT.search(rest, rest.find("\n") + 1 if "\n" in rest else len(rest))
    return rest[: nxt.start()] if nxt else rest


def walk(body: str, n: int, cfg: dict) -> list[str]:
    title = cfg.get("walk_heading") or "Local stack walk"
    sec = section(body, title)
    if sec is None:
        return [f"BLOCK: changes {n} user-visible file(s) and the body has no '{title}' section with screenshots"]
    ok, local = images(sec, cfg.get("image_hosts") or GITHUB)
    out = []
    if local:
        out.append(f"BLOCK: '{title}' links {len(local)} screenshot(s) to a local path ({local[0]}) nobody can open on the "
                   "code host; upload them with 'factory shots PR IMAGE...' and paste the tags it prints")
    if not ok:
        out.append(f"BLOCK: '{title}' has no screenshots embedded from the code host (badges and local paths do not count)")
    return out


def calls(files: list[str], body: str, cfg: dict) -> list[str]:
    pats = [re.compile(p) for p in cfg.get("interface_paths", [])]
    hit = [f for f in files if any(p.search(f) for p in pats)]
    if not hit or IFACE_NO.search(body):
        return []
    title = cfg.get("call_heading") or "Real call proof"
    for t in (title, cfg.get("walk_heading") or "Local stack walk"):
        sec = section(body, t)
        if sec is not None and LOOPBACK.search(sec) and (FENCE.search(sec) or len(ROW.findall(sec)) >= 3):
            return []
    return [f"BLOCK: changes {len(hit)} interface file(s) and the body has no '{title}' section with real calls to a local "
            "run (the loopback endpoint, and the calls in a code block or table); or say 'Interface-visible: no - <why>'. "
            "Unit tests and a flag that is off do not count"]


def check(files: list[str], body: str, cfg: dict) -> list[str]:
    return calls(files, body, cfg) + _screens(files, body, cfg)


def _screens(files: list[str], body: str, cfg: dict) -> list[str]:
    ui_pats = [re.compile(p) for p in cfg.get("ui_paths", [])]
    user_pats = [re.compile(p) for p in cfg.get("user_paths", []) + cfg.get("activity_paths", [])]
    act_pats = [re.compile(p) for p in cfg.get("activity_paths", [])]
    view = cfg.get("activity_view") or "activity view"
    ui = [f for f in files if any(p.search(f) for p in ui_pats)]
    if ui:
        return walk(body, len(ui), cfg)
    user = [f for f in files if any(p.search(f) for p in user_pats)]
    if not user:
        return []
    said = VISIBLE.search(body)
    if not said:
        return [f"BLOCK: changes {len(user)} file(s) whose output a user may see: add a body line 'User-visible: yes' "
                "(then a walk with screenshots) or 'User-visible: no - <why no user sees it>'"]
    if said.group(1).lower() == "yes":
        return walk(body, len(user), cfg)
    act = [f for f in files if any(p.search(f) for p in act_pats)]
    no = NO_LINE.search(body)
    if act and view.lower() not in (no.group(1) if no else "").lower():
        return [f"BLOCK: changes {len(act)} file(s) whose steps users read in the {view}: say 'User-visible: yes' with "
                f"before and after {view} screenshots, or name the {view} in the 'User-visible: no' reason"]
    return []
