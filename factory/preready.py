"""Run the gates a draft pull request skips, before 'gh pr ready' and before a push.

  factory pre-ready [WORKTREE] [--list]

Some CI jobs skip on a draft, and some checks run only in the pre-push hook, so their failures arrive after
the push, and each one costs another push. A hand-kept list of them goes stale. This reads the list from the
repo instead:

  1. every step of the CI job [preready] job whose name starts with step_prefix (from the workflow file);
  2. every pre-push hook in the pre-commit file that takes no file names, except one whose command contains
     a word in skip_entry_words (a heavy build tool you do not run by hand);
  3. the commands in [preready] extra.

It prints PASS, FAIL, SKIP or NOT RUN for each gate and, for a failure, at most 8 lines of its output with
anything that looks like a secret left out: never the raw log. Exit 1 on any FAIL or NOT RUN.
Job empty: only the hooks and extra run. --list prints the gates without running them.

The worktree path is resolved before any command runs, and each command gets the worktree as its working
folder, so 'factory pre-ready .' and 'factory pre-ready ../other' both find the config files.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from . import config as cfgmod

SECRET = re.compile(r"token|password|secret|key=|cookie|authorization", re.I)
CI_EXPRESSION = "$" "{{"  # a GitHub Actions expression: only CI can fill it in


# ---- a small reader for the YAML that workflow and pre-commit files use (standard library only) ----

def _cut_comment(s: str) -> str:
    q = None
    for i, ch in enumerate(s):
        if q:
            q = None if ch == q else q
        elif ch in "'\"" and (i == 0 or s[i - 1] in " [,:{"):
            q = ch
        elif ch == "#" and (i == 0 or s[i - 1] in " \t"):
            return s[:i].rstrip()
    return s.rstrip()


def _scalar(s: str):
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"":
        return s[1:-1].replace("''", "'") if s[0] == "'" else s[1:-1].replace('\\"', '"')
    if s.startswith("[") and s.endswith("]"):
        return [_scalar(x) for x in s[1:-1].split(",") if x.strip()]
    if s.lower() in ("true", "false"):
        return s.lower() == "true"
    if s in ("", "~", "null"):
        return None
    return int(s) if re.fullmatch(r"-?\d+", s) else s


def _is_item(body: str) -> bool:
    return body == "-" or body.startswith("- ")


class _Yaml:
    """Block mappings, block sequences, quoted and plain scalars, [a, b] lists and | or > text blocks."""

    KEY = re.compile(r"""^("[^"]*"|'[^']*'|[^\s'"#\[{-][^:]*?):(?:\s+(.*))?$""")

    def __init__(self, text: str):
        self.lines, self.i = text.splitlines(), 0

    def peek(self):
        while self.i < len(self.lines):
            raw = self.lines[self.i]
            body = _cut_comment(raw.strip())
            if body and body != "---":
                return len(raw) - len(raw.lstrip(" ")), body
            self.i += 1
        return None

    def parse(self, floor: int = 0):
        p = self.peek()
        if p is None or p[0] < floor:
            return None
        return self.seq(p[0]) if _is_item(p[1]) else self.map(p[0])

    def seq(self, ind: int) -> list:
        out = []
        while (p := self.peek()) and p[0] == ind and _is_item(p[1]):
            rest = p[1][1:].strip()
            if not rest:
                self.i += 1
                out.append(self.parse(ind + 1))
            elif self.KEY.match(rest):
                raw = self.lines[self.i]
                pos = raw.index(rest, raw.index("-") + 1)
                self.lines[self.i] = " " * pos + rest  # the item is a mapping that starts on this line
                out.append(self.map(pos))
            else:
                self.i += 1
                out.append(_scalar(rest))
        return out

    def map(self, ind: int) -> dict:
        out: dict = {}
        while (p := self.peek()) and p[0] == ind and (m := self.KEY.match(p[1])):
            key, val = _scalar(m.group(1)), (m.group(2) or "").strip()
            self.i += 1
            if val[:1] in ("|", ">"):
                out[key] = self.block(ind, val)
            elif val:
                out[key] = _scalar(val)
            else:
                nxt = self.peek()
                if nxt and nxt[0] > ind:
                    out[key] = self.parse(ind + 1)
                elif nxt and nxt[0] == ind and _is_item(nxt[1]):
                    out[key] = self.seq(ind)  # a list may sit at its key's own indent
                else:
                    out[key] = None
        return out

    def block(self, ind: int, head: str) -> str:
        body = []
        while self.i < len(self.lines):
            raw = self.lines[self.i]
            if raw.strip() and len(raw) - len(raw.lstrip(" ")) <= ind:
                break
            body.append(raw)
            self.i += 1
        while body and not body[-1].strip():
            body.pop()
        pad = min((len(x) - len(x.lstrip(" ")) for x in body if x.strip()), default=0)
        lines = [x[pad:] for x in body]
        text = "\n".join(lines) if head[0] == "|" else " ".join(x.strip() for x in lines)
        return text if "-" in head else text + "\n"


def load_yaml(text: str):
    return _Yaml(text).parse()


# ---- the gates: (mode, name, command, working folder inside the worktree) ----

def ci_gates(wf: dict, job: str, prefix: str) -> list[tuple]:
    steps = ((wf.get("jobs") or {}).get(job) or {}).get("steps") or []
    gates = []
    for s in steps:
        name, run = str(s.get("name") or ""), s.get("run")
        if not (run and name.startswith(prefix)):
            continue
        if CI_EXPRESSION in f"{run}{s.get('working-directory', '')}":
            gates.append(("SKIP", f"{name} (uses CI expressions; runs only in CI)", "", ""))
        else:
            gates.append(("RUN", name, str(run), str(s.get("working-directory") or "")))
    return gates


def jobs_with_gates(wf: dict, prefix: str) -> list[str]:
    """The jobs that have such steps, for the hint only: a job or step this reader cannot read (an inline {...}) is
    passed over here, but in the job the config names it stops the run."""
    def steps(job) -> list:
        return [s for s in (job.get("steps") or [] if isinstance(job, dict) else []) if isinstance(s, dict)]
    return [name for name, job in (wf.get("jobs") or {}).items()
            if any(s.get("run") and str(s.get("name") or "").startswith(prefix) for s in steps(job))]


def hook_gates(conf: dict, skip_words: list[str]) -> list[tuple]:
    default, gates = conf.get("default_stages"), []
    for repo in conf.get("repos") or []:
        for h in repo.get("hooks") or []:
            stages = h.get("stages") or default
            if stages and not {"pre-push", "push"} & set(stages):
                continue
            if h.get("language") not in ("system", "script") or h.get("pass_filenames", True) or not h.get("entry"):
                continue
            name = f"pre-push hook {h.get('id')}: {h.get('name', h.get('id'))}"
            cmd = " ".join([h["entry"], *map(str, h.get("args") or [])])
            word = next((w for w in skip_words if w.lower() in cmd.lower()), None)
            if word:
                gates.append(("SKIP", f"{name} (its command uses {word!r}, which this check does not run)", "", ""))
            else:
                gates.append(("RUN", name, cmd, ""))
    return gates


def read_gates(cfg, wt: Path) -> tuple[list[tuple], list[str]]:
    """The gates in order, and the problems that stop some from being listed."""
    c = cfg["preready"]
    gates, problems = [], []

    def at(p: str) -> Path:
        q = Path(p).expanduser()
        return q if q.is_absolute() else wt / q

    if c["job"]:
        try:
            wf = load_yaml(at(c["workflow"]).read_text()) or {}
            found = ci_gates(wf, c["job"], c["step_prefix"])
        except (OSError, AttributeError, ValueError) as e:
            found = []
            problems.append(f"could not read {c['workflow']} ({type(e).__name__})")
        else:
            if not found:
                moved = jobs_with_gates(wf, c["step_prefix"])
                problems.append(f"no step in job {c['job']!r} of {c['workflow']} starts with {c['step_prefix']!r}"
                                + (f"; job {', '.join(map(repr, moved))} has some: set preready.job" if moved else ""))
        gates += found
    pc = at(c["precommit"])
    if pc.is_file():
        try:
            gates += hook_gates(load_yaml(pc.read_text()) or {}, c["skip_entry_words"])
        except (OSError, AttributeError, ValueError) as e:
            problems.append(f"could not read {c['precommit']} ({type(e).__name__})")
    gates += [("RUN", x["name"], x["run"], "") for x in c["extra"]]
    return gates, problems


def findings(out: str, n: int = 8) -> list[str]:
    """The last n lines of a failure's output, without blank lines or anything that looks like a secret."""
    return [ln[:220] for ln in [x for x in out.splitlines() if x.strip() and not SECRET.search(x)][-n:]]


def ci_env(tmp: str, base: dict | None = None) -> dict:
    """The environment a gate sees: RUNNER_TEMP, and git with commit and tag signing off. CI machines do not sign. A
    step whose self-test commits in a throwaway repository fails on a machine that signs every commit whenever the
    signing agent is locked (after a restart, say). Git's environment settings are added after any already set."""
    env = dict(os.environ if base is None else base, RUNNER_TEMP=tmp)
    n = int(env.get("GIT_CONFIG_COUNT") or 0)
    for i, key in enumerate(("commit.gpgsign", "tag.gpgsign")):
        env[f"GIT_CONFIG_KEY_{n + i}"], env[f"GIT_CONFIG_VALUE_{n + i}"] = key, "false"
    env["GIT_CONFIG_COUNT"] = str(n + 2)
    return env


def run_gate(wt: Path, cmd: str, sub: str, timeout: int) -> tuple[bool, list[str]]:
    """Run a step as CI's bash runs it: -e and pipefail, with RUNNER_TEMP pointing at a fresh temp folder, since a
    step that writes its logs under RUNNER_TEMP otherwise writes to the filesystem root and fails (see ci_env)."""
    try:
        with tempfile.TemporaryDirectory(prefix="pre-ready-") as tmp:
            r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", cmd], cwd=wt / sub,
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                               errors="replace", timeout=timeout, env=ci_env(tmp))
    except subprocess.TimeoutExpired:
        return False, [f"timed out after {timeout} s"]
    except OSError as e:
        return False, [f"could not start: {type(e).__name__}"]
    return r.returncode == 0, [] if r.returncode == 0 else findings(r.stdout)


def main(argv=None, cfg=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if any(a in ("-h", "--help") for a in argv):
        print(__doc__)
        return 0
    listing = "--list" in argv
    args = [a for a in argv if a != "--list"]
    wt = Path(args[0] if args else ".").expanduser().resolve()
    if not wt.is_dir():
        print(f"no such folder: {wt}", file=sys.stderr)
        return 2
    # A virtual environment linked from another checkout is shared: the install step of a hook here re-points its
    # editable packages at this worktree, and every session using the other checkout then runs this branch's code.
    if (wt / ".venv").is_symlink():
        print("NOT RUN: .venv is a link to another checkout's environment. Remove the link and build this worktree's own; "
              "never share one environment between checkouts.")
        return 2
    cfg = cfg or cfgmod.load()
    gates, problems = read_gates(cfg, wt)
    for p in problems:
        print(f"NOT RUN gates: {p}")
    if not gates and not problems:
        print("NOT RUN: no gates found (set [preready] job and step_prefix, or extra)")
        return 1
    counts = {"PASS": 0, "FAIL": 0, "SKIP": 0}
    for mode, name, cmd, sub in gates:
        if mode == "SKIP" or listing:
            print(f"{'SKIP' if mode == 'SKIP' else 'LIST'} {name}")
            counts["SKIP"] += mode == "SKIP"
            continue
        ok, lines = run_gate(wt, cmd, sub, cfg["preready"]["timeout_s"])
        verdict = "PASS" if ok else "FAIL"
        counts[verdict] += 1
        print(f"{verdict} {name}")
        for ln in lines:
            print(f"  {ln}")
    if not listing:
        print(f"pre-ready: {counts['PASS']} pass, {counts['FAIL']} fail, {counts['SKIP']} skip, {len(problems)} not run")
    return 1 if counts["FAIL"] or problems else 0
