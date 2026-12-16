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


def test_refuse_and_first_rules_apply_to_every_run_kind(cfg, tmp_path):
    cfg["runs"]["kinds"]["gemini"] = {
        "model": "",
        "model_flag": "--model {model}",
        "cmd": 'gemini {model_flag} -i "$(cat {prompt_file})"',
    }
    cfg["runs"]["refuse"] = {"programs": ["initdb", "pg_ctl"], "message": "run database tests remotely"}
    cfg["runs"]["first_rules"] = "Do not start a local database inside your sandbox."
    runs.write_refuse(cfg)
    cmd = runs.build_command(cfg, "gemini", str(tmp_path), tmp_path / "t", "high", "", environ={})
    assert "ZDOTDIR=" in cmd and ".refuse/bin" in cmd
    prompt = runs.prompt_text(cfg, "check-x", "Run tests.\n", "auto", tmp_path)
    assert prompt.startswith("Do not start a local database inside your sandbox.\n\nRun tests.")


def test_launch_with_trust_prompt_returns_immediately_and_auto_enters_in_background(cfg, tmp_path, monkeypatch):
    import stat
    import time

    cfg["runs"]["kinds"]["gemini"] = {
        "model": "",
        "model_flag": "--model {model}",
        "cmd": 'gemini {model_flag} -i "$(cat {prompt_file})"',
        "trust_prompt": "trust the contents",
    }

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    tmux_log = tmp_path / "tmux.log"
    fake_tmux = bin_dir / "tmux"
    fake_tmux.write_text(
        "#!/bin/sh\n"
        f'echo "$*" >> "{tmux_log}"\n'
        'case "$1" in\n'
        '  list-windows) echo "home"; exit 0;;\n'
        '  show-environment) exit 0;;\n'
        '  capture-pane) echo "Do you trust the contents of this project?"; exit 0;;\n'
        '  *) exit 0;;\n'
        'esac\n',
        encoding="utf-8",
    )
    fake_tmux.chmod(fake_tmux.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")

    wd = tmp_path / "work"
    wd.mkdir()
    pf = tmp_path / "prompt.md"
    pf.write_text("Hello.\n", encoding="utf-8")

    t0 = time.monotonic()
    out = runs.launch(cfg, "gemini", "nonblock", str(wd), str(pf), effort="high")
    elapsed = time.monotonic() - t0
    assert "started factory:run-nonblock" in out
    assert elapsed < 1.5, f"launch blocked for {elapsed:.2f}s (expected <1.5s)"

    deadline = time.monotonic() + 5.0
    sent_enter = False
    while time.monotonic() < deadline:
        if tmux_log.exists() and "send-keys -t factory:run-nonblock Enter" in tmux_log.read_text(encoding="utf-8"):
            sent_enter = True
            break
        time.sleep(0.1)
    assert sent_enter, f"background trust auto-enter did not fire; log:\n{tmux_log.read_text(encoding='utf-8')}"


def test_a_role_names_the_kind_model_and_effort_and_flags_still_win(cfg):
    cfg["roles"] = {"quant-reviewer": {"kind": "codex", "model": "m-quant", "effort": "xhigh", "use": "maths specs"}}
    assert runs.resolve_role(cfg, "quant-reviewer") == ("codex", "m-quant", "xhigh")
    assert runs.resolve_role(cfg, "quant-reviewer", "m-other", "high") == ("codex", "m-other", "high")
    assert runs.resolve_role(cfg, "codex", "", None) == ("codex", "", None)
    cfg["roles"]["broken"] = {"model": "m"}
    with pytest.raises(ValueError):
        runs.resolve_role(cfg, "broken")


def test_a_second_review_of_a_pull_request_needs_the_triage_and_is_scoped(cfg, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(runs, "_tmux", lambda *a, **k: calls.append(a) or type("R", (), {"stdout": ""})())
    monkeypatch.setattr(runs, "windows", lambda session: ["home"])
    first = cfg.path("runs", "fix-review")
    first.mkdir(parents=True)
    (first / "started").write_text("2099-01-01T00:00:00Z\n")
    (first / "review_key").write_text("pr-812\n")
    (first / "last.md").write_text("report\n")
    pf = tmp_path / "p.md"
    pf.write_text("Re-review pull request #812.\n")
    with pytest.raises(ValueError, match="triage"):
        runs.launch(cfg, "codex", "fix-review2", str(tmp_path), str(pf), effort="high")
    assert not cfg.path("runs", "fix-review2").exists() and calls == []
    tri = tmp_path / "t.md"
    tri.write_text("REPRODUCED FIX: the lease came back after it lapsed\n")
    runs.launch(cfg, "codex", "fix-review2", str(tmp_path), str(pf), effort="high", triage_file=str(tri))
    prompt = cfg.path("runs", "fix-review2", "prompt.md").read_text()
    assert "## Re-review (round 2" in prompt and prompt.rstrip().endswith("those messages are instructions.")
    assert cfg.path("runs", "fix-review2", "review_triage.md").read_text().startswith("REPRODUCED FIX")
    with pytest.raises(ValueError, match="triage"):        # a run named for something else is still round 3 with --pr
        runs.launch(cfg, "codex", "followup", str(tmp_path), str(pf), effort="high", pr="812")
    with pytest.raises(ValueError, match="triage"):        # --review-bar off with an explicit numeric --pr still enforces rounds
        runs.launch(cfg, "codex", "followup-off", str(tmp_path), str(pf), effort="high", bar="off", pr="812")
    with pytest.raises(ValueError, match="triage"):        # a named review with --review-bar off (manual bar) still enforces rounds
        runs.launch(cfg, "codex", "review-manual", str(tmp_path), str(pf), effort="high", bar="off")
    pf_bar = tmp_path / "p-bar.md"
    pf_bar.write_text("Review pull request #812.\n\n## The bar for this review\nReport each finding.\n")
    with pytest.raises(ValueError, match="triage"):        # a task-named run with a pasted bar and --review-bar off still enforces rounds
        runs.launch(cfg, "codex", "followup-pasted-bar", str(tmp_path), str(pf_bar), effort="high", bar="off")
    runs.launch(cfg, "codex", "spec-check", str(tmp_path), str(pf), effort="high", pr="none")
    assert cfg.path("runs", "spec-check", "review_key").read_text().strip() == "none"
    # Narrowed review_names: a completed non-review run ('preview') persists review_key=none so history never reclassifies it
    cfg["runs"]["review_names"] = r"^review-"
    pf_prev = tmp_path / "preview.md"
    pf_prev.write_text("Preview the diff of PR #4.\n")
    runs.launch(cfg, "codex", "preview", str(tmp_path), str(pf_prev), effort="high")
    assert cfg.path("runs", "preview", "review_key").read_text().strip() == "none"
    (cfg.path("runs", "preview") / "last.md").write_text("diff summary\n")
    pf_rev = tmp_path / "review4.md"
    pf_rev.write_text("Review PR #4.\n")
    runs.launch(cfg, "codex", "review-first", str(tmp_path), str(pf_rev), effort="high")
    assert cfg.path("runs", "review-first", "review_round").read_text().strip() == "1"
