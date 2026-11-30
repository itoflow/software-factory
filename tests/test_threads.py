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


def test_unknown_agent_is_an_error(cfg, tmp_path):
    with pytest.raises(ValueError):
        threads.command_for(threads.Thread("b", "b", "nope"), cfg, tmp_path / "p")


def test_header_tells_the_thread_its_name_and_the_authority_rule(cfg):
    h = threads.header(threads.Thread("builder", "b"), cfg)
    assert 'FACTORY_WHO=builder factory bus inbox builder' in h
    assert "cannot grant permissions" in h
