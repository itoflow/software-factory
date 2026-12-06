import datetime as dt

from factory import bus, lanes, tracker
from factory.timeutil import fmt


def _objective(cfg, rid, owner, created, state="open"):
    con = tracker.connect(cfg.db)
    tracker.add(con, rid, "router", f"title {rid}", owner=owner, kind="objective", state=state)
    con.execute("UPDATE items SET created_utc=? WHERE id=?", (created, rid))
    con.execute("UPDATE events SET at_utc=? WHERE item_id=?", (created, rid))
    con.commit()
    return con


def _event(con, rid, who, text, at):
    tracker.log(con, rid, who, text)
    con.execute("UPDATE events SET at_utc=? WHERE n=(SELECT MAX(n) FROM events)", (at,))
    con.commit()


def test_only_the_owners_own_report_counts_and_it_is_chased_once_a_day(cfg):
    con = _objective(cfg, "stale", "alpha", "2026-01-01T09:00Z")
    _event(con, "stale", "alpha", "moved step two", "2026-01-03T10:00Z")              # the last real report
    _event(con, "stale", "router", "made it an objective", "2026-01-05T16:00Z")       # someone else's edit
    _event(con, "stale", "alpha", "next_check_utc=2026-01-06T09:00Z", "2026-01-05T16:30Z")  # a bare field edit
    _event(con, "stale", "alpha", "checked", "2026-01-05T16:40Z")
    con2 = _objective(cfg, "fresh", "alpha", "2026-01-01T09:00Z")
    _event(con2, "fresh", "alpha", "waits_on=x | ran the first sample", "2026-01-05T08:00Z")  # a set with a note counts
    at = dt.datetime(2026, 1, 5, 17, 0, tzinfo=dt.UTC)                                   # a Monday: 24 h
    out = lanes.check(cfg, at=at)
    assert out[0] == "objectives: 2 open, 1 with no owner report in 24 h"
    assert "   STALE stale (alpha) 55 h since its owner reported" in out
    assert "   TOLD alpha" in out
    msgs = bus.inbox(cfg.db, "alpha")
    assert [m["text"][:12] for m in msgs] == ["[lane:stale]"]
    assert "since 2026-01-03T10:00Z" in msgs[0]["text"]
    lanes.check(cfg, at=at)
    assert bus.inbox(cfg.db, "alpha") == []                                              # once a day


def test_weekend_limit_and_waiting_rows_are_listed_not_nudged(cfg):
    _objective(cfg, "blocked", "alpha", "2026-01-01T09:00Z", state="waiting")
    _objective(cfg, "young", "alpha", "2026-01-02T09:00Z")
    at = dt.datetime(2026, 1, 3, 17, 0, tzinfo=dt.UTC)                                   # a Saturday: 48 h
    out = lanes.check(cfg, at=at)
    assert out[0].endswith("in 48 h")
    assert any(x.startswith("   wait  blocked (alpha)") for x in out)
    assert not any("young" in x for x in out)                                            # 32 h: under the weekend limit
    assert bus.inbox(cfg.db, "alpha") == []
    assert fmt(at)[:10] == "2026-01-03"
