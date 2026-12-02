import datetime as dt

from factory import bus, promise, tracker


def _row(cfg, rid, due, owner="", kind=None):
    con = tracker.connect(cfg.db)
    tracker.add(con, rid, "t", f"title {rid}", owner=owner or None, due_utc=due, kind=kind)
    con.commit()
    con.close()


def test_past_due_row_tells_its_owner_once_a_day(cfg):
    _row(cfg, "late", "2026-01-01T00:00Z", owner="alpha")
    _row(cfg, "mine", "2026-01-02T10:00Z", owner="owner")
    _row(cfg, "later", "2026-01-03T00:00Z", owner="alpha")
    at = dt.datetime(2026, 1, 2, 12, 0, tzinfo=dt.UTC)
    out = promise.check(cfg, at=at)
    assert "TOLD alpha: late due 2026-01-01T00:00Z" in out
    assert "TOLD router: mine due 2026-01-02T10:00Z" in out
    assert not any("later" in x for x in out)
    assert any(x.startswith("!! 1 promise(s) 24 h") for x in out)
    assert [m["text"][:13] for m in bus.inbox(cfg.db, "alpha")] == ["[promise:late"]
    promise.check(cfg, at=at)
    assert bus.inbox(cfg.db, "alpha") == []


def test_dry_run_sends_nothing_and_undated_promises_are_listed(cfg):
    _row(cfg, "p1", "2026-01-01T00:00Z", owner="alpha")
    _row(cfg, "nodate", None, kind="promise")
    out = promise.check(cfg, dry=True, at=dt.datetime(2026, 1, 1, 1, 0, tzinfo=dt.UTC))
    assert "WOULD TELL alpha: p1 due 2026-01-01T00:00Z" in out
    assert "   nodate: title nodate" in out
    assert bus.inbox(cfg.db, "alpha") == []
