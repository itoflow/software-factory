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
    # refusal must not reset the caller's staged index
    assert subprocess.run(["git", "-C", str(wt), "status", "--porcelain"], capture_output=True, text=True).stdout.startswith("A  x.py")
    sh("git", "-C", str(wt), "reset", "-q")
    (wt / "hooks").mkdir()
    (wt / "hooks" / "pre-push").write_text("#!/bin/sh\n")
    sh("git", "-C", str(wt), "config", "core.hooksPath", "hooks")
    with pytest.raises(SystemExit, match="pre-push"):
        shots.upload("7", [str(shot)], cfg)


def test_stages_only_the_selected_images(tmp_path):
    cfg, wt, shot = setup(tmp_path)
    (wt / "pr-shots" / "7").mkdir(parents=True)
    (wt / "pr-shots" / "7" / "uncropped.png").write_bytes(b"draft")
    shots.upload("7", [str(shot)], cfg)
    committed = subprocess.run(["git", "-C", str(wt), "show", "--name-only", "--format=", "HEAD"],
                               capture_output=True, text=True).stdout.splitlines()
    assert committed == ["pr-shots/7/walk.png"]
    assert (wt / "pr-shots" / "7" / "uncropped.png").exists()


def test_refuses_duplicate_image_basenames(tmp_path):
    cfg, _wt, shot = setup(tmp_path)
    sub = tmp_path / "after"
    sub.mkdir()
    dup = sub / "walk.png"
    dup.write_bytes(b"other")
    with pytest.raises(SystemExit, match="duplicate image filename"):
        shots.upload("7", [str(shot), str(dup)], cfg)


def test_refuses_a_push_hook_at_the_default_path(tmp_path):
    cfg, wt, shot = setup(tmp_path)
    hook = wt / ".git" / "hooks" / "pre-push"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    with pytest.raises(SystemExit, match="pre-push"):
        shots.upload("7", [str(shot)], cfg)


def on_host(remote, sha):
    return subprocess.run(["git", "--git-dir", str(remote), "merge-base", "--is-ancestor", sha, "pr-screenshots"]).returncode == 0


def test_a_commit_left_local_is_pushed_and_another_threads_commit_survives(tmp_path):
    cfg, wt, shot = setup(tmp_path)
    remote = tmp_path / "remote.git"
    (wt / "pr-shots" / "5").mkdir(parents=True)
    (wt / "pr-shots" / "5" / "walk.png").write_bytes(b"png")
    sh("git", "-C", str(wt), "add", "pr-shots")
    sh("git", "-C", str(wt), "commit", "-q", "-m", "push never happened")
    other = tmp_path / "other"
    sh("git", "clone", "-q", "-b", "pr-screenshots", str(remote), str(other))
    (other / "b.png").write_bytes(b"b")
    sh("git", "-C", str(other), "add", "b.png")
    sh("git", "-C", str(other), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "other")
    sh("git", "-C", str(other), "push", "-q", "origin", "pr-screenshots")
    theirs = subprocess.run(["git", "-C", str(other), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    tags = shots.upload("5", [str(shot)], cfg)   # same image: nothing new to stage
    sha = tags[0].split("/blob/")[1].split("/")[0]
    assert on_host(remote, sha) and on_host(remote, theirs)


def test_upload_with_trailing_slash_dir_normalizes_url_and_blocks_in_proof(tmp_path):
    from factory import proof
    cfg, _wt, shot = setup(tmp_path)
    cfg["dir"] = "ui-shots/"
    tags = shots.upload("41", [str(shot)], cfg)
    assert "/ui-shots/41/walk.png?raw=true" in tags[0] and "//" not in tags[0].split("https://", 1)[1]
    assert proof.borrowed("43", "## Local stack walk\n" + tags[0], {"own_screenshots": True}, shots_dir=cfg["dir"])[0].startswith(
        "BLOCK: screenshots taken for #41"
    )
    assert proof.borrowed("41", tags[0], {"own_screenshots": True}, shots_dir=cfg["dir"]) == []
