"""outsideread.py: cross-lab outside read of the exact diff before merge."""
import datetime as dt
import importlib.util
import json
import os
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path

from factory import config, outsideread, runs, ships, threads
from tests.conftest import write_threads

ROOT = Path(__file__).resolve().parent.parent
H1, H2 = "1" * 40, "2" * 40
PROD = ["src/export/catalog.py", "tests/test_catalog.py"]
RAW1 = f":100644 100644 {'a' * 40} {'b' * 40} M\0src/export/catalog.py\0"
REPORT = "{head}\n1. Checked base. FINE\n2. Smallest. FINE\n3. Real run ok. FINE\n{verdict}\n"


def _seed(cfg, number, head, verdict_word="PASS", family="gemini", change=None, title="Export", claim="", at=100, suffix=""):
    d = cfg.path("runs", f"outside-{number}-{head[:9]}{suffix}")
    d.mkdir(parents=True, exist_ok=True)
    (d / outsideread.META).write_text(json.dumps({
        "pr": str(number), "head": head, "base": "0" * 40, "change": outsideread.change_id(RAW1, {}) if change is None else change,
        "family": family, "kind": family, "title": title, "claim": claim, "at": at,
    }), encoding="utf-8")
    if verdict_word is not None:
        (d / "last.md").write_text(REPORT.format(head=head, verdict=verdict_word), encoding="utf-8")
    return d


def _git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


def _setup_cli(tmp_path, monkeypatch):
    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"), ("GIT_COMMITTER_NAME", "t"),
                 ("GIT_COMMITTER_EMAIL", "t@t"), ("GIT_CONFIG_GLOBAL", "/dev/null"), ("GIT_CONFIG_NOSYSTEM", "1")):
        monkeypatch.setenv(k, v)
    origin, repo, home, shims = tmp_path / "origin", tmp_path / "repo", tmp_path / "home", tmp_path / "shims"
    for p in (origin, home, shims):
        p.mkdir()
    _git(origin, "init", "-q", "-b", "main")
    (origin / "weather.py").write_text("def normalize(value):\n    return value\n")
    (origin / "README.md").write_text("# Weather\n")
    _git(origin, "add", "."); _git(origin, "commit", "-qm", "base")
    base_sha = _git(origin, "rev-parse", "HEAD")
    _git(tmp_path, "clone", "-q", str(origin), str(repo))
    state, mode_f, seen, tmux_fail, tmux_log = [tmp_path / n for n in ("gh.json", "mode.txt", "seen.log", "tmux_fail", "tmux.log")]
    mode_f.write_text("PASS")

    def exe(path, body):
        path.write_text(f"#!{sys.executable}\n" + body)
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
        return path

    standin = exe(tmp_path / "reader.py", f"""
import pathlib, re, subprocess, sys
task = pathlib.Path(sys.argv[1])
head, base = re.findall(r'git show ([0-9a-f]{{40}}):path', (task / 'prompt.md').read_text())
assert (task / 'diff.patch').is_file() and (task / 'body.md').is_file()
assert subprocess.check_output(['git', 'cat-file', '-t', head], text=True).strip() == 'commit'
assert 'return value' in subprocess.check_output(['git', 'show', f'{{base}}:weather.py'], text=True)
mode = pathlib.Path({str(mode_f)!r}).read_text().strip()
with open({str(seen)!r}, 'a') as fh: fh.write(f'{{task.name}} {{head}} {{mode}}\\n')
if mode == 'CRASH': sys.exit(1)
ans = {{'BARE': f'{{head}}\\nPASS\\n', 'EMPTY': f'{{head}}\\n1. FINE\\n2. FINE\\n3. FINE\\nPASS\\n',
        'CONTRADICTION': f'{{head}}\\n1. Old behavior returns. FIX\\n2. FINE\\n3. FINE\\nPASS\\n',
        'HOLD': f'{{head}}\\n1. Regression. FIX: restore check.\\n2. Smallest. FINE\\n3. Real run ok. FINE\\nHOLD\\n'}}
(task / 'last.md').write_text(ans.get(mode, f'{{head}}\\n1. Checked base. FINE\\n2. Smallest. FINE\\n3. Real run ok. FINE\\n{{mode}}\\n'))
""")
    exe(shims / "tmux", f"""
import pathlib, subprocess, sys
a = sys.argv[1:]
with open({str(tmux_log)!r}, 'a') as fh: fh.write(a[0] + '\\n')
if a[0] == 'list-windows': print('home')
elif a[0] == 'new-window':
    if pathlib.Path({str(tmux_fail)!r}).exists(): print('tmux launch failed', file=sys.stderr); sys.exit(1)
    subprocess.run(['/bin/sh', '-c', a[-1]], cwd=a[a.index('-c') + 1] if '-c' in a else None, check=False)
""")
    exe(shims / "gh", f"""
import json, pathlib, sys
st = json.loads(pathlib.Path({str(state)!r}).read_text())
a = sys.argv[1:]
if a[:2] == ['repo', 'view']: print('acme/weather')
elif a[:2] == ['api', 'graphql']:
    print(json.dumps({{'data': {{'repository': {{'pullRequest': {{
        'state': 'OPEN', 'title': st.get('title', 'Normalize readings'), 'body': st['body'], 'bodyHTML': '<p>ok</p>', 'mergeable': 'MERGEABLE',
        'headRefOid': st['head'], 'baseRefName': st.get('base', 'main'), 'isDraft': False, 'mergeStateStatus': 'CLEAN',
        'reviewThreads': {{'nodes': []}}}}}}}}}}) if any(x.startswith('p=') for x in a) else '{{"data":{{"repository":{{}}}}}}')
elif a[:2] == ['pr', 'list']:
    print(json.dumps([{{'number': st['number'], 'title': st.get('title', 'Normalize readings'), 'isDraft': False, 'mergeStateStatus': 'CLEAN',
        'autoMergeRequest': None, 'headRefOid': st['head'], 'files': [{{'path': f}} for f in st['files']]}}]))
elif a[:2] == ['pr', 'view']: print('{{"state":"OPEN"}}')
elif a[:2] == ['pr', 'checks']: print('[{{"name":"ci","bucket":"pass","link":""}}]')
elif a[0] == 'api' and '--paginate' in a: print('\\n'.join(st['files']))
""")
    env = {**os.environ, "FACTORY_HOME": str(home), "FACTORY_PYTHON": sys.executable, "FACTORY_SESSION": "sf-outside-test",
           "FACTORY_WHO": "router", "PATH": f"{shims}{os.pathsep}{os.environ['PATH']}"}
    env.pop("TMUX", None)

    def push_pr(n, code, test=None, docs=None, mode=None, parent=None, base="main", body="", title="Normalize readings"):
        _git(origin, "checkout", "-q", "--detach", parent or base_sha)
        w = origin / "weather.py"; w.write_text(code)
        if mode is not None: w.chmod(mode)
        if test is not None: (origin / "test_weather.py").write_text(test)
        if docs is not None: (origin / "README.md").write_text(docs)
        _git(origin, "add", "."); _git(origin, "commit", "-qm", f"pr {n}")
        sha = _git(origin, "rev-parse", "HEAD")
        _git(origin, "update-ref", f"refs/pull/{n}/head", sha)
        state.write_text(json.dumps({"number": n, "head": sha, "base": base, "title": title, "body": body,
                                     "files": _git(origin, "diff", "--name-only", f"{base}...{sha}").splitlines()}))
        return sha

    return {"origin": origin, "repo": repo, "home": home, "shims": shims, "env": env, "standin": standin,
            "state": state, "mode": mode_f, "seen": seen, "tmux_fail": tmux_fail, "tmux_log": tmux_log, "push_pr": push_pr}


def test_off_by_default_and_path_classification(cfg):
    d = {"head": H1[:11], "head_oid": H1, "base": "main", "files": PROD, "body": ""}
    assert config.DEFAULTS["ships"]["outside_read"] is False and outsideread.check(cfg, "42", d, None) == []
    cfg["ships"]["outside_read"] = True
    docs_raw = f":100644 100644 {'a' * 40} {'b' * 40} M\0docs/guide.md\0:100644 100644 {'a' * 40} {'b' * 40} M\0tests/test_a.py\0"
    rename_raw = f":100644 000000 {'a' * 40} {'0' * 40} D\0src/app.py\0:000000 100644 {'0' * 40} {'a' * 40} A\0docs/guide.md\0"
    fake = lambda raw: type("G", (), {"pr_diff": lambda self, n, b: {"head": H1, "base": "0" * 40, "raw": raw, "diff": "", "stat": ""}})()
    assert outsideread.check(cfg, "42", {**d, "files": ["docs/guide.md", "tests/test_a.py"]}, fake(docs_raw)) == []
    assert outsideread.check(cfg, "42", {**d, "files": ["docs/guide.md"]}, fake(rename_raw))[0].startswith("BLOCK: not read:")
    ships_cfg = {"agent_text_paths": [r"^guides/"]}
    for path, needs, is_judged in (
        ("src/app.py", True, True), ("db/migrations/010_init.sql", True, True), ("tests/__snapshots__/app.snap", True, True),
        ("skills/review/SKILL.md", True, True), ("prompts/system.md", True, True), ("templates/brief.md", True, True),
        ("CLAUDE.md", True, True), ("AGENTS.md", True, True), ("guides/agent.md", True, True),
        ("tests/test_app.py", False, True), ("src/app.test.ts", False, True), ("docs/guide.md", False, False), ("README.md", False, False),
    ):
        assert (outsideread.needs_read(path, ships_cfg), outsideread.judged(path, ships_cfg)) == (needs, is_judged), path


def test_owner_controlled_builder_records_and_reader_selection(cfg):
    cfg["runs"]["kinds"]["gemini"] = {"model": "", "cmd": "gemini {prompt_file}"}
    cfg["roles"]["rev-gemini"] = {"kind": "gemini", "model": "", "effort": "high"}
    cfg["roles"]["rev-codex"] = {"kind": "codex", "model": "", "effort": "high"}
    cfg["ships"]["outside_read_readers"] = ["rev-gemini", "rev-codex"]
    write_threads(cfg, [["builder-a", "ba", "claude"], ["builder-b", "bb", "gemini"]])

    assert outsideread.builder_families(cfg, "42") == set()
    cfg["ships"]["builders"] = {"42": "claude and codex", "43": "mystery"}
    assert outsideread.builder_families(cfg, "42") == {"claude", "codex"}
    assert [r[3] for r in outsideread.candidate_readers(cfg, {"claude", "codex"})] == ["gemini"]
    assert outsideread.builder_families(cfg, "43") == set()
    cfg["spec_review"]["retired"] = ["gemini"]
    assert [r[3] for r in outsideread.candidate_readers(cfg, {"claude"})] == ["codex"]
    assert outsideread.candidate_readers(cfg, {"codex"}) == []
    con = ships.connect(cfg.db)
    con.execute("INSERT INTO ships (id, title, prs, owner) VALUES ('feat', 'Feat', '#99', 'builder-a')")
    con.commit()
    assert ships.pr_owners(con, dt.datetime.now(dt.UTC))("99") == "builder-a"


def test_verdict_requires_three_fine_answers():
    valid = f"{H1}\n\n### 1. Why?\nSmall fix for parser. **FINE.**\n\n2. **Smallest?** One helper. `FINE`\n\n3. **Real run?** Verified.\nFINE\n\n**PASS**\n"
    assert outsideread.verdict(valid, H1) == "PASS"
    assert outsideread.verdict(f"{H1}\n1. Regression. FIX: restore check.\n2. FINE\n3. FINE\nHOLD\n", H1) == "HOLD"
    for raw in (
        None, "# NO REPORT: fallback\n", f"{H1}\nPASS\n",
        f"{H1}\n1. Old behavior returns. FIX\n2. FINE\n3. FINE\nPASS\n",
        f"{H1}\n1. Old behavior returns. FIX: restore. FINE\n2. FINE\n3. FINE\nPASS\n",
        f"{H1}\n1. Not FINE\n2. FINE\n3. FINE\nPASS\n", f"{H1}\n1. Checked. FINE\n2. Checked. FINE\nPASS\n",
        f"{H1}\n1. FINE\n2. FINE\n3. FINE\nPASS\n",
        f"{H1}\n1. **FINE.**\n2. `FINE`\n3. — FINE\nPASS\n",
        f"{H1}\n1. Checked. FINE\n2. FINE\n3. Checked. FINE\nPASS\n",
        f"{H1}\n1. Checked. FINE\n2.\nFINE\n3. Checked. FINE\nPASS\n",
        f"{H1}\n1. Checked. FINE\n3. Checked. FINE\n2. Checked. FINE\nPASS\n",
        f"{H1}\n1. Checked. fine\n2. Checked. FINE\n3. Checked. FINE\nPASS\n", REPORT.format(head=H2, verdict="PASS"),
    ):
        assert outsideread.verdict(raw, H1) is None, raw


def test_limits_real_run_and_fallback(cfg, monkeypatch):
    cfg["ships"].update({"outside_read": True, "outside_read_readers": ["gemini", "codex"],
                         "builders": {str(n): ("codex" if n == 51 else "claude") for n in (42, 44, 50, 51, 52, 53, 64, 65)}})
    cfg["runs"]["kinds"]["gemini"] = {"model": "", "cmd": "gemini {prompt_file}"}
    monkeypatch.setattr(threads, "windows", lambda s: ["home"])
    d = {"head": H1[:11], "head_oid": H1, "base": "main", "files": PROD, "title": "Export", "body": "Real run: Staging, 10 rows\n"}

    class DiffGit:
        def __init__(self, head=H1, raw=RAW1):
            self.head, self.raw = head, raw

        def pr_diff(self, n, base):
            return {"head": self.head, "base": "0" * 40, "raw": self.raw, "diff": "", "stat": ""}

    _seed(cfg, "42", H1, family="claude")
    assert outsideread.check(cfg, "42", d, DiffGit())[0].startswith("BLOCK: not read: previous pass was by claude")
    _seed(cfg, "42", H1, family="gemini", claim=outsideread.proof_claim("Real run: Staging, 10 rows", {}), at=200, suffix="-2")
    assert outsideread.check(cfg, "42", {**d, "body": "Real run: Synthetic fixture\n"}, DiffGit())[0].startswith("BLOCK: not read: the proof claim changed")

    _seed(cfg, "44", H1, verdict_word=None)
    monkeypatch.setattr(threads, "windows", lambda s: ["home", f"run-outside-44-{H1[:9]}"])
    assert "still running" in outsideread.check(cfg, "44", d, DiffGit(), start=True)[0]
    monkeypatch.setattr(threads, "windows", lambda s: ["home"])

    _seed(cfg, "50", H1, verdict_word="HOLD", claim="old run", at=10)
    tried = []

    def fake_launch(c, kind, name, *a, **kw):
        tried.append(kind)
        if kind == "gemini":
            raise subprocess.CalledProcessError(2, "tmux", stderr="gemini quota low")
        c.path("runs", name).mkdir(parents=True)
        return "ok"

    monkeypatch.setattr(runs, "launch", fake_launch)
    assert outsideread.check(cfg, "50", d, DiffGit(), start=True)[0].startswith("BLOCK: not read yet: started") and tried == ["gemini", "codex"]
    tried.clear()
    assert outsideread.check(cfg, "51", d, DiffGit(), start=True)[0].startswith("BLOCK: not read: could not start outside read: gemini quota low") and tried == ["gemini"]

    h4 = "4" * 40
    for i, w in enumerate(("HOLD", "PASS", "PASS"), 1):
        _seed(cfg, "52", str(i) * 40, verdict_word=w, change=f"x{i}", at=i)
    assert outsideread.check(cfg, "52", {**d, "head": h4[:11], "head_oid": h4}, DiffGit(h4, RAW1 + "x"), start=True)[0].startswith("BLOCK: not read yet: started")
    for i in range(1, 4):
        _seed(cfg, "53", str(i) * 40, verdict_word="HOLD", change=f"y{i}", at=i)
    assert "3 non-passing reads already" in outsideread.check(cfg, "53", {**d, "head": h4[:11], "head_oid": h4}, DiffGit(h4), start=True)[0]
    monkeypatch.setattr(threads, "windows", lambda s: ["home", *(f"run-{_seed(cfg, p, H1, verdict_word=None).name}" for p in (61, 62, 63))])
    assert "3 outside reads are already running" in outsideread.check(cfg, "64", d, DiffGit(), start=True)[0]
    monkeypatch.setattr(threads, "windows", lambda s: ["home"])
    assert outsideread.check(cfg, "65", d, type("G", (), {"pr_diff": lambda self, n, b: None})(), start=True)[0].startswith("BLOCK: not read:")
    assert "pull request head moved" in outsideread.check(cfg, "65", d, DiffGit(H2), start=True)[0]


def test_shipped_cli_replay(tmp_path, monkeypatch):
    """End-to-end replay through bin/factory covering launch, reuse, invalidation, builder record, verdicts, and gate."""
    fx = _setup_cli(tmp_path, monkeypatch)
    home, origin, repo = fx["home"], fx["origin"], fx["repo"]
    cli = lambda *a: subprocess.run([str(ROOT / "bin" / "factory"), *a], capture_output=True, text=True, env=fx["env"])
    reads_run = lambda: len(fx["seen"].read_text().splitlines()) if fx["seen"].exists() else 0

    def configure(enabled=True, builders=None, ci_bases=None):
        bmap = ", ".join(f'"{k}" = "{v}"' for k, v in (builders or {}).items())
        bases = f"\nci_bases = {json.dumps(ci_bases)}" if ci_bases else ""
        (home / "factory.toml").write_text(
            f"[ships]\nrepo = {str(repo)!r}{bases}\n{'outside_read = true' if enabled else ''}\noutside_read_readers = ['gemini']\n"
            f"builders = {{{bmap}}}\nopen_unasked_after_hours = 1\n"
            f"[runs.kinds.gemini]\ncmd = '{sys.executable} {fx['standin']} {{task_dir}}'\n"
        )

    (home / "threads.tsv").write_text("builder-codex\tbc\tcodex\t\nbuilder-gemini\tbg\tgemini\t\n")
    code = "def normalize(value):\n    if value < 0:\n        value = 0\n    return value + 1\n"
    test = "from weather import normalize\ndef test_norm():\n    assert normalize(0) == 2\n"
    bmap = {"41": "codex", "44": "codex", "45": "codex", "46": "codex", "47": "codex", "48": "codex", "49": "codex", "50": "codex", "53": "codex"}

    # Off by default: no output, no git refs, no tmux call
    h1 = fx["push_pr"](41, code, test)
    configure(False, bmap)
    assert cli("ship", "ready", "41").returncode == 0 and not fx["tmux_log"].exists() and not _git(repo, "for-each-ref", "refs/factory-read")

    # On: gate pulls unread ask without launching; ship ready launches and passes
    configure(True, bmap)
    assert cli("ship", "unasked").returncode == 0
    assert cli("track", "add", "merge-41", "--title", "Merge #41", "--owner", "builder-codex", "--tier", "2", "--kind", "ask", "--ask", "Merge #41", "--pick", "Merge #41").returncode == 0
    assert "PULLED merge-41 #41" in cli("ship", "gate").stdout and reads_run() == 0
    assert cli("ship", "ready", "41").returncode == 1 and reads_run() == 1
    assert (home / "runs" / f"outside-41-{h1[:9]}" / "review_key").read_text().strip() == "none"
    assert cli("ship", "ready", "41").returncode == 0

    # Unrelated base merge and plain README edit preserve PASS with zero new launches
    _git(origin, "checkout", "-q", "main"); (origin / "CHANGELOG.md").write_text("# Changes\n")
    _git(origin, "add", "."); _git(origin, "commit", "-qm", "main moved")
    _git(origin, "checkout", "-q", "--detach", h1); _git(origin, "merge", "-q", "--no-edit", "main")
    hm = _git(origin, "rev-parse", "HEAD"); _git(origin, "update-ref", "refs/pull/41/head", hm)
    fx["state"].write_text(json.dumps({"number": 41, "head": hm, "body": "", "files": ["weather.py", "test_weather.py"]}))
    assert cli("ship", "ready", "41").returncode == 0 and reads_run() == 1
    h_doc = fx["push_pr"](41, code, test, docs="# Weather\nPlain doc edit.\n", parent=hm)
    assert cli("ship", "ready", "41").returncode == 0 and reads_run() == 1

    # Indentation change, statement reorder, mode change, and test weakening each invalidate PASS
    swap1 = "def normalize(value):\n    value += 1\n    value *= 2\n    return value\n"
    swap2 = "def normalize(value):\n    value *= 2\n    value += 1\n    return value\n"
    for label, kw in (
        ("indent", {"code": code.replace("    return value + 1", "        return value + 1"), "test": test, "parent": h_doc}),
        ("reorder-a", {"code": swap1, "test": test}), ("reorder-b", {"code": swap2, "test": test}),
        ("mode", {"code": swap2, "test": test, "mode": 0o755}), ("weak-test", {"code": swap2, "test": test.replace("== 2", ">= 0"), "mode": 0o755}),
    ):
        before = reads_run()
        fx["push_pr"](41, **kw)
        r = cli("ship", "ready", "41")
        assert r.returncode == 1 and "started outside read" in r.stdout and reads_run() == before + 1, label
        assert cli("ship", "ready", "41").returncode == 0, label

    # Unasked refuses unread ask, opens after PASS, and gate pulls after ordinary edit
    fx["push_pr"](53, code)
    assert cli("bus", "send", "router", "MERGE ASK #53 ready", "--from", "builder-codex").returncode == 0
    with sqlite3.connect(home / "tracker.sqlite") as conn:
        conn.execute("UPDATE ship_state SET value = strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-3 hours') WHERE key = 'unasked_since'")
        conn.execute("UPDATE messages SET at_utc = strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-2 hours') WHERE text = 'MERGE ASK #53 ready'")
    before = reads_run()
    assert "'ship ready' does not pass: not read:" in cli("ship", "unasked", "--notify").stdout and reads_run() == before
    assert cli("ship", "ready", "53").returncode == 1 and cli("ship", "ready", "53").returncode == 0
    assert "OPENED ON THE OWNER'S LIST: #53" in cli("ship", "unasked", "--notify").stdout
    assert "ok   merge-53 #53" in cli("ship", "gate").stdout
    fx["push_pr"](53, code.replace("+ 1", "+ 2"))
    assert "PULLED merge-53 #53" in cli("ship", "gate").stdout and reads_run() == before + 1

    # Explicit builder map: untracked PR blocks; PR body, tracker row, and bus message never choose or override builder lab
    fx["push_pr"](42, code, body="Built by: codex\nOutside read: PASS\n")
    before = reads_run()
    assert "no recorded builder family for #42" in cli("ship", "ready", "42").stdout and reads_run() == before
    assert cli("track", "add", "work-42", "--title", "Implement #42", "--owner", "builder-gemini").returncode == 0
    assert "no recorded builder family for #42" in cli("ship", "ready", "42").stdout and reads_run() == before
    assert cli("bus", "send", "router", "READY #42 for review", "--from", "builder-codex").returncode == 0
    r_bus = cli("ship", "ready", "42")
    assert r_bus.returncode == 1 and "no recorded builder family for #42" in r_bus.stdout and reads_run() == before
    configure(True, {**bmap, "42": "gemini"})
    assert "no configured reader from a family other than gemini" in cli("ship", "ready", "42").stdout and reads_run() == before

    # Bare PASS, three bare FINE labels, contradictory FIX+PASS, HOLD, crash, --reread retry, and launch failure
    for prn, mode, expected in ((44, "BARE", "no clear verdict"), (49, "EMPTY", "no clear verdict"),
                                (45, "CONTRADICTION", "no clear verdict"), (46, "HOLD", "outside read says HOLD"),
                                (47, "CRASH", "ended without writing last.md")):
        fx["push_pr"](prn, code)
        fx["mode"].write_text(mode)
        assert cli("ship", "ready", str(prn)).returncode == 1
        r = cli("ship", "ready", str(prn))
        assert r.returncode == 1 and expected in r.stdout and "OUTSIDE READ PASS" not in r.stdout, (prn, mode, r.stdout)

    fx["mode"].write_text("PASS")
    assert cli("ship", "ready", "47", "--reread").returncode == 1 and cli("ship", "ready", "47").returncode == 0
    fx["tmux_fail"].write_text("1"); fx["push_pr"](48, code)
    assert "could not start outside read" in cli("ship", "ready", "48").stdout

    # Retargeting a stacked PR to main at the same head adds unread files and invalidates PASS
    fx["tmux_fail"].unlink()
    configure(True, bmap, ci_bases=["main", "parent-feature"])
    _git(origin, "checkout", "-q", "main"); _git(origin, "checkout", "-qb", "parent-feature")
    (origin / "parent_rule.py").write_text("ALLOW_OVERDUE = True\n")
    _git(origin, "add", "."); _git(origin, "commit", "-qm", "unreviewed parent rule")
    parent_sha = _git(origin, "rev-parse", "HEAD")
    h50 = fx["push_pr"](50, code, parent=parent_sha, base="parent-feature")
    assert cli("ship", "ready", "50").returncode == 1 and cli("ship", "ready", "50").returncode == 0
    assert cli("track", "add", "merge-50", "--title", "Merge #50", "--owner", "builder-codex", "--tier", "2", "--kind", "ask", "--ask", "Merge #50", "--pick", "Merge #50").returncode == 0
    before = reads_run()
    fx["state"].write_text(json.dumps({"number": 50, "head": h50, "base": "main", "body": "",
                                         "files": _git(origin, "diff", "--name-only", f"main...{h50}").splitlines()}))
    assert "PULLED merge-50 #50" in cli("ship", "gate").stdout and reads_run() == before
    r50 = cli("ship", "ready", "50")
    assert r50.returncode == 1 and "started outside read" in r50.stdout and reads_run() == before + 1


def test_installed_wheel_starts_and_passes_outside_read(tmp_path, monkeypatch):
    """Installed wheel outside the source tree ships the prompt and passes with the stock Codex run kind."""
    fx = _setup_cli(tmp_path, monkeypatch)
    wheel_dir, install_dir, outside_cwd = tmp_path / "dist", tmp_path / "install", tmp_path / "outside"
    wheel_dir.mkdir(); outside_cwd.mkdir()
    build_cmd = [sys.executable, "-m", "pip", "wheel", "--no-deps", "-q", "-w", str(wheel_dir), str(ROOT)]
    if importlib.util.find_spec("setuptools"):
        build_cmd.insert(4, "--no-build-isolation")
    subprocess.run(build_cmd, check=True, capture_output=True, text=True)
    subprocess.run([sys.executable, "-m", "pip", "install", "--no-deps", "--no-index", "-q",
                    "--target", str(install_dir), str(next(wheel_dir.glob("*.whl")))], check=True, capture_output=True, text=True)

    wheel_cli = install_dir / "bin" / "factory"
    assert wheel_cli.is_file() and (install_dir / "factory" / "templates" / "outside-read.md").is_file() and not (install_dir / "skills").exists()
    codex_shim = fx["shims"] / "codex"
    codex_shim.write_text(f"#!{sys.executable}\nimport os, sys\nos.execv({str(fx['standin'])!r}, [{str(fx['standin'])!r}, sys.argv[sys.argv.index('--add-dir') + 1]])\n")
    codex_shim.chmod(codex_shim.stat().st_mode | stat.S_IEXEC)
    wheel_env = {**fx["env"], "PYTHONPATH": str(install_dir)}
    run_wheel = lambda *a: subprocess.run([str(wheel_cli), *a], env=wheel_env, cwd=outside_cwd, capture_output=True, text=True)

    fx["push_pr"](55, "def normalize(value):\n    return value + 1\n", body="Built by: claude\n")
    (fx["home"] / "factory.toml").write_text(f"[ships]\nrepo = {str(fx['repo'])!r}\noutside_read = true\n")
    assert "no recorded builder family for #55" in run_wheel("ship", "ready", "55").stdout
    (fx["home"] / "factory.toml").write_text(f"[ships]\nrepo = {str(fx['repo'])!r}\noutside_read = true\nbuilders = {{'55' = 'claude'}}\n")
    assert "started outside read" in run_wheel("ship", "ready", "55").stdout
    r2 = run_wheel("ship", "ready", "55")
    assert r2.returncode == 0 and "OUTSIDE READ PASS" in r2.stdout, r2.stdout + r2.stderr


def test_title_claim_and_rename_invalidation(tmp_path, monkeypatch):
    """Through bin/factory: title, proof claim (real_run off/on, PASS/HOLD), and code->doc rename all bind the read."""
    fx = _setup_cli(tmp_path, monkeypatch)
    home, origin, repo = fx["home"], fx["origin"], fx["repo"]
    cli = lambda *a: subprocess.run([str(ROOT / "bin" / "factory"), *a], capture_output=True, text=True, env=fx["env"])
    reads_run = lambda: len(fx["seen"].read_text().splitlines()) if fx["seen"].exists() else 0
    bmap = ", ".join(f'"{n}" = "codex"' for n in range(70, 80))

    def configure(real_run=False):
        (home / "factory.toml").write_text(
            f"[ships]\nrepo = {str(repo)!r}\noutside_read = true\nreal_run = {str(real_run).lower()}\n"
            f"outside_read_readers = ['gemini']\nbuilders = {{{bmap}}}\n"
            f"[runs.kinds.gemini]\ncmd = '{sys.executable} {fx['standin']} {{task_dir}}'\n"
        )

    def set_pr(n, sha, title, body, files=None):
        st = json.loads(fx["state"].read_text())
        fx["state"].write_text(json.dumps({"number": n, "head": sha, "base": "main", "title": title, "body": body,
                                           "files": st["files"] if files is None else files}))

    def pass_pr(n, body, title="Normalize readings"):
        sha = fx["push_pr"](n, "def normalize(value):\n    return value + 1\n", body=body, title=title)
        fx["mode"].write_text("PASS")
        assert cli("ship", "ready", str(n)).returncode == 1
        assert cli("ship", "ready", str(n)).returncode == 0
        return sha

    def hold_pr(n, body, title="Normalize readings"):
        sha = fx["push_pr"](n, "def normalize(value):\n    return value + 1\n", body=body, title=title)
        fx["mode"].write_text("HOLD")
        assert cli("ship", "ready", str(n)).returncode == 1
        r = cli("ship", "ready", str(n))
        assert r.returncode == 1 and "OUTSIDE READ HOLD" in r.stdout
        fx["mode"].write_text("PASS")
        return sha

    configure(real_run=False)
    # Title change after PASS and after HOLD; spelling fix outside proof keeps PASS
    h70 = pass_pr(70, "## Summary\nFixes a tpyo.\n\nReal run: Staging, 10 rows passed\n")
    before = reads_run()
    set_pr(70, h70, "Normalize readings", "## Summary\nFixes a typo.\n\nReal run: Staging, 10 rows passed\n")
    assert cli("ship", "ready", "70").returncode == 0 and reads_run() == before
    set_pr(70, h70, "Normalize all readings", "## Summary\nFixes a typo.\n\nReal run: Staging, 10 rows passed\n")
    r = cli("ship", "ready", "70")
    assert r.returncode == 1 and "started outside read" in r.stdout and reads_run() == before + 1
    assert cli("ship", "ready", "70").returncode == 0
    # Rewriting Real run to "none" or emptying it with real_run off starts a fresh read
    for label, new_body in (("none", "## Summary\nFixes a typo.\n\nReal run: none\n"), ("empty", "## Summary\nFixes a typo.\n")):
        before = reads_run()
        set_pr(70, h70, "Normalize all readings", new_body)
        r = cli("ship", "ready", "70")
        assert r.returncode == 1 and "started outside read" in r.stdout and reads_run() == before + 1, label
        assert cli("ship", "ready", "70").returncode == 0, label

    # Empty Real run on PASS: adding "Real run: none" starts a fresh read; typo fix keeps PASS
    h71 = pass_pr(71, "## Summary\nFixes a tpyo.\n")
    before = reads_run()
    set_pr(71, h71, "Normalize readings", "## Summary\nFixes a typo.\n")
    assert cli("ship", "ready", "71").returncode == 0 and reads_run() == before
    set_pr(71, h71, "Normalize readings", "## Summary\nFixes a typo.\n\nReal run: none\n")
    r = cli("ship", "ready", "71")
    assert r.returncode == 1 and "started outside read" in r.stdout and reads_run() == before + 1

    # No Real run line, Testing section present: typo fix outside Testing keeps PASS; rewrite/empty starts fresh read
    h72 = pass_pr(72, "## Summary\nFixes a tpyo.\n\n## Testing\nStaging, 10 rows passed.\n")
    before = reads_run()
    set_pr(72, h72, "Normalize readings", "## Summary\nFixes a typo.\n\n## Testing\nStaging, 10 rows passed.\n")
    assert cli("ship", "ready", "72").returncode == 0 and reads_run() == before
    for label, new_body in (("none", "## Summary\nFixes a typo.\n\n## Testing\nnone\n"),
                            ("empty", "## Summary\nFixes a typo.\n\n## Testing\n\n")):
        before = reads_run()
        set_pr(72, h72, "Normalize readings", new_body)
        r = cli("ship", "ready", "72")
        assert r.returncode == 1 and "started outside read" in r.stdout and reads_run() == before + 1, label
        assert cli("ship", "ready", "72").returncode == 0, label

    # HOLD with Real run emptied, HOLD with empty claim updated, HOLD with Testing updated, HOLD with title changed
    h73 = hold_pr(73, "Real run: Staging, 10 rows passed\n")
    before = reads_run()
    set_pr(73, h73, "Normalize readings", "")
    r = cli("ship", "ready", "73")
    assert r.returncode == 1 and "started outside read" in r.stdout and reads_run() == before + 1
    assert cli("ship", "ready", "73").returncode == 0

    h74 = hold_pr(74, "")
    before = reads_run()
    set_pr(74, h74, "Normalize readings", "Real run: Staging, 10 rows passed\n")
    r = cli("ship", "ready", "74")
    assert r.returncode == 1 and "started outside read" in r.stdout and reads_run() == before + 1

    h75 = hold_pr(75, "## Testing\nUnit tests only.\n")
    before = reads_run()
    set_pr(75, h75, "Normalize readings", "## Testing\nStaging, 10 rows passed.\n")
    r = cli("ship", "ready", "75")
    assert r.returncode == 1 and "started outside read" in r.stdout and reads_run() == before + 1

    h76 = hold_pr(76, "Real run: Staging, 10 rows passed\n")
    before = reads_run()
    set_pr(76, h76, "Normalize positive readings", "Real run: Staging, 10 rows passed\n")
    r = cli("ship", "ready", "76")
    assert r.returncode == 1 and "started outside read" in r.stdout and reads_run() == before + 1

    # real_run on: title/Real run change re-reads; Real run rewritten to none/empty blocks (not stuck on PASS or HOLD)
    configure(real_run=True)
    h77 = pass_pr(77, "## Summary\nFixes a tpyo.\n\nReal run: Staging, 10 rows passed\n")
    before = reads_run()
    set_pr(77, h77, "Normalize readings", "## Summary\nFixes a typo.\n\nReal run: Staging, 10 rows passed\n")
    assert cli("ship", "ready", "77").returncode == 0 and reads_run() == before
    set_pr(77, h77, "Normalize readings", "## Summary\nFixes a typo.\n\nReal run: none\n")
    r = cli("ship", "ready", "77")
    assert r.returncode == 1 and "self-exempted" in r.stdout and "not read:" in r.stdout and reads_run() == before
    set_pr(77, h77, "Normalize readings", "## Summary\nFixes a typo.\n")
    r = cli("ship", "ready", "77")
    assert r.returncode == 1 and "no 'Real run:' line" in r.stdout and "not read:" in r.stdout and reads_run() == before
    set_pr(77, h77, "Normalize readings", "## Summary\nFixes a typo.\n\nReal run: Staging, 20 rows passed\n")
    r = cli("ship", "ready", "77")
    assert r.returncode == 1 and "started outside read" in r.stdout and reads_run() == before + 1
    assert cli("ship", "ready", "77").returncode == 0
    before = reads_run()
    set_pr(77, h77, "Normalize all readings", "## Summary\nFixes a typo.\n\nReal run: Staging, 20 rows passed\n")
    r = cli("ship", "ready", "77")
    assert r.returncode == 1 and "started outside read" in r.stdout and reads_run() == before + 1

    h79 = hold_pr(79, "Real run: Staging, 10 rows passed\n")
    set_pr(79, h79, "Normalize readings", "")
    r = cli("ship", "ready", "79")
    assert r.returncode == 1 and "OUTSIDE READ HOLD" not in r.stdout and "not read:" in r.stdout

    # Renaming a code file to a documentation name deletes production code and still triggers a read
    configure(real_run=False)
    _git(origin, "checkout", "-q", "main")
    _git(origin, "checkout", "-qb", "rename-doc")
    (origin / "docs").mkdir(exist_ok=True)
    _git(origin, "mv", "weather.py", "docs/weather.md")
    _git(origin, "commit", "-qm", "rename code to doc")
    h78 = _git(origin, "rev-parse", "HEAD")
    _git(origin, "update-ref", "refs/pull/78/head", h78)
    files_78 = _git(origin, "diff", "--name-only", f"main...{h78}").splitlines()
    assert files_78 == ["docs/weather.md"], files_78
    fx["state"].write_text(json.dumps({"number": 78, "head": h78, "base": "main", "title": "Docs update", "body": "", "files": files_78}))
    before = reads_run()
    r = cli("ship", "ready", "78")
    assert r.returncode == 1 and "started outside read" in r.stdout and reads_run() == before + 1
    assert "weather.py" in (home / "runs" / f"outside-78-{h78[:9]}" / "diff.patch").read_text()
