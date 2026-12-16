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


def test_the_sweep_uses_the_ships_settings_and_names_owed_staging(cfg, monkeypatch):
    from factory import ships

    class Host:
        def __init__(self, *a):
            pass

        def fetch(self):
            return True

        def pr(self, n):
            return ("MERGED", "a" + n)

        def pr_files(self, n):
            return {"1": ["local/x.py"], "2": ["app/x.py"]}[n]

        def released(self, sha):
            return False
    monkeypatch.setattr(ships, "Git", Host)
    for f in ("gate", "unasked", "stalled"):
        monkeypatch.setattr(ships, f, lambda *a, **k: [])
    cfg["ships"]["local_paths"] = [r"^local/"]
    con = ships.connect(cfg.db)
    con.execute("INSERT INTO ships (id,title,prs) VALUES ('tool','Tool','1'), ('app','App','2')")
    con.commit()
    text = "\n".join(sweep.run(cfg, ships=True, cost=False)[0])
    assert "MERGED, NOT STAGED  app" in text and "tool:" not in text


def test_sweep_does_not_stamp_when_open_pr_inventory_fails(cfg, monkeypatch):
    from factory import ships

    class FailingInventoryHost:
        def __init__(self, *a):
            pass

        def fetch(self):
            return True

        def open_prs(self, author):
            return None

        def open_prs_detail(self, author):
            return None

    monkeypatch.setattr(ships, "Git", FailingInventoryHost)
    lines, ok = sweep.run(cfg, ships=True, cost=False)
    text = "\n".join(lines)
    assert not ok
    assert "unasked: ?? could not list open pull requests" in text
    assert "stalled: ?? could not list open pull requests" in text
    assert "== NOT stamped: a step failed" in text
    assert not cfg.path(".last_full_scan").exists()
