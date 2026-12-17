"""Put pull request screenshots on the code host and print the tags to paste into its body.

Screenshot proof stopped when each thread had to make its own screenshots branch by hand, or linked local files
nobody could open. This is the one way: the images go to one branch (shots.branch) that holds images only, checked
out at shots.worktree, and each tag points at the commit, so it renders for anyone who can read the repo.

  factory shots PR IMAGE...

Refused: a name that is not png, jpg, webp or gif; any staged or unpushed file on the branch that is not an image;
a pre-push hook in that worktree (the branch must run no code). No person's or customer's name may show in an
image: the branch is shared. A script cannot read pixels, so that one is yours: use test data, crop or blur.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import time

from . import config as cfgmod

NAME = re.compile(r"^[A-Za-z0-9._-]+\.(?:png|jpe?g|webp|gif)$", re.IGNORECASE)


def git(wt: str, *args: str) -> str:
    return subprocess.run(["git", "-C", wt, *args], capture_output=True, text=True, check=True, timeout=120).stdout.strip()


def on_host(wt: str, br: str, rev: str) -> bool:
    return subprocess.run(["git", "-C", wt, "merge-base", "--is-ancestor", rev, f"origin/{br}"]).returncode == 0


def rebase(wt: str, br: str) -> None:
    """Put local screenshot commits on top of the host's branch, so a run never drops another thread's commit."""
    if subprocess.run(["git", "-C", wt, "rebase", "-q", "--autostash", f"origin/{br}"], capture_output=True, timeout=120).returncode:
        subprocess.run(["git", "-C", wt, "rebase", "--abort"], capture_output=True)
        raise SystemExit(f"could not rebase the local screenshot commits onto origin/{br}; nothing printed")


def slug(wt: str, cfg: dict) -> str:
    if cfg.get("slug"):
        return cfg["slug"]
    url = git(wt, "remote", "get-url", "origin")
    m = re.search(r"[:/]([\w.-]+/[\w.-]+?)(?:\.git)?$", url)
    if not m:
        raise SystemExit(f"cannot tell the repo from origin {url!r}; set shots.slug")
    return m.group(1)


def shots_dir(raw: str = "") -> str:
    """Normalized screenshot root folder shared by upload and proof."""
    return (raw or "").strip("/") or cfgmod.DEFAULTS["shots"]["dir"]


def upload(pr: str, images: list[str], cfg: dict) -> list[str]:
    wt, br, d = os.path.expanduser(cfg["worktree"]), cfg["branch"], shots_dir(cfg.get("dir", ""))
    if not pr.isdigit():
        raise SystemExit("usage: factory shots PR IMAGE...")
    seen_names: set[str] = set()
    for f in images:
        base = os.path.basename(f)
        if not NAME.match(base) or not os.path.isfile(f):
            raise SystemExit(f"not an image file this can use: {f}")
        if base.lower() in seen_names:
            raise SystemExit(f"duplicate image filename {base!r}: give each screenshot a distinct filename")
        seen_names.add(base.lower())
    if not wt or not os.path.isdir(wt):
        raise SystemExit(f"no screenshots worktree at {wt!r}: set shots.worktree, then git worktree add it on {br}")
    hook = subprocess.run(["git", "-C", wt, "rev-parse", "--git-path", "hooks/pre-push"], capture_output=True, text=True).stdout.strip()
    if hook and os.path.exists(os.path.join(wt, hook)):
        raise SystemExit(f"refused: {wt} has a pre-push hook; the screenshots branch must hold images only")
    # One lock for every worktree of the repo: with one lock per worktree, two threads pushed at once, one commit
    # stayed local, and a rerun with nothing new to stage printed tags for a commit the host never had.
    lock = os.path.join(os.path.abspath(os.path.join(wt, git(wt, "rev-parse", "--git-common-dir"))), "factory-shots.lock")
    while True:
        try:
            os.mkdir(lock)
            break
        except FileExistsError:
            time.sleep(1)
    try:
        git(wt, "fetch", "-q", "origin", br)
        staged = [x for x in git(wt, "diff", "--cached", "--name-only").splitlines() if x]
        if staged:
            raise SystemExit(f"refused: staged files already in {wt}; commit or unstage them first: {', '.join(staged[:5])}")
        ahead = git(wt, "log", "--format=", "--name-only", f"origin/{br}..HEAD").splitlines()
        other = [x for x in ahead if x and not NAME.match(os.path.basename(x))]
        if other:
            raise SystemExit(f"refused: files that are not images are unpushed on {br}: {', '.join(other[:5])}")
        rebase(wt, br)
        dest = os.path.join(wt, d, pr)
        os.makedirs(dest, exist_ok=True)
        targets = []
        for f in images:
            shutil.copy(f, dest)
            targets.append(os.path.join(d, pr, os.path.basename(f)))
        git(wt, "add", "--", *targets)
        staged = [x for x in git(wt, "diff", "--cached", "--name-only").splitlines() if x]
        if staged:
            git(wt, "commit", "-q", "-m", f"Screenshots for #{pr}")
        # Push whenever the host lacks HEAD, even with nothing new staged; a rejected push is rebased and retried.
        for _ in range(3):
            if on_host(wt, br, "HEAD"):
                break
            if subprocess.run(["git", "-C", wt, "push", "-q", "origin", f"HEAD:{br}"], capture_output=True, timeout=120).returncode:
                git(wt, "fetch", "-q", "origin", br)
                rebase(wt, br)
            else:
                git(wt, "fetch", "-q", "origin", br)
        sha, repo = git(wt, "rev-parse", "HEAD"), slug(wt, cfg)
        git(wt, "fetch", "-q", "origin", br)
        if not on_host(wt, br, sha):
            raise SystemExit(f"origin/{br} does not hold {sha[:12]} after 3 tries; no tags printed (they would not render)")
    finally:
        os.rmdir(lock)
    return [f'<img src="https://github.com/{repo}/blob/{sha}/{d}/{pr}/{os.path.basename(f)}?raw=true" width="480" '
            f'alt="{os.path.basename(f)}">' for f in images]


def main(argv=None, cfg=None) -> int:
    cfg = cfg or cfgmod.load()
    p = argparse.ArgumentParser(prog="factory shots", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("pr")
    p.add_argument("images", nargs="+")
    a = p.parse_args(argv)
    print("\n".join(upload(a.pr.lstrip("#"), a.images, cfg["shots"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
