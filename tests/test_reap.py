import subprocess
import time

import pytest

from factory import reap


def sh(cwd, *args):
    subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main", *args],
                   cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                 "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}.items():
        monkeypatch.setenv(k, v)
    origin, main = tmp_path / "origin.git", tmp_path / "main"
    sh(tmp_path, "init", "--bare", str(origin))
    sh(tmp_path, "clone", str(origin), str(main))
    (main / "a.txt").write_text("a")
    sh(main, "add", "."); sh(main, "commit", "-m", "a"); sh(main, "push", "-q", "origin", "HEAD:main")
    for name in ("merged", "dirty", "unpushed", "open", "busy"):
        sh(main, "worktree", "add", "-q", "-b", name, str(tmp_path / name))
        (tmp_path / name / f"{name}.txt").write_text(name)
        sh(tmp_path / name, "add", "."); sh(tmp_path / name, "commit", "-q", "-m", name)
        if name != "unpushed":
            sh(tmp_path / name, "push", "-q", "origin", name)
    (tmp_path / "dirty" / "scratch.txt").write_text("x")
    return main


def prs(repo, branch):
    return {"open": ["OPEN"]}.get(branch, ["MERGED"])


def test_reap_keeps_anything_in_use_or_unsaved(cfg, repo, tmp_path):
    busy = {(tmp_path / "busy" / "sub").resolve()}
    out = reap.reap(cfg, [repo], prs_fn=prs, busy_fn=lambda: busy)
    lines = {line.split()[-1] if line.startswith("WOULD") else line.split(":")[0].split()[-1]: line for line in out}
    assert lines[str(tmp_path / "merged")].startswith("WOULD REMOVE")
    assert "local changes" in lines[str(tmp_path / "dirty")]
    assert "HEAD is on no remote branch" in lines[str(tmp_path / "unpushed")]
    assert "open pull request" in lines[str(tmp_path / "open")]
    assert "in use" in lines[str(tmp_path / "busy")]
    assert (tmp_path / "merged").is_dir()


def test_apply_removes_only_the_safe_one(cfg, repo, tmp_path):
    out = reap.reap(cfg, [repo], apply=True, prs_fn=prs, busy_fn=set)
    assert any(x.startswith(f"REMOVED {tmp_path / 'merged'}") for x in out)
    assert not (tmp_path / "merged").exists()
    assert all((tmp_path / n).is_dir() for n in ("dirty", "unpushed", "open"))


def test_no_pull_request_waits_for_age(cfg, repo, tmp_path):
    none = lambda r, b: []  # noqa: E731
    out = reap.reap(cfg, [repo], prs_fn=none, busy_fn=set)
    assert any("no pull request and a commit in the last 7 days" in x for x in out)
    out = reap.reap(cfg, [repo], prs_fn=none, busy_fn=set, now=time.time() + 8 * 86400)
    assert any(x.startswith("WOULD REMOVE") and x.endswith("merged") for x in out)
