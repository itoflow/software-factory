"""'ship ready' on a pull request the code host calls clean: checks that did not run, and today's base."""
import subprocess

import pytest

from factory import ships

CLEAN = {"head": "a", "base": "main", "draft": False, "merge": "CLEAN", "open_threads": 0, "checks": ["pass"]}


def run(name, bucket):
    return {"name": name, "bucket": bucket}


@pytest.mark.parametrize("runs, missed", [
    ([run("test", "pass"), run("lint", "pass")], None),
    ([run("test", "skipping"), run("lint", "pass")], "test (skipping)"),
    ([run("test", "pass")], "lint (never started)"),
    ([run("test", "pass"), run("lint", "cancel")], "lint (cancel)"),
    ([run("test", "pass"), run("lint", "pass"), run("extra", "cancel")], "extra (cancel)"),
    ([run("test", "pass"), run("test", "skipping"), run("lint", "pass"), run("extra", "skipping")], None),
])
def test_a_required_check_that_did_not_run_is_not_clean(runs, missed):
    lines, ok = ships.ready_report("1", {**CLEAN, "runs": runs, "required": {"test", "lint"}})
    assert ok is (missed is None)
    assert missed is None or f"BLOCK: checks that did not run on this head: {missed}." in lines[-1]


def test_unread_or_unnamed_required_checks_are_reported_as_not_checked():
    lines, ok = ships.ready_report("1", {**CLEAN, "required": None})
    assert not ok and lines[-1].startswith("BLOCK: not checked:")
    lines, ok = ships.ready_report("1", {**CLEAN, "required": set(), "runs": []})
    assert ok and lines[-1].startswith("NOTE: not checked:")
    lines, ok = ships.ready_report("1", {**CLEAN, "runs": [], "required": {"test"}})
    assert not ok and lines[-1] == "BLOCK: not checked: the code host reports no check on this head; main requires test"
    assert ships.ready_report("1", {**CLEAN, "draft": True, "required": {"test"}})[0][1:] == ["BLOCK: still a draft"]


@pytest.mark.parametrize("on", [False, True])
def test_ready_judges_required_checks_only_when_switched_on(cfg, capsys, on):
    class Host:
        def ready(self, n, patches=False, known=None):
            return {**CLEAN, "runs": [run("test", "skipping")]}

        def slug(self):
            return "o/r"

        def required(self, repo, branch):
            return {"test"}

    cfg["ships"]["required_checks_ran"] = on
    assert ships.main(["ready", "1"], cfg=cfg, git=Host()) == int(on)
    assert ("did not run" in capsys.readouterr().out) is on


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def clone(tmp_path, monkeypatch):
    """A clone whose origin has four pull requests, and a main that moved after they were opened."""
    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"), ("GIT_COMMITTER_NAME", "t"),
                 ("GIT_COMMITTER_EMAIL", "t@t"), ("GIT_CONFIG_GLOBAL", "/dev/null")):
        monkeypatch.setenv(k, v)
    origin, work = tmp_path / "origin", tmp_path / "clone"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    (origin / "shared.txt").write_text("one\n")
    git(origin, "add", ".")
    git(origin, "commit", "-qm", "base")
    for n, name, text in ((1, "one.txt", "fine\n"), (2, "shared.txt", "theirs\n"), (3, "three.txt", "BAD\n"), (4, "four.txt", "CRASH\n")):
        git(origin, "checkout", "-q", "--detach", "main")
        (origin / name).write_text(text)
        git(origin, "add", ".")
        git(origin, "commit", "-qm", f"pr {n}")
        git(origin, "update-ref", f"refs/pull/{n}/head", "HEAD")
    git(origin, "checkout", "-q", "main")
    (origin / "shared.txt").write_text("ours\n")
    git(origin, "commit", "-qam", "main moved")
    git(tmp_path, "clone", "-q", str(origin), str(work))
    return work


# Stands in for a repo's own gate: it reads the merged tree, and HEAD^ is today's base.
COMMAND = """grep -qs ours shared.txt || exit 9
if grep -qs CRASH *.txt; then echo "the linter is missing"; exit 127; fi
if git diff HEAD^ HEAD | grep -q BAD; then echo "rule 1 (baseline 0)"; echo "token=abc"; exit 1; fi"""


@pytest.mark.parametrize("number, command, said", [
    ("1", COMMAND, []),
    ("2", COMMAND, ["BLOCK: conflicts with today's main: shared.txt"]),
    ("2", "", ["BLOCK: conflicts with today's main: shared.txt"]),
    ("3", "", []),
    ("3", COMMAND, ["BLOCK: does not fit today's main: ships.try_merge_command failed on the merged tree", "  rule 1 (baseline 0)"]),
    ("4", COMMAND, ["NOTE: not checked against today's main: ships.try_merge_command exited 127", "  the linter is missing"]),
    ("8", COMMAND, ["NOTE: not checked against today's main: git fetch failed"]),
])
def test_the_merge_with_todays_base(clone, number, command, said):
    before = git(clone, "status", "--porcelain"), git(clone, "rev-parse", "HEAD")
    assert ships.Git(str(clone), "origin/main").try_merge(number, "main", command) == said
    assert git(clone, "for-each-ref", "refs/factory-try") == "" and len(git(clone, "worktree", "list").splitlines()) == 1
    assert (git(clone, "status", "--porcelain"), git(clone, "rev-parse", "HEAD")) == before


def test_a_folder_that_is_no_repository_is_not_checked(tmp_path):
    for repo in (tmp_path, tmp_path / "gone"):
        assert ships.Git(str(repo), "origin/main").try_merge("1", "main", "")[0].startswith("NOTE: not checked")


@pytest.mark.parametrize("number, on, code", [("2", True, 1), ("2", False, 0), ("4", True, 0)])
def test_ready_blocks_only_on_a_merge_that_does_not_fit(cfg, clone, number, on, code):
    class Host(ships.Git):
        def ready(self, n, patches=False, known=None):
            return dict(CLEAN)

    cfg["ships"].update({"try_merge": on, "try_merge_command": COMMAND})
    assert ships.main(["ready", number], cfg=cfg, git=Host(str(clone), "origin/main")) == code
