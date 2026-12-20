import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from factory import config


@pytest.fixture(autouse=True)
def no_secrets_in_env(monkeypatch):
    """A failing assertion can print an environment dict built from os.environ. No test needs a key, so none is there."""
    rx = re.compile(config.DEFAULTS["runs"]["strip_env"])
    for k in [k for k in os.environ if rx.search(k)]:
        monkeypatch.delenv(k)
    # Git reads GIT_CONFIG_KEY_<n> up to GIT_CONFIG_COUNT and stops with an error when one is missing: when the strip
    # took a key (it can carry a header with a token), drop the whole set, as pre-ready's ci_env adds one.
    if any(k.startswith("GIT_CONFIG_KEY_") for k in os.environ) is False and "GIT_CONFIG_COUNT" in os.environ:
        for k in [k for k in os.environ if k.startswith("GIT_CONFIG_")]:
            monkeypatch.delenv(k)


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    """A config whose home is a fresh temp folder, with no environment leaking in."""
    for k in ("FACTORY_HOME", "FACTORY_CONFIG", "FACTORY_DB", "FACTORY_WHO", "FACTORY_SESSION"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("FACTORY_HOME", str(tmp_path / "home"))
    c = config.load()
    c.home.mkdir(parents=True)
    c["watch"]["notify"] = False
    # Never search the real machine's transcripts.
    c["said"]["claude"] = str(tmp_path / "no-transcripts" / "claude" / "*.jsonl")
    c["said"]["codex"] = str(tmp_path / "no-transcripts" / "codex" / "**" / "*.jsonl")
    return c


def write_threads(cfg, rows):
    lines = ["# name\twindow\tagent\tmodel\teffort\tcwd\tsession_id\tbrief"]
    lines += ["\t".join(r) for r in rows]
    cfg.threads_file.write_text("\n".join(lines) + "\n")


IDLE_CLAUDE = "some output\n\n╭────╮\n│ ❯  │\n╰────╯\n  ? for shortcuts\n"
BUSY = "doing things\n✻ Working… (12s · esc to interrupt)\n❯ \n"
MENU = "Bash command\n  rm -rf build\nDo you want to proceed?\n❯ 1. Yes\n  2. No\n"
DRAFT = "output\n❯ half-typed message\n"
LIMIT = "You've hit your weekly limit · resets 9am\n❯ \n"
