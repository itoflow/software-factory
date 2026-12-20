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
    the view before and after. One runtime often drives several kinds of run, each read in its own view (a chat's
    activity, a scheduled job's status and report): ships.activity_view may list them all, and naming any one counts.
  - With ships.flag_excuse on, testing text that skips the walk because a flag is off locally, or that forces the flag
    on in a working copy and calls that proof, blocks. A flag off on a local run is a gap in the local run to fix, not a
    reason to skip the walk. A change to ships.local_paths (the local run's own tooling) is exempt: that is the fix.
  - ships.walk_lines names lines a UI change's walk must carry, each answered with what was done on the screen and what happened ('none - <why>' when nothing of the kind is anywhere
    on the changed screens; a skipped check goes on the 'not walked' line).
    A screenshot cannot show a dead control: a redesign that passed many review rounds and screenshots still dropped
    its "Show all" buttons and left nameless chart boxes that did nothing on hover. Lines such as "Drill-downs" (every
    "Showing X of Y" or expander clicked, and what it opened) and "Unlabelled marks" (every chart mark without a label
    hovered, focused, clicked and tapped, and what it showed) make the walk use the screen, not only look at it.
  - With ships.this_pr_proof on, testing text that admits the evidence shows something was tested rather than this
    change passing blocks: runs on a combined or sibling branch, runs that used another change's helper ("not this
    function"), calls counted with the outcome never scored, results carried over with "no re-run", a path with "no
    real-model run" yet, runs that "did not reach" the changed path, or a walk on an older head ("ran before the last
    commits", later heads that "change no behaviour"). A walk on the top of a stack proves a pull request when it ran on
    that pull request's current head (or a stack top containing it), took its shipped path, and passed.
All lists empty and flag_excuse and this_pr_proof off: the check is off. This checks the shape of the evidence; it cannot prove the walk happened.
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
# Skipped work, not a finding: "did not respond" reports a dead control and passes; "did not hover" does not.
SKIPPED = re.compile(r"\bnot (?:walked|tried|tested|checked|clicked|hovered|opened|done)\b|\bskipped\b|\buntested\b|\bn/a\b"
                     r"|\bdid ?n[o']t (?:walk|try|test|check|click|hover|tap|open|focus)\b", re.IGNORECASE)
# The line says what was done on the screen, not only what it looks like.
ACTED = re.compile(r"\b(?:open|click|expand|tap|press|select|sort|switch|hover|focus|scroll|type|drag)\w*", re.IGNORECASE)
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


def walk_lines(body: str, cfg: dict) -> list[str]:
    """Each ships.walk_lines label as a line in the walk section, answered with at least a dozen characters."""
    sec = section(body, cfg.get("walk_heading") or "Local stack walk")
    if sec is None:
        return []          # walk() already asks for the section
    out = []
    for label in cfg.get("walk_lines") or []:
        # The answer sits on the label's own line: an empty label must not borrow the next line.
        line = re.compile(r"^[ \t]*[-*+]?[ \t]*\**[ \t]*" + re.escape(label) + r"[ \t]*(?::\**|\**[ \t]*:)[ \t]*(\S.{11,})$",
                          re.IGNORECASE | re.MULTILINE)
        m = line.search(sec)
        if not m:
            out.append(f"BLOCK: the walk needs a '{label}:' line saying what was tried on the screen and what happened, "
                       "or 'none - <why>'")
        elif m.group(1).lower().startswith("none"):
            continue       # none: nothing of the kind anywhere on the changed screens, old sections included
        elif SKIPPED.search(m.group(1)):
            out.append(f"BLOCK: '{label}:' says the check was skipped; do it, or put it on the 'not walked' line with the "
                       "blocker")
        elif not ACTED.search(m.group(1)):
            out.append(f"BLOCK: '{label}:' describes the screen but names nothing done on it: say what was clicked, opened, "
                       "hovered or tapped, and what happened")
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


# "the flag stays off locally", "could not turn on the flag", "no local flag binding"
FLAG_SKIP = re.compile(
    r"no (?:local )?flag (?:binding|provider|service)|flag (?:binding|provider|service) (?:is )?(?:not bound|unbound|missing)"
    r"|(?:can't|cannot|can not|could not|couldn't) (?:turn|switch|toggle) (?:on )?(?:the |this |a )?(?:\S+ )?flag"
    r"|flag (?:stays|stayed|is|was) off (?:locally|there|in local)", re.IGNORECASE)
# "made the flag check return true in my working copy", "forced the flag on locally"
FLAG_PATCH = re.compile(
    r"return(?:s|ed)? true in (?:my|the|our) (?:local )?working (?:copy|tree)"
    r"|(?:hot-?patch(?:ed)?|forc(?:e|ed|ing)|stub(?:bed)?|hard-?cod(?:e|ed)) [^.\n]{0,60}flag[^.\n]{0,60}(?:working copy|locally|local copy)"
    r"|(?:patch(?:ed)?|edit(?:ed)?) [^.\n]{0,40}flag (?:check|gate)[^.\n]{0,60}(?:never committed|working copy|restored)",
    re.IGNORECASE)


# Evidence that something was tested, not that this pull request's own change ran and passed: runs on another head,
# runs that used a sibling change's helper, calls counted with no verdict on the outcome, results carried over.
NOT_THIS = re.compile(
    r"(?:runs?|tests?|results?|evals?)(?: above)? (?:were|was|ran) (?:run )?on (?:the |a )?(?:combined|stacked|stack|other|"
    r"sibling|integration|parent) (?:head|branch|change|stack|pr|pull request)"
    r"|\bnot this (?:function|helper|tool|card|path|skill|hook|reader)\b"
    r"|(?:do|does|did) not show (?:an? |the )?(?:agent|user|run) (?:using|calling|taking) (?:this|it)"
    r"|(?:answer|output|outcome|result)s? quality (?:was |were |is )?(?:not|never) (?:scored|graded|judged|checked|measured)"
    r"|not (?:the )?(?:answer|output|outcome) quality"
    r"|\bno re-?runs?\b"
    r"|\bno (?:real[- ]model |real |agent |live )?runs? (?:yet|covers?|of its own|for (?:it|this))\b"
    r"|\bhas no (?:real[- ]model |real |agent |live )?run\b"
    r"|\b(?:later|newer|which|those|they) (?:\w+ ){0,3}(?:change|changes|changed) no behaviou?r"
    r"|\b(?:walk|runs?|tests?|checks?) ran before the (?:last|latest) (?:\w+ )?commits?"
    r"|\b(?:did not|didn't|never) reach(?:ed)? (?:it|the (?:new |changed |shipped )?\w+)"
    r"|\buntested in a (?:live|real) run", re.IGNORECASE)


def tested_not_proved(body: str, cfg: dict) -> list[str]:
    """With ships.this_pr_proof on: testing text that admits the evidence is not a passing run of this change."""
    if not cfg.get("this_pr_proof"):
        return []
    out = []
    for line in body.splitlines():
        m = NOT_THIS.search(line)
        if m:
            out.append(f"BLOCK: the testing text shows that something was tested, not that this change ran and passed "
                       f"(\"{m.group(0)}\"). Show a run on this pull request's head that takes the path it ships and met "
                       "its outcome bar, with the verdict")
    return list(dict.fromkeys(out))


def local_only(files: list[str], pats: list[str]) -> bool:
    """Every file is local development tooling that never ships to a production service (ships.local_paths). Such a
    change is low risk and easy to prove on a local run, so it skips the spec and its approval."""
    return bool(files) and bool(pats) and all(any(re.search(p, f) for p in pats) for f in files)


def flag_excuses(files: list[str], body: str, cfg: dict) -> list[str]:
    if not cfg.get("flag_excuse") or local_only(files, cfg.get("local_paths", [])):
        return []
    out = []
    for line in body.splitlines():
        if FLAG_SKIP.search(line):
            out.append("BLOCK: the testing text skips the walk because a flag is off locally: walk it with the flag on; "
                       "a flag the local run cannot turn on is a local-run gap to fix")
        elif FLAG_PATCH.search(line):
            out.append("BLOCK: the testing text forces a flag on in a working copy and calls that proof: it is not; list it "
                       "as a gap and get the local flag wiring fixed")
    return list(dict.fromkeys(out))


def borrowed(number: str, body: str, cfg: dict, shots_dir: str = "") -> list[str]:
    """With ships.own_screenshots on: an embedded image stored under another pull request's folder (shots.dir/<N>/).
    In a stack, each pull request's screenshots show what it changes against its own base, not the stack top's."""
    if not cfg.get("own_screenshots"):
        return []
    from . import agenttext, shots

    own = str(number).lstrip("#")
    root = shots.shots_dir(shots_dir)
    folder = re.compile(r"/" + re.escape(root) + r"/(\d+)/")
    urls = [m.group(1) or m.group(2) for m in EMBED.finditer(body)]
    other = sorted({m.group(1) for m in (folder.search(u) for u in urls) if m and m.group(1) != own}, key=int)
    reason = (agenttext.body_line(body, "screenshot reuse") or "").strip()
    if not other or len(reason) >= 10:
        return []
    return [f"BLOCK: screenshots taken for {', '.join('#' + n for n in other)} are this pull request's proof: show the "
            "component this pull request changes against its own base, or add 'Screenshot reuse: <why it shows this change>'"]
def check(files: list[str], body: str, cfg: dict) -> list[str]:
    return calls(files, body, cfg) + _screens(files, body, cfg) + flag_excuses(files, body, cfg) + tested_not_proved(body, cfg)


def _views(cfg: dict) -> list[str]:
    v = cfg.get("activity_view") or "activity view"
    return [x.strip() for x in (v.split(",") if isinstance(v, str) else v) if x.strip()]


def _screens(files: list[str], body: str, cfg: dict) -> list[str]:
    ui_pats = [re.compile(p) for p in cfg.get("ui_paths", [])]
    user_pats = [re.compile(p) for p in cfg.get("user_paths", []) + cfg.get("activity_paths", [])]
    act_pats = [re.compile(p) for p in cfg.get("activity_paths", [])]
    views = _views(cfg)
    view = " or ".join(views)
    ui = [f for f in files if any(p.search(f) for p in ui_pats)]
    if ui:
        return walk(body, len(ui), cfg) + walk_lines(body, cfg)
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
    reason = (no.group(1) if no else "").strip()
    if not re.match(r"^[-:–—,.]\s*\S.{4,}", reason):
        return ["BLOCK: 'User-visible: no' needs a reason ('User-visible: no - <why no user sees it>')"]
    if act and not any(v.lower() in reason.lower() for v in views):
        return [f"BLOCK: changes {len(act)} file(s) whose steps users read in the {view}: say 'User-visible: yes' with "
                f"before and after screenshots of that view, or name the view in the 'User-visible: no' reason"]
    return []
