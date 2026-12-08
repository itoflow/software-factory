import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(home, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("FACTORY_")}
    env["FACTORY_HOME"] = str(home)
    return subprocess.run([str(ROOT / "bin" / "factory"), *args], capture_output=True, text=True, env=env)


def test_end_to_end_through_the_shim(tmp_path):
    home = tmp_path / "h"
    assert run(home, "init").returncode == 0
    assert (home / "factory.toml").exists() and (home / "threads.tsv").exists()
    assert run(home, "track", "--who", "router", "add", "q", "--title", "Q", "--tier", "1", "--ask", "Name it?").returncode == 0
    assert "Name it?" in run(home, "attention").stdout
    r = run(home, "bus", "send", "builder", "go", "--from", "router", "--row", "q")
    assert r.returncode == 0, r.stderr
    assert "builder\t1 unread" in run(home, "bus", "who").stdout
    assert run(home, "nope").returncode == 2
    helptext = run(home, "--help").stdout
    assert "factory track" in helptext and all(f"factory {c}" in helptext for c in ("said", "pre-ready", "ps", "runs --headless"))
    assert run(home, "ps", "no-such-command-name").stdout.count("\n") == 1
    assert run(home, "ps", "--secrets", "no-such-command-name").stdout.count("\n") == 1
    assert run(home, "runs").returncode == 2
