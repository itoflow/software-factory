from factory import sweep, tracker


def test_sweep_reports_and_stamps(cfg):
    con = tracker.connect(cfg.db)
    tracker.add(con, "late", "router", "Late row", next_check_utc="2000-01-01")
    for i in range(4):
        tracker.add(con, f"ask{i}", "router", "Ask", tier=1, ask=f"Question {i}?")
    con.commit()
    lines, ok = sweep.run(cfg, ships=False, cost=False)
    text = "\n".join(lines)
    assert "due rows: 1" in text and "[late]" in text
    assert "4 rows at tier 1" in text
    assert ok and cfg.path(".last_full_scan").exists()
    assert cfg.path("TRACKER.md").read_text().startswith("# Tracker")


def test_sweep_warns_when_router_goes_quiet_on_a_thread(cfg):
    from factory import bus
    cfg["router"]["keep_informed"] = {"planner": 6}
    lines, _ = sweep.run(cfg, ships=False, cost=False)
    assert any("sent planner nothing" in x and "never" in x for x in lines)
    bus.send(cfg.db, "planner", "Merged the login change.", sender="router")
    lines, _ = sweep.run(cfg, ships=False, cost=False)
    assert not any("sent planner nothing" in x for x in lines)
