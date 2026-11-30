from factory import decided, tracker


def test_finds_recorded_answers_and_memory(cfg, tmp_path):
    con = tracker.connect(cfg.db)
    tracker.add(con, "a", "router", "Retry policy", tier=1, ask="Retry failed runs?")
    tracker.answer(con, "a", "router", "yes, retry runs twice then stop")
    con.commit()
    mem = tmp_path / "mem"
    mem.mkdir()
    (mem / "feedback_retries.md").write_text("Owner: retry runs at most twice.\n")
    cfg["memory"]["dir"] = str(mem)
    out = "\n".join(decided.search(cfg, ["retry", "runs"]))
    assert "yes, retry runs twice" in out and "feedback_retries.md" in out
    assert "(no answer on the tracker)" in "\n".join(decided.search(cfg, ["deploy"]))
