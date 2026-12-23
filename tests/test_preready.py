import os
import subprocess

from factory import preready

WORKFLOW = """\
name: ci
on: [pull_request]
jobs:
  lint:
    steps:
      - name: structure: not mine
        run: exit 1
  checks:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4   # not a run step
      - name: "structure: layout"
        run: |
          test -f layout.txt
          echo layout ok
      - name: structure: counts   # a comment
        run: test "$(cat count.txt)" = 3
        working-directory: sub
      - name: structure: needs CI
        run: echo "${{ secrets.X }}"
      - name: build
        run: exit 1
"""

HOOKS = """\
default_stages: [pre-commit]
repos:
  - repo: local
    hooks:
      - id: slow-test
        name: slow test
        entry: bash -c 'echo fail line one; echo token=abc; echo fail line two; exit 1'
        language: system
        pass_filenames: false
        stages: [pre-push]
      - id: heavy
        name: heavy build
        entry: heavybuild test //...
        language: system
        pass_filenames: false
        stages: [pre-push]
      - id: per-file
        name: per file
        entry: lint
        language: system
        stages: [pre-push]
      - id: commit-only
        name: commit only
        entry: exit 1
        language: system
        pass_filenames: false
      - id: fine
        name: fine hook
        entry: "true"
        language: system
        pass_filenames: false
        stages:
          - pre-push
          - manual
"""


def worktree(tmp_path):
    wt = tmp_path / "wt"
    (wt / ".github" / "workflows").mkdir(parents=True)
    (wt / "sub").mkdir()
    (wt / ".github" / "workflows" / "ci.yml").write_text(WORKFLOW)
    (wt / ".pre-commit-config.yaml").write_text(HOOKS)
    (wt / "layout.txt").write_text("x")
    (wt / "sub" / "count.txt").write_text("3")
    return wt


def configure(cfg):
    cfg["preready"].update(job="checks", step_prefix="structure:", skip_entry_words=["heavybuild"])
    cfg["preready"]["extra"] = [{"name": "extra check", "run": "echo extra"}]
    return cfg


def test_the_yaml_reader_handles_the_shapes_workflows_use():
    y = preready.load_yaml(WORKFLOW)
    steps = y["jobs"]["checks"]["steps"]
    assert y["on"] == ["pull_request"] and len(steps) == 5
    assert steps[0] == {"uses": "actions/checkout@v4"}
    assert steps[1]["run"] == "test -f layout.txt\necho layout ok\n"
    assert steps[2]["name"] == "structure: counts" and steps[2]["working-directory"] == "sub"
    h = preready.load_yaml(HOOKS)
    assert h["default_stages"] == ["pre-commit"] and h["repos"][0]["hooks"][0]["pass_filenames"] is False
    assert h["repos"][0]["hooks"][-1]["stages"] == ["pre-push", "manual"]
    assert preready.load_yaml("a:\n- x\n- y\nb: 'it''s'\nc: >-\n  one\n  two\n") == {"a": ["x", "y"], "b": "it's", "c": "one two"}


def test_gates_come_from_ci_and_the_hooks_and_extra(cfg, tmp_path, capsys):
    wt = worktree(tmp_path)
    gates, problems = preready.read_gates(configure(cfg), wt)
    assert problems == []
    assert [(g[0], g[1].split(":")[0]) for g in gates] == [
        ("RUN", "structure"), ("RUN", "structure"), ("SKIP", "structure"),
        ("RUN", "pre-push hook slow-test"), ("SKIP", "pre-push hook heavy"), ("RUN", "pre-push hook fine"), ("RUN", "extra check")]
    assert preready.main([str(wt)], cfg=cfg) == 1
    out = capsys.readouterr().out.splitlines()
    assert "PASS structure: layout" in out and "PASS structure: counts" in out  # a step runs in its own working folder
    assert any(x.startswith("SKIP structure: needs CI") for x in out)
    assert "FAIL pre-push hook slow-test: slow test" in out
    assert "  fail line one" in out and "  fail line two" in out
    assert not any("token" in x for x in out)  # a line that looks like a secret is left out
    assert any(x.startswith("SKIP pre-push hook heavy") and "'heavybuild'" in x for x in out)
    assert "PASS extra check" in out
    assert out[-1] == "pre-ready: 4 pass, 1 fail, 2 skip, 0 not run"
    assert not any("not mine" in x or x.endswith(" build") for x in out)


def test_a_failure_shows_at_most_eight_filtered_lines():
    lines = preready.findings("\n".join(f"line {i}" for i in range(30)) + "\npassword=x\n\n")
    assert lines == [f"line {i}" for i in range(22, 30)]
    assert len(preready.findings("x" * 500)[0]) == 220


def test_relative_worktree_paths_still_find_the_files(cfg, tmp_path, monkeypatch, capsys):
    wt = worktree(tmp_path)
    configure(cfg)
    monkeypatch.chdir(wt)
    assert preready.main([".", "--list"], cfg=cfg) == 0
    assert "LIST structure: layout" in capsys.readouterr().out
    monkeypatch.chdir(wt / "sub")
    assert preready.main(["..", "--list"], cfg=cfg) == 0
    assert "LIST structure: layout" in capsys.readouterr().out
    monkeypatch.chdir(tmp_path)
    assert preready.main(["wt", "--list"], cfg=cfg) == 0
    assert "LIST structure: layout" in capsys.readouterr().out
    assert preready.main([str(tmp_path / "missing")], cfg=cfg) == 2


def test_missing_job_or_workflow_is_not_run_and_exits_one(cfg, tmp_path, capsys):
    wt = worktree(tmp_path)
    with open(wt / ".github" / "workflows" / "ci.yml", "a") as fh:
        fh.write("  inline: {runs-on: ubuntu-latest, steps: [{run: echo ok}]}\n  called:\n    uses: ./.github/workflows/other.yml\n  empty:\n"
                 "  mixed:\n    steps:\n      - name: structure: block\n        run: 'true'\n      - {name: 'structure: inline', run: 'true'}\n")
    cfg["preready"].update(job="nope", step_prefix="structure:")
    assert preready.main([str(wt)], cfg=cfg) == 1
    out = capsys.readouterr().out
    assert "NOT RUN gates: no step in job 'nope'" in out and "job 'lint', 'checks' has some" in out and "mixed" not in out
    cfg["preready"].update(workflow="missing.yml", job="checks")
    assert preready.main([str(wt)], cfg=cfg) == 1
    assert "NOT RUN gates: could not read missing.yml" in capsys.readouterr().out


def test_a_step_it_cannot_read_in_the_named_job_stops_the_run(cfg, tmp_path, capsys):
    wt = worktree(tmp_path)
    ci = wt / ".github" / "workflows" / "ci.yml"
    ci.write_text(WORKFLOW + "      - {name: 'structure: must fail', run: 'exit 7'}\n")
    assert preready.main([str(wt)], cfg=configure(cfg)) == 1
    assert "NOT RUN gates: could not read" in capsys.readouterr().out


def test_default_job_empty_runs_only_hooks_and_extra_and_nothing_found_is_not_run(cfg, tmp_path, capsys):
    wt = worktree(tmp_path)
    cfg["preready"]["extra"] = [{"name": "extra check", "run": "echo extra"}]
    assert preready.main([str(wt), "--list"], cfg=cfg) == 0
    out = capsys.readouterr().out
    assert "structure" not in out and "LIST extra check" in out
    (wt / ".pre-commit-config.yaml").unlink()
    cfg["preready"]["extra"] = []
    assert preready.main([str(wt)], cfg=cfg) == 1
    assert "NOT RUN: no gates found" in capsys.readouterr().out


def test_a_gate_that_waits_for_input_or_runs_too_long_fails_fast(cfg, tmp_path, capsys):
    wt = tmp_path / "w"
    wt.mkdir()
    cfg["preready"].update(extra=[{"name": "reads stdin", "run": "cat >/dev/null; echo done"}, {"name": "slow", "run": "sleep 5"}], timeout_s=1)
    assert preready.main([str(wt)], cfg=cfg) == 1
    out = capsys.readouterr().out
    assert "PASS reads stdin" in out and "FAIL slow" in out and "timed out after 1 s" in out
    assert os.path.isdir(wt)


def test_a_linked_virtual_environment_is_refused(tmp_path, capsys):
    other = tmp_path / "other-venv"
    other.mkdir()
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".venv").symlink_to(other)
    assert preready.main([str(wt)], cfg={"preready": {}}) == 2
    assert "NOT RUN: .venv is a link" in capsys.readouterr().out


def test_a_gate_runs_as_ci_runs_it_with_functions_runner_temp_and_pipefail(tmp_path):
    step = 'logs="$RUNNER_TEMP/logs"\nmkdir -p "$logs"\nsay() {\n  echo "ran $1" > "$logs/$1.log"\n}\nsay one\ncat "$logs/one.log"\n'
    ok, _ = preready.run_gate(tmp_path, step, "", 30)
    assert ok
    ok, lines = preready.run_gate(tmp_path, "echo first\nfalse | cat\necho never\n", "", 30)
    assert not ok and lines == ["first"]


def test_a_gate_that_commits_in_a_temp_repository_passes_where_every_commit_is_signed(tmp_path, monkeypatch):
    cfg = tmp_path / "gitconfig"
    cfg.write_text("[commit]\n\tgpgsign = true\n[gpg]\n\tformat = ssh\n[user]\n\tsigningkey = /nonexistent/key.pub\n"
                   "\tname = t\n\temail = t@example.invalid\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k in [k for k in os.environ if k.startswith("GIT_CONFIG_KEY_") or k.startswith("GIT_CONFIG_VALUE_") or k == "GIT_CONFIG_COUNT"]:
        monkeypatch.delenv(k)
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    step = "git init -q . && touch x && git add x && git commit -q -m x"
    assert subprocess.run(["bash", "-c", step], cwd=tmp_path / "a", capture_output=True).returncode != 0   # signing is on
    ok, lines = preready.run_gate(tmp_path, step, "b", 60)
    assert ok, lines


def test_git_settings_already_in_the_environment_are_kept():
    env = preready.ci_env("/t", {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.autocrlf", "GIT_CONFIG_VALUE_0": "false"})
    assert env["GIT_CONFIG_COUNT"] == "3" and env["GIT_CONFIG_KEY_0"] == "core.autocrlf"
    assert (env["GIT_CONFIG_KEY_1"], env["GIT_CONFIG_VALUE_1"]) == ("commit.gpgsign", "false") and env["RUNNER_TEMP"] == "/t"
