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
