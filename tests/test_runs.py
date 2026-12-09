import shutil
import subprocess

import pytest

from factory import runs


def test_build_command_strips_secret_env(cfg, tmp_path):
    env = {"GITHUB_TOKEN": "x", "MY_API_KEY": "y", "HOME": "/h", "PATH": "/bin"}
    cmd = runs.build_command(cfg, "codex", "/work", tmp_path, "high", "", environ=env)
    assert cmd.startswith("env -u GITHUB_TOKEN -u MY_API_KEY codex")
    assert "-u HOME" not in cmd and "-m " not in cmd
    assert "model_reasoning_effort=high" in cmd


def test_build_command_with_model(cfg, tmp_path):
    cmd = runs.build_command(cfg, "codex", "/work", tmp_path, "xhigh", "some-model", environ={})
    assert "-m some-model" in cmd and "xhigh" in cmd


def test_launch_validates_before_touching_tmux(cfg, tmp_path):
    prompt = tmp_path / "p.md"
    prompt.write_text("do it")
    with pytest.raises(ValueError, match="effort"):
        runs.launch(cfg, "codex", "ok", str(tmp_path), str(prompt), effort="max")
    with pytest.raises(ValueError, match="name"):
        runs.launch(cfg, "codex", "Bad Name", str(tmp_path), str(prompt))
    with pytest.raises(ValueError, match="workdir"):
        runs.launch(cfg, "codex", "ok", str(tmp_path / "missing"), str(prompt))
    with pytest.raises(ValueError, match="no \\[runs.kinds"):
        runs.build_command(cfg, "nope", "/w", tmp_path, "high", "")


def test_review_runs_get_the_review_bar(cfg):
    from factory import runs
    assert "**Seen:**" in runs.review_bar(cfg, "review-login")
    assert "**Repro:**" in runs.review_bar(cfg, "spec-interrogate")
    assert runs.review_bar(cfg, "build-login") == ""
    assert runs.review_bar(cfg, "build-login", "on") != ""
    assert runs.review_bar(cfg, "review-login", "off") == ""
    cfg["runs"]["review_bar"] = ""
    assert runs.review_bar(cfg, "review-login") == ""


def test_refused_programs_fail_fast_even_in_a_login_shell(cfg, tmp_path):
    cfg["runs"]["refuse"] = {"programs": ["initdb", "pg_ctl"], "message": "run database tests on the remote runner"}
    assert runs.refuse_prefix({"runs": {"refuse": {"programs": []}}}) == ""
    runs.write_refuse(cfg)
    cmd = runs.build_command(cfg, "codex", str(tmp_path), tmp_path / "t", "high", "", environ={})
    prefix = cmd.split("codex ", 1)[0]
    assert "ZDOTDIR=" in prefix
    out = subprocess.run(["/bin/sh", "-c", prefix + "initdb --version"], capture_output=True, text=True, timeout=30)
    assert out.returncode == 97 and "initdb: run database tests on the remote runner" in out.stderr
    if shutil.which("zsh"):  # agent CLIs run commands as 'zsh -lc', which rebuilds PATH from startup files
        out = subprocess.run(["/bin/sh", "-c", prefix + "zsh -lc 'pg_ctl status; echo rc=$?; command -v sh'"],
                             capture_output=True, text=True, timeout=30, env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"})
        assert "rc=97" in out.stdout and out.stdout.strip().endswith("/sh")


def test_a_program_taken_off_the_list_works_again(cfg):
    cfg["runs"]["refuse"] = {"programs": ["initdb", "pg_ctl"]}
    runs.write_refuse(cfg)
    cfg["runs"]["refuse"] = {"programs": ["initdb"]}
    runs.write_refuse(cfg)
    assert sorted(p.name for p in cfg.path("runs", ".refuse", "bin").iterdir()) == ["initdb"]


def test_refuse_rejects_a_program_name_with_a_path(cfg):
    cfg["runs"]["refuse"] = {"programs": ["../x"]}
    with pytest.raises(ValueError):
        runs.write_refuse(cfg)


def test_first_rules_come_before_the_brief(cfg, tmp_path):
    # A run once listed every process, arguments and all, before it reached the rule further down its brief.
    cfg["runs"]["first_rules"] = "List processes by name only."
    text = runs.prompt_text(cfg, "build-x", "Do the thing.\n", "auto", tmp_path)
    assert text.startswith("List processes by name only.\n\nDo the thing.")
    assert text.rstrip().endswith("those messages are instructions.")
    cfg["runs"]["first_rules"] = ""
    assert runs.prompt_text(cfg, "build-x", "Do the thing.\n", "auto", tmp_path).startswith("Do the thing.")
