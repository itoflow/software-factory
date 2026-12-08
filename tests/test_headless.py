import json
import os
import time

from factory import headless


def session(folder, name, originator, source, cwd, started, mtime=None):
    path = folder / "2026" / "01" / "02" / f"rollout-{name}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(started))
    first = {"timestamp": stamp, "type": "session_meta",
             "payload": {"originator": originator, "source": source, "cwd": cwd, "timestamp": stamp}}
    path.write_text(json.dumps(first) + "\n" + json.dumps({"type": "event", "payload": {"originator": "codex_exec"}}) + "\n")
    if mtime:
        os.utime(path, (mtime, mtime))
    return path


def test_lists_only_exec_sessions_started_in_the_window(cfg, tmp_path, capsys):
    root = tmp_path / "sessions"
    now = time.time()
    session(root, "a", "codex_exec", "exec", "/work/one", now - 600)
    session(root, "b", "codex_exec", {"subagent": "review"}, "/work/guardian", now - 600)   # a spawned subagent
    session(root, "c", "codex-tui", "cli", "/work/interactive", now - 600)
    session(root, "d", "codex_exec", "exec", "/work/old", now - 10 * 3600)
    # Written recently, but started long ago: the start time decides.
    session(root, "e", "codex_exec", "exec", "/work/resumed", now - 10 * 3600, mtime=now)
    (root / "2026" / "01" / "02" / "rollout-bad.jsonl").write_text("not json\n")
    cfg["runs"]["codex_sessions"] = str(root)
    assert headless.main(["--headless", "--hours", "2"], cfg=cfg) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1 and lines[0].endswith("headless codex exec in /work/one")
    assert headless.main(["--headless", "--hours", "24"], cfg=cfg) == 0
    assert [x.rsplit(" in ", 1)[1] for x in capsys.readouterr().out.splitlines()] == ["/work/old", "/work/resumed", "/work/one"][:3]


def test_a_missing_folder_prints_nothing_and_a_mode_is_required(cfg, tmp_path, capsys):
    cfg["runs"]["codex_sessions"] = str(tmp_path / "none")
    assert headless.main(["--headless"], cfg=cfg) == 0
    assert capsys.readouterr().out == ""
    assert headless.main([], cfg=cfg) == 2
