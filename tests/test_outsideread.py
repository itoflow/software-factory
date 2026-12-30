"""outsideread.py: cross-lab outside read of the exact diff before merge."""
import datetime as dt
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from factory import bus, config, outsideread, runs, ships, threads, tracker
from tests.conftest import write_threads

ROOT = Path(__file__).resolve().parent.parent
H1, H2, H3 = "1" * 40, "2" * 40, "3" * 40
PROD = ["src/export/catalog.py", "tests/test_catalog.py"]
REPORT = "{head}\n\n1. **Why was it so?** Only adds new export helper. FINE\n\n2. **Smallest?** Yes, one file. FINE\n\n3. **Real run?** Matches the title. FINE\n\n{verdict}\n"

CODE_DIFF = (
    "diff --git a/src/export/catalog.py b/src/export/catalog.py\n"
    "--- a/src/export/catalog.py\n+++ b/src/export/catalog.py\n"
    "@@ -1 +1,2 @@\n def export(rows):\n+    return len(rows)\n"
)
TEST_DIFF = (
    "diff --git a/tests/test_catalog.py b/tests/test_catalog.py\n"
    "--- a/tests/test_catalog.py\n+++ b/tests/test_catalog.py\n"
    "@@ -1 +1,5 @@\n+@pytest.mark.parametrize('n', [0, 1, 5])\n"
    "+def test_export(n):\n"
    "+    got = export(list(range(n)))\n"
    "+    assert got == n\n"
)
DOC_DIFF = (
    "diff --git a/docs/export.md b/docs/export.md\n"
    "--- a/docs/export.md\n+++ b/docs/export.md\n"
    "@@ -1 +1,2 @@\n # Export\n+Counts exported rows.\n"
)


def _seed_read(cfg, number, head, verdict_word="PASS", family="gemini", kind="gemini",
               change="c1", diff=CODE_DIFF + TEST_DIFF, real="", at=100, suffix="", raw_answer=None):
    name = f"outside-{number}-{head[:9]}{suffix}"
    d = cfg.path("runs", name)
    d.mkdir(parents=True, exist_ok=True)
    (d / "diff.patch").write_text(diff, encoding="utf-8")
    (d / outsideread.META).write_text(json.dumps({
        "pr": str(number), "head": head, "base": "0" * 40, "change": change,
        "family": family, "kind": kind, "real": real, "at": at,
    }), encoding="utf-8")
    if raw_answer is not None:
        (d / "last.md").write_text(raw_answer, encoding="utf-8")
    elif verdict_word is not None:
        (d / "last.md").write_text(REPORT.format(head=head, verdict=verdict_word), encoding="utf-8")
    return d


def _git_cmd(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


def test_off_by_default_and_docs_or_tests_alone_need_no_read(cfg):
    d = {"head": H1[:11], "head_oid": H1, "base": "main", "files": PROD, "body": "Built by: claude\n"}
    assert config.DEFAULTS["ships"]["outside_read"] is False
    assert outsideread.check(cfg, "42", d, None) == []
    cfg["ships"]["outside_read"] = True
    assert outsideread.check(cfg, "42", {**d, "files": ["docs/guide.md", "tests/test_a.py"]}, None) == []


@pytest.mark.parametrize("path, want", [
    ("src/app.py", True),
    ("db/migrations/010_init.sql", True),
    ("tests/__snapshots__/app.snap", True),
    ("skills/review/SKILL.md", True),
    ("prompts/system.md", True),
    ("templates/brief.md", True),
    ("CLAUDE.md", True),
    ("AGENTS.md", True),
    ("guides/agent.md", True),
    ("docs/guide.md", False),
    ("README.md", False),
    ("tests/test_app.py", False),
    ("src/app.test.ts", False),
])
def test_judged_covers_behaviour_files_and_skips_plain_docs_and_tests(path, want):
    assert outsideread.judged(path, {"agent_text_paths": [r"^guides/"]}) is want


def test_tests_intact_keeps_pass_for_benign_edits_and_fails_on_every_weakening():
    base = CODE_DIFF + TEST_DIFF
    # Benign: shifted hunk header (merge of main), extra plain docs, extra assertion, brand-new test file with docstring + helper return
    assert outsideread.judged_lines(base, {}) == outsideread.judged_lines(base.replace("@@ -1 +1,2 @@", "@@ -20 +20,2 @@") + DOC_DIFF, {})
    assert outsideread.tests_intact(base, base.replace("@@ -1 +1,5 @@", "@@ -9 +9,5 @@") + DOC_DIFF, {})
    appended = base + "+    assert isinstance(got, int)\n"
    assert outsideread.tests_intact(base, appended, {})
    new_test_file = (
        base + "diff --git a/tests/test_more.py b/tests/test_more.py\nnew file mode 100644\n"
        "--- /dev/null\n+++ b/tests/test_more.py\n@@ -0,0 +1,5 @@\n"
        '+"""Extra export tests."""\n+def _rows():\n+    return [1, 2]\n'
        "+def test_more():\n+    assert export(_rows()) == 2\n"
    )
    assert outsideread.tests_intact(base, new_test_file, {})

    # Weakening edits that MUST fail tests_intact (even when assertion count stays identical!)
    weakenings = [
        # 1. Weakening an assertion in place (same count!)
        base.replace("+    assert got == n\n", "+    assert True\n"),
        # 2. Deleting an assertion
        base.replace("+    assert got == n\n", ""),
        # 3. Shrinking parametrize cases (same assertion count!)
        base.replace("[0, 1, 5]", "[0]"),
        # 4. Deleting a pre-existing assertion while adding a dummy assertion (same net count!)
        base + "@@ -20,2 +24,2 @@\n-    assert old_invariant()\n+    assert True\n",
        # 5. Adding skip / xfail / only / ignore / exit markers
        base.replace("+def test_export(n):\n", "+@pytest.mark.skip\n+def test_export(n):\n"),
        base.replace("+def test_export(n):\n", "+@pytest.mark.xfail\n+def test_export(n):\n"),
        base + "+pytestmark = pytest.mark.skip\n",
        base + "+test.only('trivial', () => {})\n",
        base + "+t.Skip('later')\n",
        base + "+#[ignore]\n",
        base + "+pytest.exit('stop')\n",
        # 6. Early return inserted inside added test before its assertion
        base.replace("+    got = export(list(range(n)))\n", "+    return\n+    got = export(list(range(n)))\n"),
        # 7. Early return inserted into a pre-existing test function on main (no new def in hunk)
        base + "@@ -40,2 +44,3 @@\n def test_existing():\n+    return\n     assert existing()\n",
        # 8. Unbalanced multi-line comment wrapping tests
        base + '+"""\n',
        base + "+/*\n",
        # 9. Deleting or renaming a test file
        base + "diff --git a/tests/test_old.py b/tests/test_old.py\ndeleted file mode 100644\n--- a/tests/test_old.py\n+++ /dev/null\n",
        base + "diff --git a/tests/test_old.py b/tests/helper_old.py\nrename from tests/test_old.py\nrename to tests/helper_old.py\n",
    ]
    for idx, bad in enumerate(weakenings):
        assert not outsideread.tests_intact(base, bad, {}), f"weakening #{idx + 1} was not caught"

    # Snapshot and binary judged edits are caught by judged_lines
    snap_old = base + "diff --git a/tests/__snapshots__/a.snap b/tests/__snapshots__/a.snap\n@@ -1 +1 @@\n-old\n+new\n"
    snap_new = base + "diff --git a/tests/__snapshots__/a.snap b/tests/__snapshots__/a.snap\n@@ -1 +1 @@\n-old\n+weak\n"
    assert outsideread.judged_lines(snap_old, {}) != outsideread.judged_lines(snap_new, {})
    bin_old = base + "diff --git a/src/a.bin b/src/a.bin\nindex 111..222 100644\nBinary files a/src/a.bin and b/src/a.bin differ\n"
    bin_new = base + "diff --git a/src/a.bin b/src/a.bin\nindex 111..333 100644\nBinary files a/src/a.bin and b/src/a.bin differ\n"
    assert outsideread.judged_lines(bin_old, {}) != outsideread.judged_lines(bin_new, {})


def test_builder_lab_detection_and_cross_lab_selection_and_retired(cfg):
    cfg["runs"]["kinds"]["gemini"] = {"model": "", "cmd": "gemini {prompt_file}"}
    cfg["roles"]["rev-gemini"] = {"kind": "gemini", "model": "", "effort": "high"}
    cfg["roles"]["rev-codex"] = {"kind": "codex", "model": "", "effort": "high"}
    cfg["ships"]["outside_read_readers"] = ["rev-gemini", "rev-codex"]
    write_threads(cfg, [["builder-a", "ba", "claude"], ["builder-b", "bb", "codex"]])

    # Built by: takes precedence over thread and branch
    assert outsideread.builder_families(cfg, {"body": "Built by: Gemini (cli)\n", "head_ref": "claude/x"}, owner="builder-a") == {"gemini"}
    assert [r[3] for r in outsideread.candidate_readers(cfg, {"gemini"})] == ["codex"]
    assert [r[3] for r in outsideread.candidate_readers(cfg, {"codex"})] == ["gemini"]
    assert [r[3] for r in outsideread.candidate_readers(cfg, {"claude"})] == ["gemini", "codex"]
    # Multiple builder families exclude all of them
    assert outsideread.builder_families(cfg, {"body": "Built by: Claude and Codex\n"}) == {"claude", "codex"}
    assert [r[3] for r in outsideread.candidate_readers(cfg, {"claude", "codex"})] == ["gemini"]
    # Explicit unknown Built by: does NOT fall back to thread or branch
    assert outsideread.builder_families(cfg, {"body": "Built by: mystery\n", "head_ref": "claude/x"}, owner="builder-a") == set()
    # Owner thread from threads.tsv when no Built by:
    assert outsideread.builder_families(cfg, {"body": "Summary\n", "head_ref": "fix/x"}, owner="builder-b") == {"codex"}
    # Branch fallback only when neither Built by: nor owner thread resolved
    assert outsideread.builder_families(cfg, {"body": "Summary\n", "head_ref": "gemini/cleanup"}) == {"gemini"}
    assert outsideread.builder_families(cfg, {"body": "Summary\n", "head_ref": "fix/plain"}) == set()
    # Retired family is never picked as a reader
    cfg["spec_review"]["retired"] = ["gemini"]
    assert [r[3] for r in outsideread.candidate_readers(cfg, {"claude"})] == ["codex"]
    assert outsideread.candidate_readers(cfg, {"codex"}) == []


def test_no_waivers_failure_modes_same_lab_pass_and_reread(cfg, monkeypatch):
    cfg["ships"]["outside_read"] = True
    cfg["runs"]["kinds"]["gemini"] = {"model": "", "cmd": "gemini {prompt_file}"}
    monkeypatch.setattr(threads, "windows", lambda s: ["home"])

    class DiffGit:
        def __init__(self, head=H1, diff=CODE_DIFF + TEST_DIFF, change="c1"):
            self.head, self.diff, self.change = head, diff, change

        def pr_diff(self, n, base):
            return {"head": self.head, "base": "0" * 40, "change": self.change, "diff": self.diff, "stat": "stat\n"}

    d = {"head": H1[:11], "head_oid": H1, "base": "main", "files": PROD, "title": "Export rows",
         "body": "Final read: cleared by router #1\nSize cleared by: arch #2\nBuilt by: claude\nReal run: Staging, 10 rows, 10 exported\n"}

    # Body waiver lines never let an unread PR pass
    out = outsideread.check(cfg, "42", d, DiffGit(), start=False)
    assert out == ["BLOCK: not read: no outside read for this code yet"]

    # A PASS by the builder's own lab is rejected, never passed
    _seed_read(cfg, "42", H1, verdict_word="PASS", family="claude", kind="claude")
    out_same = outsideread.check(cfg, "42", d, DiffGit(), start=False)
    assert out_same[0].startswith("BLOCK: not read: previous pass was by claude")

    # A valid PASS by another lab passes and prints the 3 answers
    _seed_read(cfg, "42", H1, verdict_word="PASS", family="gemini", kind="gemini", real="Staging, 10 rows, 10 exported", at=200, suffix="-2")
    out_ok = outsideread.check(cfg, "42", d, DiffGit(), start=False)
    assert out_ok[0] == "OUTSIDE READ PASS" and len(out_ok) == 4 and not any(x.startswith("BLOCK") for x in out_ok)

    # Weakening Real run: after PASS invalidates it
    d_weak_real = {**d, "body": d["body"].replace("Staging, 10 rows, 10 exported", "Synthetic fixture only")}
    assert outsideread.check(cfg, "42", d_weak_real, DiffGit(), start=False)[0].startswith("BLOCK: not read: 'Real run:' changed")

    # Failure modes all say 'not read', never 'pass'
    for suffix, raw in (("-3", None), ("-4", "# NO REPORT: fallback written by the watcher\n"),
                        ("-5", REPORT.format(head=H2, verdict="PASS")), ("-6", f"{H1}\n\nPASS, mostly\n")):
        _seed_read(cfg, "43", H1, verdict_word=None, raw_answer=raw, at=100 + len(suffix), suffix=suffix)
        res = outsideread.check(cfg, "43", d, DiffGit(), start=True)
        assert res[0].startswith("BLOCK: not read:") and "PASS" not in res[0]
        shutil.rmtree(cfg.path("runs", f"outside-43-{H1[:9]}{suffix}"))

    # Live running window reports 'still running'
    _seed_read(cfg, "44", H1, verdict_word=None)
    monkeypatch.setattr(threads, "windows", lambda s: ["home", f"run-outside-44-{H1[:9]}"])
    assert "still running" in outsideread.check(cfg, "44", d, DiffGit(), start=True)[0]

    # Once the window disappears without last.md, plain ready reports 'not read' (no loop), while reread=True retries
    monkeypatch.setattr(threads, "windows", lambda s: ["home"])
    assert "ended without writing last.md" in outsideread.check(cfg, "44", d, DiffGit(), start=True)[0]
    launched = []
    monkeypatch.setattr(runs, "launch", lambda *a, **k: launched.append(a[1]) or (cfg.path("runs", a[2]).mkdir(parents=True) or "ok"))
    res_retry = outsideread.check(cfg, "44", d, DiffGit(), start=True, reread=True)
    assert res_retry[0].startswith("BLOCK: not read yet: started outside read") and launched == ["codex"]


def test_hold_rereads_on_new_real_run_and_max_reads_counts_non_pass_only_and_fallback(cfg, monkeypatch):
    cfg["ships"]["outside_read"] = True
    cfg["runs"]["kinds"]["gemini"] = {"model": "", "cmd": "gemini {prompt_file}"}
    cfg["ships"]["outside_read_readers"] = ["gemini", "codex"]
    monkeypatch.setattr(threads, "windows", lambda s: ["home"])
    d = {"head": H1[:11], "head_oid": H1, "base": "main", "files": PROD, "title": "Export",
         "body": "Built by: claude\nReal run: old run\n"}

    class DiffGit:
        def pr_diff(self, n, base):
            return {"head": H1, "base": "0" * 40, "change": "c1", "diff": CODE_DIFF + TEST_DIFF, "stat": "s\n"}

    # HOLD blocks while Real run: is unchanged
    _seed_read(cfg, "50", H1, verdict_word="HOLD", real="old run", at=10)
    res_hold = outsideread.check(cfg, "50", d, DiffGit(), start=True)
    assert res_hold[0] == "OUTSIDE READ HOLD" and any("says HOLD" in x for x in res_hold)

    # New Real run: triggers a fresh read; if gemini fails to launch, falls back to codex (another lab!)
    tried = []

    def fake_launch(c, kind, name, *a, **kw):
        tried.append(kind)
        if kind == "gemini":
            raise subprocess.CalledProcessError(2, "tmux", stderr="gemini quota low")
        c.path("runs", name).mkdir(parents=True)
        return "ok"

    monkeypatch.setattr(runs, "launch", fake_launch)
    d_new_real = {**d, "body": "Built by: claude\nReal run: Staging, 12 real invoices, 12 exported\n"}
    res = outsideread.check(cfg, "50", d_new_real, DiffGit(), start=True)
    assert res[0].startswith("BLOCK: not read yet: started") and tried == ["gemini", "codex"]

    # Codex-built PR NEVER falls back to codex when gemini fails!
    tried.clear()
    d_codex = {**d, "body": "Built by: codex\nReal run: Staging, 12 real invoices, 12 exported\n"}
    res_no_same = outsideread.check(cfg, "51", d_codex, DiffGit(), start=True)
    assert res_no_same[0].startswith("BLOCK: not read: could not start outside read: gemini quota low") and tried == ["gemini"]

    # PASS reads do not count toward MAX_READS, whereas 3 HOLDs stop new reads
    h4 = "4" * 40
    for i, word in enumerate(("HOLD", "PASS", "PASS"), 1):
        _seed_read(cfg, "52", str(i) * 40, verdict_word=word, change=f"x{i}", at=i)
    tried.clear()
    assert outsideread.check(cfg, "52", {**d, "head": h4[:11], "head_oid": h4},
                             type("G", (), {"pr_diff": lambda self, n, b: {"head": h4, "base": "0" * 40, "change": "x9", "diff": CODE_DIFF.replace("len", "sum") + TEST_DIFF, "stat": "s"}})(),
                             start=True)[0].startswith("BLOCK: not read yet: started")
    for i in range(1, 4):
        _seed_read(cfg, "53", str(i) * 40, verdict_word="HOLD", change=f"y{i}", at=i)
    res_cap = outsideread.check(cfg, "53", {**d, "head": h4[:11], "head_oid": h4},
                                type("G", (), {"pr_diff": lambda self, n, b: {"head": h4, "base": "0" * 40, "change": "y9", "diff": CODE_DIFF + TEST_DIFF, "stat": "s"}})(),
                                start=True)
    assert "3 non-passing reads already" in res_cap[0]

    # Concurrency cap AT_ONCE stops starting another read while 3 are live
    live_names = []
    for prn in ("61", "62", "63"):
        folder = _seed_read(cfg, prn, H1, verdict_word=None)
        live_names.append(f"run-{folder.name}")
    monkeypatch.setattr(threads, "windows", lambda s: ["home", *live_names])
    res_busy = outsideread.check(cfg, "64", d, DiffGit(), start=True)
    assert "3 outside reads are already running" in res_busy[0]

    # Unreachable repo / moved head says 'not read', never 'pass'
    monkeypatch.setattr(threads, "windows", lambda s: ["home"])
    assert outsideread.check(cfg, "65", d, type("G", (), {"pr_diff": lambda self, n, b: None})(), start=True)[0].startswith("BLOCK: not read:")
    assert outsideread.check(cfg, "65", d, type("G", (), {"pr_diff": lambda self, n, b: {"head": H2, "base": "0" * 40, "change": "c", "diff": "", "stat": ""}})(), start=True)[0].startswith("BLOCK: not read: pull request head moved")


def test_gate_and_unasked_respect_outside_read_without_spawning_runs(cfg, monkeypatch):
    cfg["ships"].update({"outside_read": True, "open_unasked_after_hours": 6})
    con = ships.connect(cfg.db)
    t0, hour = dt.datetime.now(dt.UTC).replace(microsecond=0), dt.timedelta(hours=1)
    ships.unasked(con, type("E", (), {"open_prs": lambda self, a: [], "in_queue": lambda self, n: set()})(), cfg, at=t0)
    monkeypatch.setattr(threads, "windows", lambda s: ["home"])
    launched = []
    monkeypatch.setattr(runs, "launch", lambda *a, **k: launched.append(a))

    class Host:
        def __init__(self, head, change, diff):
            self.head, self.change, self.diff = head, change, diff

        def pr(self, n):
            return ("OPEN", self.head, None)

        def open_prs(self, author):
            return [{"number": 73, "title": "Export rows", "isDraft": False, "mergeStateStatus": "CLEAN",
                     "autoMergeRequest": None, "headRefOid": self.head, "files": [{"path": f} for f in PROD]}]

        def in_queue(self, numbers):
            return set()

        def ready(self, n, patches=False, known=None):
            return {"head": self.head[:11], "head_oid": self.head, "head_ref": "claude/export", "base": "main",
                    "draft": False, "merge": "CLEAN", "open_threads": 0, "checks": ["pass"], "files": PROD,
                    "title": "Export rows", "body": "Built by: claude\n"}

        def pr_diff(self, n, base):
            return {"head": self.head, "base": "0" * 40, "change": self.change, "diff": self.diff, "stat": "s\n"}

    host = Host(H1, "c1", CODE_DIFF + TEST_DIFF)
    bus.send(cfg.db, "router", "MERGE ASK #73 ready", "builder", at=t0 + hour)
    # No PASS yet -> unasked refuses to open on owner's list, and spawns nothing
    out_unasked = ships.unasked(con, host, cfg, notify=True, at=t0 + 8 * hour)
    assert "'ship ready' does not pass: not read:" in out_unasked[0] and launched == []

    # Seed valid PASS -> unasked opens, gate passes on H1 AND after base merge (H2, same judged + intact tests)
    _seed_read(cfg, "73", H1, verdict_word="PASS", family="gemini", kind="gemini", change="c1", diff=CODE_DIFF + TEST_DIFF)
    assert ships.unasked(con, host, cfg, notify=True, at=t0 + 8 * hour) == ["!! OPENED ON THE OWNER'S LIST: #73 (builder, asked 7 h ago)"]
    assert ships.gate(con, host, cfg) == ["ok   merge-73 #73"]
    host.head, host.change, host.diff = H2, "c2", (CODE_DIFF + TEST_DIFF).replace("@@ -1 +1,2 @@", "@@ -8 +8,2 @@") + DOC_DIFF
    assert ships.gate(con, host, cfg) == ["ok   merge-73 #73"] and launched == []

    # Weakening a test on H3 -> gate pulls the ask off the owner's list without launching a run
    host.head, host.change, host.diff = H3, "c3", CODE_DIFF + TEST_DIFF.replace("+    assert got == n\n", "+    assert True\n")
    assert ships.gate(con, host, cfg) == ["PULLED merge-73 #73"] and tracker.get(con, "merge-73")["tier"] == 0 and launched == []


def test_shipped_cli_end_to_end_with_standin_reviewer(tmp_path, monkeypatch):
    """End-to-end through bin/factory ship ready with real git and a stand-in reviewer."""
    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"), ("GIT_COMMITTER_NAME", "t"),
                 ("GIT_COMMITTER_EMAIL", "t@t"), ("GIT_CONFIG_GLOBAL", "/dev/null")):
        monkeypatch.setenv(k, v)

    origin, repo, home = tmp_path / "origin", tmp_path / "repo", tmp_path / "home"
    origin.mkdir(); home.mkdir()
    _git_cmd(origin, "init", "-q", "-b", "main")
    (origin / "src").mkdir(); (origin / "tests").mkdir()
    (origin / "src" / "calc.py").write_text("def total(xs):\n    return 0\n")
    (origin / "tests" / "test_calc.py").write_text("from src.calc import total\n")
    (origin / "README.md").write_text("# Calc\n")
    _git_cmd(origin, "add", ".")
    _git_cmd(origin, "commit", "-qm", "base")

    def push_pr(n, code, test, docs="# Calc\n", parent="main"):
        _git_cmd(origin, "checkout", "-q", "--detach", parent)
        (origin / "src" / "calc.py").write_text(code)
        (origin / "tests" / "test_calc.py").write_text(test)
        (origin / "README.md").write_text(docs)
        _git_cmd(origin, "add", ".")
        _git_cmd(origin, "commit", "-qm", f"pr {n}")
        sha = _git_cmd(origin, "rev-parse", "HEAD")
        _git_cmd(origin, "update-ref", f"refs/pull/{n}/head", sha)
        return sha

    head1 = push_pr(42, "def total(xs):\n    return sum(xs)\n",
                    "from src.calc import total\ndef test_total():\n    assert total([2, 3]) == 5\n")
    _git_cmd(tmp_path, "clone", "-q", str(origin), str(repo))

    # Stand-in reviewer verifies git show works on both HEADSHA and BASESHA, then writes PASS/HOLD/GARBAGE or crashes
    mode_file, seen_file = tmp_path / "reviewer_mode.txt", tmp_path / "reviewer_seen.log"
    mode_file.write_text("PASS")
    standin = tmp_path / "standin.py"
    standin.write_text(
        f"#!{sys.executable}\n"
        "import pathlib, re, subprocess, sys\n"
        "task_dir = pathlib.Path(sys.argv[1])\n"
        "prompt = (task_dir / 'prompt.md').read_text()\n"
        "head, base = re.findall(r'git show ([0-9a-f]{40}):path', prompt)\n"
        f"with open({str(seen_file)!r}, 'a') as fh:\n    fh.write(f'{{task_dir.name}} {{head}}\\n')\n"
        f"mode = pathlib.Path({str(mode_file)!r}).read_text().strip()\n"
        "if mode == 'CRASH':\n    sys.exit(1)\n"
        "if mode == 'GARBAGE':\n    (task_dir / 'last.md').write_text('tool crashed halfway\\n'); sys.exit(0)\n"
        "assert (task_dir / 'diff.patch').is_file() and (task_dir / 'body.md').is_file()\n"
        "assert 'return sum(xs)' in subprocess.check_output(['git', 'show', f'{head}:src/calc.py'], text=True)\n"
        "assert 'return 0' in subprocess.check_output(['git', 'show', f'{base}:src/calc.py'], text=True)\n"
        "(task_dir / 'last.md').write_text(f'{head}\\n\\n1. **Why was it so?** Only adds sum. FINE\\n\\n2. **Smallest?** Yes. FINE\\n\\n3. **Real run?** Verified. FINE\\n\\n{mode}\\n')\n"
    )
    standin.chmod(standin.stat().st_mode | stat.S_IEXEC)

    # Stand-in tmux executes new-window's command directly in the repo workdir (and can fail launch on demand)
    tmux_fail = tmp_path / "tmux_fail"
    tmux_err = tmp_path / "tmux_err.log"
    tmux = tmp_path / "tmux"
    tmux.write_text(
        f"#!{sys.executable}\n"
        "import pathlib, subprocess, sys\n"
        "a = sys.argv[1:]\n"
        "if a[0] == 'list-windows':\n    print('home')\n"
        "elif a[0] == 'new-window':\n"
        f"    if pathlib.Path({str(tmux_fail)!r}).exists():\n        print('tmux launch failed', file=sys.stderr); sys.exit(1)\n"
        "    cwd = a[a.index('-c') + 1] if '-c' in a else None\n"
        "    r = subprocess.run(['/bin/sh', '-c', a[-1]], cwd=cwd, capture_output=True, text=True)\n"
        f"    if r.returncode:\n        pathlib.Path({str(tmux_err)!r}).write_text(f'rc={{r.returncode}}\\n{{r.stdout}}\\n{{r.stderr}}')\n"
    )
    tmux.chmod(tmux.stat().st_mode | stat.S_IEXEC)

    state_file = tmp_path / "gh_state.json"

    def set_pr(head, body="Built by: claude\n", files=None):
        state_file.write_text(json.dumps({
            "head": head, "body": body, "files": files or ["src/calc.py", "tests/test_calc.py"],
        }))

    gh = tmp_path / "gh"
    gh.write_text(
        f"#!{sys.executable}\n"
        "import json, pathlib, sys\n"
        f"st = json.loads(pathlib.Path({str(state_file)!r}).read_text())\n"
        "a = sys.argv[1:]\n"
        "if a[:2] == ['repo', 'view']:\n    print('acme/calc')\n"
        "elif a[:2] == ['api', 'graphql']:\n"
        "    print(json.dumps({'data': {'repository': {'pullRequest': {\n"
        "        'state': 'OPEN', 'title': 'Sum inputs', 'body': st['body'], 'bodyHTML': '<p>ok</p>',\n"
        "        'mergeable': 'MERGEABLE', 'headRefOid': st['head'], 'headRefName': 'feat/sum', 'baseRefName': 'main',\n"
        "        'isDraft': False, 'mergeStateStatus': 'CLEAN', 'reviewThreads': {'nodes': []}}}}}))\n"
        "elif a[:2] == ['pr', 'checks']:\n    print('[{\"name\": \"ci\", \"bucket\": \"pass\", \"link\": \"\"}]')\n"
        "elif a[0] == 'api' and '--paginate' in a:\n    print('\\n'.join(st['files']))\n"
    )
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)

    (home / "factory.toml").write_text(
        f"[ships]\nrepo = {str(repo)!r}\noutside_read = true\noutside_read_readers = ['gemini']\n"
        f"[runs.kinds.gemini]\ncmd = '{sys.executable} {standin} {{task_dir}}'\n"
    )

    env = {**os.environ, "FACTORY_HOME": str(home), "FACTORY_PYTHON": sys.executable,
           "FACTORY_SESSION": "sf-outside-test", "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    env.pop("TMUX", None)

    def run_cli(*args):
        return subprocess.run([str(ROOT / "bin" / "factory"), *args], capture_output=True, text=True, env=env)

    # 1. Passed change goes through (and records review_key=none so review-rounds ignores it)
    set_pr(head1)
    r1 = run_cli("ship", "ready", "42")
    assert r1.returncode == 1 and "BLOCK: not read yet: started outside read" in r1.stdout, r1.stdout + r1.stderr
    assert (home / "runs" / f"outside-42-{head1[:9]}" / "review_key").read_text().strip() == "none"
    r2 = run_cli("ship", "ready", "42")
    assert r2.returncode == 0 and "OUTSIDE READ PASS" in r2.stdout, r2.stdout + r2.stderr + (tmux_err.read_text() if tmux_err.exists() else "")

    # 1b. Base-branch merge and plain doc edit keep the PASS without starting a second run
    _git_cmd(origin, "checkout", "-q", "main")
    (origin / "CHANGELOG.md").write_text("# Changes\n")
    _git_cmd(origin, "add", "."); _git_cmd(origin, "commit", "-qm", "main moved")
    _git_cmd(origin, "checkout", "-q", "--detach", head1)
    _git_cmd(origin, "merge", "-q", "--no-edit", "main")
    (origin / "README.md").write_text("# Calc\nSums a list.\n")
    _git_cmd(origin, "add", "README.md"); _git_cmd(origin, "commit", "-qm", "docs")
    head_merged = _git_cmd(origin, "rev-parse", "HEAD")
    _git_cmd(origin, "update-ref", "refs/pull/42/head", head_merged)
    set_pr(head_merged, files=["src/calc.py", "tests/test_calc.py", "README.md"])
    runs_before = len(seen_file.read_text().splitlines())
    r_doc = run_cli("ship", "ready", "42")
    assert r_doc.returncode == 0 and "OUTSIDE READ PASS" in r_doc.stdout
    assert len(seen_file.read_text().splitlines()) == runs_before

    # 2. Changed product code is read again
    head2 = push_pr(42, "def total(xs):\n    return sum(xs) + 1\n",
                    "from src.calc import total\ndef test_total():\n    assert total([2, 3]) == 5\n")
    set_pr(head2)
    r3 = run_cli("ship", "ready", "42")
    assert r3.returncode == 1 and "started outside read" in r3.stdout
    assert run_cli("ship", "ready", "42").returncode == 0

    # 3. An edit that weakens a test (same assertion count!) is read again
    head3 = push_pr(42, "def total(xs):\n    return sum(xs) + 1\n",
                    "from src.calc import total\ndef test_total():\n    assert True\n")
    set_pr(head3)
    r4 = run_cli("ship", "ready", "42")
    assert r4.returncode == 1 and "started outside read" in r4.stdout
    assert run_cli("ship", "ready", "42").returncode == 0

    # 4. The builder's own lab is NEVER the reader
    head_self = push_pr(43, "def total(xs):\n    return sum(xs)\n",
                        "from src.calc import total\ndef test_total():\n    assert total([1]) == 1\n")
    set_pr(head_self, body="Built by: gemini\n")
    runs_before = len(seen_file.read_text().splitlines())
    r_self = run_cli("ship", "ready", "43")
    assert r_self.returncode == 1 and "BLOCK: not read: no configured reader from a family other than gemini" in r_self.stdout
    assert len(seen_file.read_text().splitlines()) == runs_before

    # 5a. A reader that crashes without writing last.md says 'not read', never 'pass'
    head_fail = push_pr(44, "def total(xs):\n    return sum(xs)\n",
                        "from src.calc import total\ndef test_total():\n    assert total([1]) == 1\n")
    set_pr(head_fail, body="Built by: claude\n")
    mode_file.write_text("CRASH")
    r_crash1 = run_cli("ship", "ready", "44")
    assert r_crash1.returncode == 1 and "started outside read" in r_crash1.stdout
    r_crash2 = run_cli("ship", "ready", "44")
    assert r_crash2.returncode == 1 and "BLOCK: not read:" in r_crash2.stdout and "PASS" not in r_crash2.stdout

    # 5b. A reader that writes malformed output says 'not read', never 'pass'
    mode_file.write_text("GARBAGE")
    r_garb1 = run_cli("ship", "ready", "44", "--reread")
    assert r_garb1.returncode == 1 and "started outside read" in r_garb1.stdout
    r_garb2 = run_cli("ship", "ready", "44")
    assert r_garb2.returncode == 1 and "BLOCK: not read:" in r_garb2.stdout and "PASS" not in r_garb2.stdout

    # 5c. A reader that fails to launch says 'not read', never 'pass'
    tmux_fail.write_text("1")
    head_lfail = push_pr(45, "def total(xs):\n    return sum(xs)\n",
                         "from src.calc import total\ndef test_total():\n    assert total([1]) == 1\n")
    set_pr(head_lfail, body="Built by: claude\n")
    r_lfail = run_cli("ship", "ready", "45")
    assert r_lfail.returncode == 1 and "BLOCK: not read: could not start outside read" in r_lfail.stdout and "PASS" not in r_lfail.stdout
