import subprocess

import pytest

from factory import shots


def sh(*args, cwd=None):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


def setup(tmp_path):
    remote, seed, wt = tmp_path / "remote.git", tmp_path / "seed", tmp_path / "wt"
    sh("git", "init", "-q", "--bare", str(remote))
    sh("git", "init", "-q", "-b", "pr-screenshots", str(seed))
    (seed / "README").write_text("images only\n")
    sh("git", "-C", str(seed), "add", "README")
    sh("git", "-C", str(seed), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "init")
    sh("git", "-C", str(seed), "push", "-q", str(remote), "pr-screenshots")
    sh("git", "clone", "-q", "-b", "pr-screenshots", str(remote), str(wt))
    sh("git", "-C", str(wt), "config", "user.name", "t")
    sh("git", "-C", str(wt), "config", "user.email", "t@t")
    sh("git", "-C", str(wt), "config", "commit.gpgsign", "false")   # a throwaway test repo, never pushed anywhere real
    shot = tmp_path / "walk.png"
    shot.write_bytes(b"png")
    return {"worktree": str(wt), "branch": "pr-screenshots", "dir": "pr-shots", "slug": "o/r"}, wt, shot


def test_uploads_and_prints_a_tag_pinned_to_the_commit(tmp_path):
    cfg, wt, shot = setup(tmp_path)
    tags = shots.upload("7", [str(shot)], cfg)
    sha = subprocess.run(["git", "-C", str(wt), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    assert tags == [f'<img src="https://github.com/o/r/blob/{sha}/pr-shots/7/walk.png?raw=true" width="480" alt="walk.png">']
    assert subprocess.run(["git", "-C", str(wt), "status", "-sb"], capture_output=True, text=True).stdout.startswith("## pr-screenshots...origin/pr-screenshots\n")


def test_refuses_code_on_the_branch_and_a_push_hook(tmp_path):
    cfg, wt, shot = setup(tmp_path)
    (wt / "x.py").write_text("x = 1\n")
    sh("git", "-C", str(wt), "add", "x.py")
    with pytest.raises(SystemExit, match="x.py"):
        shots.upload("7", [str(shot)], cfg)
    (wt / "hooks").mkdir()
    (wt / "hooks" / "pre-push").write_text("#!/bin/sh\n")
    sh("git", "-C", str(wt), "config", "core.hooksPath", "hooks")
    with pytest.raises(SystemExit, match="pre-push"):
        shots.upload("7", [str(shot)], cfg)
