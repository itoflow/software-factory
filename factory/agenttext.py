"""The agent-text check inside 'factory ship ready': text an agent reads must work for any prompt, not only the test's.

Agents that tune a prompt or skill until a test passes tend to hard-code its phrases: a quoted user request,
a list of "if the user says" cases, the test's names, its numbers. The text then passes the test and fails
on every other prompt. For a pull request that adds agent text (paths in ships.agent_text_paths, plus added
'description' strings in ships.tool_description_files), this:

  1. prints the added lines (at most 40), so whoever runs 'ship ready' reads them;
  2. WARNs on lines that look fitted to the test: a quoted user phrase (double quotes only: an apostrophe is
     not a quote), an "if the user says" list, an all-caps name outside the allow list, and a
     number that also appears in the pull request's added test lines;
  3. BLOCKs unless the body has a line starting 'Held-out prompts:' that names runs on prompts the builder did
     not tune against, and who wrote them. When that line says none or not run, it BLOCKs unless another line
     starts 'Held-out reader:' and names a reader who did not build the change;
  4. with ships.agent_text_recipes on, BLOCKs a sentence that says what to do when a given input is short, missing or
     failing. That is often the answer for one kind of task, which the agent should work out from a general rule. A
     line starting 'Task recipe cleared by:' that names a reader who did not build it clears a false hit.

The warnings are heuristics: they point a reader at lines and do not judge them. A crash blocks (see ships.py).
Input is the list of changed files as the GitHub files API returns them (filename, status, additions, patch).
"""
from __future__ import annotations

import re

CAP = 40
TEST_FILE = re.compile(r"(\.test\.|\.spec\.|_test\.|/tests?/|^tests?/|test_[^/]*\.py$|fixtures?/)")
COMMON = set("""API APIS JSON PR PRS ID IDS UI UX LLM MCP CSV PDF OK SQL URL URLS UTC ISO HTML HTTP HTTPS TODO NOTE
NOT AND OR IF THE DO NO YES MUST NEVER ALWAYS ONLY TOOL TOOLS ALL ANY ONE NEW SDK DSL MD TS PY CPU GPU RAM DB AI ML EU US UK
SKILL CLI YAML TOML""".split())
QUOTE = r"[\"“]([^\"”]{3,80})[\"”]"  # double quotes only: apostrophes (the user's) are not quotes
NUMBER = r"(?<![\w.])\d+(?:\.\d+)?(?![\w])"


def added(patch: str | None) -> list[str]:
    return [ln[1:] for ln in (patch or "").splitlines() if ln.startswith("+") and not ln.startswith("+++")]


def description_lines(patch: str | None) -> list[str]:
    """Added 'description' lines in code, with the string lines that continue them."""
    out, taking = [], False
    for ln in added(patch):
        s = ln.strip()
        if re.search(r"\bdescription\b\s*[:=]", s):
            out.append(s)
            taking = len(s.split(":", 1)[-1].strip()) < 3 or s.endswith(("+", "(", "["))
        elif taking and re.match(r"^[\"'`+]", s):
            out.append(s)
            taking = not s.endswith((",", ");", ")"))
        else:
            taking = False
    return out


def warnings(line: str, test_numbers: set[str], allow: set[str]) -> list[str]:
    w = []
    m = re.match(r"""^\s*(?:\w+\s*:\s*)?["'`](.*?)["'`]?\s*[,+)]*;?\s*$""", line)
    if m:  # a tool description is one string literal: look inside it, not at its own quotes
        line = m.group(1)
    if re.search(r"\b(says?|asks?|writes?|types?|mentions?|like|such as|e\.g\.,?)\s*:?\s*" + QUOTE, line, re.I):
        w.append("quoted user phrase")
    if re.search(r"\b(if|when) (the )?user (says|asks|writes|types|mentions)\b\s*:?\s*[\"“']|phrases? (like|such as)|\b(words|terms) like\b", line, re.I):
        w.append("'if the user says' list")
    ticks = {t for t in re.findall(r"(?<![A-Za-z0-9_./-])\$?[A-Z]{2,5}(?:\.[A-Z]{1,2})?(?![A-Za-z0-9_])", line) if t.lstrip("$") not in allow}
    if ticks:
        w.append("all-caps name " + ",".join(sorted(ticks)[:4]))
    nums = sorted({x for x in re.findall(NUMBER, line) if len(x.replace(".", "")) >= 2} & test_numbers)
    if nums:
        w.append("number also in this PR's tests " + ",".join(nums[:4]))
    return w


_LACK = (r"(?:short|shorter|missing|unavailable|not available|absent|sparse|insufficient|too few|incomplete|starts? late"
         r"|no (?:data|history|coverage)|lacks?|fails?|failed|times? out|empty)")
_DO = r"(?:read|use|run|follow|switch|fall ?back|substitute|replace|take|pull|fetch|call|load)"
RECIPE = re.compile(
    r"\b(?:when|if|where|once|unless)\b[^.;:]{0,90}\b" + _LACK + r"\b[^.;]{0,40}[,;:]?\s[^.;]{0,30}\b" + _DO + r"\b"
    r"|\bfall(?:s|ing)? ?back (?:to|on)\b"
    r"|\b" + _DO + r"\b[^.;]{3,80}\b(?:when|if)\b[^.;:]{0,60}\b" + _LACK + r"\b", re.I)


def recipe_sentences(patch: str | None) -> list[str]:
    """Sentences on the new side of a patch that match RECIPE on an added line. A sentence often wraps and an edit may
    touch only half of it, so unchanged lines count as context; a hunk, blank line, heading or list item starts afresh."""
    blocks: list[list[tuple[bool, str]]] = [[]]
    hits: list[str] = []
    for raw in (patch or "").splitlines():
        if raw.startswith("-"):
            continue
        line = raw[1:].strip()
        if raw.startswith("@@") or not line or re.match(r"([-*#]|\d+\.)\s", line):
            blocks.append([])
        if raw[:1] in ("+", " ") and line:
            blocks[-1].append((raw[0] == "+", line.lstrip("/#*-> ").strip()))
    for block in blocks:
        joined, new = "", []
        for is_new, line in block:
            if is_new:
                new.append((len(joined), len(joined) + len(line)))
            joined += line + " "
        for s in re.finditer(r"\S.*?(?:[.;!?](?=\s)|$)", joined):
            m = RECIPE.search(s.group())
            if m and any(a < s.start() + m.end() and s.start() + m.start() < b for a, b in new):
                hits.append(s.group()[max(0, m.start() - 20):][:220])
    return hits


def recipe_lines(recipes: list[tuple[str, str]], body: str) -> list[str]:
    cleared = body_line(body, "task recipe cleared by")
    if not recipes or (cleared and not NO_RUNS.match(cleared)):
        return []
    return [f"  TASK RECIPE? {name.rsplit('/', 1)[-1]}: {s}" for name, s in recipes[:8]] + [
        "BLOCK: the agent text above may give the answer for one kind of task. Delete it and fix the general cause "
        "(the tool's result, the data, a rule that holds for any task). If it is general, someone who did not "
        "build it says so in a PR-body line starting 'Task recipe cleared by:'."]


def body_line(body: str, tag: str) -> str | None:
    for ln in body.splitlines():
        m = re.match(rf"^[\s>*_-]*{tag}:[\s*_]*(.*)$", ln, re.I)
        if m:
            return m.group(1).strip()
    return None


NO_RUNS = re.compile(r"^(none|nothing|not (run|applicable|apply)|n\.?/?a\b|no\b|no held-out)", re.I)
WAY_BACK = re.compile(r"\b(revert|roll ?back|rolled back|flag|switch(ed)? off|turn(ed)? off|disable|way back|back out)", re.I)


def release_lines(body: str) -> list[str]:
    """A change to agent text must show that what already worked still works, not only that the target fault is fixed,
    and must name a read of real runs after release with a quick way back."""
    keep = body_line(body, "must not degrade")
    if not keep or NO_RUNS.match(keep):
        return ["BLOCK: this PR adds agent text. Add a PR-body line starting 'Must not degrade:' naming the behaviours that "
                "already work and how each was checked after the change (not only the fault it fixes)."]
    after = body_line(body, "after release")
    if not after or NO_RUNS.match(after) or not WAY_BACK.search(after):
        return ["BLOCK: this PR adds agent text. Add a PR-body line starting 'After release:' saying what is read on real "
                "runs, by whom, for how long, and the way back (revert, flag off, or roll back)."]
    return []


def check(files: list[dict], body: str, cfg: dict) -> list[str]:
    """Report lines for 'ship ready'. Lines that start 'BLOCK' stop the merge-ready verdict. Empty: no agent text."""
    paths = [re.compile(p) for p in cfg.get("agent_text_paths", [])]
    tools = [re.compile(p) for p in cfg.get("tool_description_files", [])]
    allow = COMMON | {w.upper() for w in cfg.get("agent_text_allow", [])}
    numbers = {x for f in files if TEST_FILE.search(f["filename"]) for ln in added(f.get("patch"))
               for x in re.findall(NUMBER, ln) if len(x.replace(".", "")) >= 2}
    text, unread, recipes = [], [], []
    for f in files:
        name = f["filename"]
        if TEST_FILE.search(name) or f.get("status") == "removed":
            continue
        if any(p.search(name) for p in paths):
            lines = [ln for ln in added(f.get("patch")) if ln.strip()]
            recipes += [(name, s) for s in recipe_sentences(f.get("patch"))]
        elif any(p.search(name) for p in tools):
            lines = description_lines(f.get("patch"))
            recipes += [(name, s) for s in recipe_sentences("".join(("@@\n+" if "description" in ln else "+") + ln + "\n" for ln in lines))]
        else:
            continue
        if not f.get("patch") and (f.get("additions") or 0) > 0:
            unread.append(name)  # the API leaves out a very large diff
        text += [(name, ln.strip()) for ln in lines]
    if not text and not unread:
        return []
    out = [f"AGENT TEXT ADDED: {len(text)} line(s) in {len({n for n, _ in text}) + len(unread)} file(s). "
           "Read them: is each a general rule, or fitted to the test's prompts?"]
    warned = 0
    for i, (name, ln) in enumerate(text):
        w = warnings(ln, numbers, allow)
        warned += bool(w)
        if i < CAP:
            out += [f"  {name.rsplit('/', 1)[-1]}: {ln[:200]}"] + [f"    WARN: {x}" for x in w]
    if len(text) > CAP:
        out.append(f"  ... {len(text) - CAP} more line(s): read them in the PR diff")
    out += [f"  {n}: diff too large for the API; read it in the PR" for n in unread]
    if warned:
        out.append(f"WARN: {warned} added agent-text line(s) look fitted to particular prompts or tests. "
                   "Generalise them, or say why in the Held-out prompts line.")
    if cfg.get("agent_text_recipes"):
        out += recipe_lines(recipes, body)
    held = body_line(body, "held-out prompts")
    traces = body_line(body, "traces read")
    if held is None:
        out.append("BLOCK: this PR adds agent text. Add a PR-body line starting 'Held-out prompts:' that names runs on prompts "
                   "the builder did not tune against and who wrote them, or says why none apply.")
        return out
    if NO_RUNS.match(held) or (traces and NO_RUNS.match(traces)):
        # Either line saying no runs means no runs: 'not applicable' once slipped past a narrower word list.
        if not body_line(body, "held-out reader"):
            out.append("BLOCK: NEEDS A READER: the Held-out line says none, and this PR adds agent text. Someone who did not build it "
                       "confirms none is right, in a PR-body line starting 'Held-out reader:' that names them.")
            return out
    elif not traces:
        out.append("BLOCK: the Held-out line names runs; add a PR-body line starting 'Traces read:' saying who read each run's "
                   "trace and what they found (stalled or polling runs marked or dropped). A pass line alone is not a result.")
        return out
    out += release_lines(body)
    return out
