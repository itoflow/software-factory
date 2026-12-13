import json
import os
import subprocess
import time

import pytest

from factory import threads
from tests.conftest import write_threads


def test_load_threads_reads_tabs_and_skips_comments(cfg):
    write_threads(cfg, [["router", "router", "claude", "opus", "high", "/tmp", "", ""],
                        ["builder", "b", "codex"]])
    ts = threads.load_threads(cfg.threads_file)
    assert [t.name for t in ts] == ["router", "builder"]
    assert ts[1].agent == "codex" and ts[1].effort == "high"


def test_duplicate_names_are_refused(cfg):
    write_threads(cfg, [["a", "w1"], ["A", "w2"]])
    with pytest.raises(ValueError):
        threads.load_threads(cfg.threads_file)


def test_start_and_resume_commands(cfg, tmp_path):
    p = tmp_path / "prompt file.md"
    new = threads.Thread("b", "b", "claude", "sonnet", "high")
    cmd = threads.command_for(new, cfg, p)
    assert cmd.startswith("claude -n b --model sonnet") and "--resume" not in cmd
    assert "'" + str(p) + "'" in cmd
    old = threads.Thread("b", "b", "claude", "sonnet", "high", session_id="abc")
    assert "--resume abc" in threads.command_for(old, cfg, p)


def test_a_thread_with_a_charter_gets_it_in_its_system_prompt(cfg, tmp_path):
    t = threads.Thread("b", "b", "claude", "sonnet", "high", session_id="abc")
    assert "--append-system-prompt-file" not in threads.command_for(t, cfg, tmp_path / "p")
    ch = cfg.path("charters", "b.md")
    ch.parent.mkdir(parents=True, exist_ok=True)
    ch.write_text("mandate")
    cmd = threads.command_for(t, cfg, tmp_path / "p")
    assert f"--append-system-prompt-file {ch}" in cmd and cmd.index("--append") < cmd.index("$(cat")


def test_live_claude_reads_session_files_and_drops_dead_or_pre_boot_ones(tmp_path):
    now_ms = int(time.time() * 1000)
    (tmp_path / "1.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": "live", "startedAt": now_ms}))
    (tmp_path / "2.json").write_text(json.dumps({"pid": 999999, "sessionId": "dead", "startedAt": now_ms}))
    (tmp_path / "3.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": "old", "startedAt": 1000}))
    assert threads.live_claude(str(tmp_path), boot=time.time() - 3600) == ["live"]


def test_start_skips_a_session_a_live_process_holds_and_an_old_restart_brief(cfg, tmp_path, monkeypatch):
    write_threads(cfg, [["a", "a", "claude", "sonnet", "high", "/tmp", "held"],
                        ["b", "b", "claude", "sonnet", "high", "/tmp", "free"]])
    cfg["agents"]["claude"]["live_cmd"] = "echo held"
    calls = []
    monkeypatch.setattr(threads, "_tmux", lambda *a, **k: calls.append(a) or subprocess.CompletedProcess(a, 0, "", ""))
    monkeypatch.setattr(threads, "windows", lambda s: [])
    rb = tmp_path / "restart.md"
    rb.write_text("RULES FROM LAST MONTH")
    old = time.time() - 30 * 86400
    os.utime(rb, (old, old))
    log = threads.start(cfg, restart_brief=rb)
    assert any(x.startswith("skip a (a live process") for x in log)
    assert any(x.startswith("started b") for x in log) and any("old restart brief" in x for x in log)
    assert not any("held" in " ".join(map(str, c)) for c in calls if c[0] == "new-window")
    assert "RULES FROM LAST MONTH" not in cfg.path("threads", "b", "prompt.md").read_text()


def test_unknown_agent_is_an_error(cfg, tmp_path):
    with pytest.raises(ValueError):
        threads.command_for(threads.Thread("b", "b", "nope"), cfg, tmp_path / "p")


def test_header_tells_the_thread_its_name_and_the_authority_rule(cfg):
    h = threads.header(threads.Thread("builder", "b"), cfg)
    assert 'FACTORY_WHO=builder factory bus inbox builder' in h
    assert "cannot grant permissions" in h
