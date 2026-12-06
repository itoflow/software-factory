import datetime as dt

import pytest

from factory import tracker
from factory.timeutil import fmt, now, parse_when


@pytest.fixture
def con(cfg):
    return tracker.connect(cfg.db)


def test_add_needs_unique_id(con):
    tracker.add(con, "a", "router", "First")
    with pytest.raises(tracker.TrackerError):
        tracker.add(con, "a", "router", "Again")


def test_every_open_row_gets_a_next_check(con):
    tracker.add(con, "a", "router", "First")
    row = tracker.get(con, "a")
    assert row["next_check_utc"] > fmt(now())


def test_due_lists_rows_past_their_check(con):
    tracker.add(con, "late", "router", "Late", next_check_utc="2000-01-01")
    tracker.add(con, "later", "router", "Later", next_check_utc="+4h")
    assert [r["id"] for r in tracker.due_rows(con)] == ["late"]


def test_heard_moves_a_past_check_forward(con):
    tracker.add(con, "a", "router", "A", next_check_utc="2000-01-01")
    nxt = tracker.heard(con, "a", "builder", "tests pass")
    assert nxt > fmt(now())
    assert tracker.due_rows(con) == []


def test_quiet_finds_rows_nobody_heard_about(con):
    tracker.add(con, "a", "router", "A")
    con.execute("UPDATE items SET last_heard_utc='2000-01-01T00:00Z'")
    assert [r["id"] for r in tracker.quiet_rows(con, 24)] == ["a"]


def test_close_needs_a_reason_and_clears_the_tier(con):
    tracker.add(con, "a", "router", "A", tier=1, ask="Pick one?")
    with pytest.raises(tracker.TrackerError):
        tracker.close(con, "a", "router", "done", "")
    tracker.close(con, "a", "router", "done", "shipped")
    row = tracker.get(con, "a")
    assert row["state"] == "done" and row["tier"] == 0


def test_answer_takes_the_row_off_the_owner_view(con, cfg):
    tracker.add(con, "a", "router", "A", tier=1, ask="Ship it today?", pick="yes")
    assert "Ship it today?" in tracker.attention(con, cfg)
    tracker.answer(con, "a", "router", "yes, ship")
    view = tracker.attention(con, cfg)
    assert "Ship it today?" not in view
    assert "Nothing waits on the owner" in view


def test_attention_orders_by_tier_and_shows_the_pick(con, cfg):
    tracker.add(con, "later", "router", "L", tier=3, ask="Later question")
    tracker.add(con, "now", "router", "N", tier=1, ask="Urgent question", pick="option B")
    view = tracker.attention(con, cfg, width=100)
    assert view.index("Urgent question") < view.index("Later question")
    assert "Pick: option B" in view


def test_attention_marks_an_old_scan_stale(con, cfg):
    cfg.path(".last_full_scan").write_text(fmt(now() - dt.timedelta(hours=5)))
    assert "STALE" in tracker.attention(con, cfg)
    cfg.path(".last_full_scan").write_text(fmt(now()))
    assert "STALE" not in tracker.attention(con, cfg)


def test_bad_values_are_refused(con):
    tracker.add(con, "a", "router", "A")
    for pair in ({"tier": "9"}, {"state": "finished"}, {"kind": "chore"}, {"nope": "x"}, {"next": "tomorrowish"}):
        with pytest.raises(tracker.TrackerError):
            tracker.set_fields(con, "a", "router", pair)


def test_ensure_open_and_closed_are_idempotent(con):
    assert tracker.ensure_open(con, "w", "watch", "Watch row") == "opened"
    assert tracker.ensure_open(con, "w", "watch", "Watch row") == "kept"
    assert tracker.ensure_closed(con, "w", "watch", "gone") is True
    assert tracker.ensure_closed(con, "w", "watch", "gone") is False
    assert tracker.ensure_open(con, "w", "watch", "Watch row") == "reopened"


def test_doctor_flags_unknown_owners_and_stalls(con):
    tracker.add(con, "a", "router", "A", owner="ghost")
    con.execute("UPDATE items SET last_heard_utc='2000-01-01T00:00Z'")
    out = "\n".join(tracker.doctor(con, {"router"}, 48))
    assert "owner=ghost" in out and "stalled [a]" in out


def test_parse_when_forms():
    base = dt.datetime(2030, 1, 2, 3, 4, tzinfo=dt.UTC)
    assert parse_when("+90m", base) == "2030-01-02T04:34Z"
    assert parse_when("+2d", base) == "2030-01-04T03:04Z"
    assert parse_when("14:30", base) == "2030-01-02T14:30Z"
    assert parse_when("2030-02-03", base) == "2030-02-03T00:00Z"
    with pytest.raises(ValueError):
        parse_when("2030-02-30", base)


def test_cli_write_needs_who(cfg, capsys):
    assert tracker.main(["add", "a", "--title", "A"], cfg=cfg) == 2
    assert "FACTORY_WHO" in capsys.readouterr().err
    assert tracker.main(["--who", "router", "add", "a", "--title", "A"], cfg=cfg) == 0


def test_cli_batch_is_all_or_nothing(cfg, monkeypatch, capsys):
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO("add a --title A\nset a tier=9\n"))
    assert tracker.main(["--who", "router", "batch"], cfg=cfg) != 0
    con = tracker.connect(cfg.db)
    assert tracker.find(con, "a") is None
    monkeypatch.setattr("sys.stdin", io.StringIO("add a --title A\nset a tier=1 ask=Q\n"))
    assert tracker.main(["--who", "router", "batch"], cfg=cfg) == 0
    assert tracker.get(tracker.connect(cfg.db), "a")["tier"] == 1


def test_render_writes_markdown(con):
    tracker.add(con, "a", "router", "A | pipe")
    md = tracker.render(con)
    assert "# Tracker" in md and "A / pipe" in md


def test_next_check_default(con):
    tracker.add(con, "a", "router", "A")
    assert tracker.get(con, "a")["next_check_utc"] <= parse_when("+25h")


def test_attention_cuts_a_long_ask_to_a_phone_screen(con, cfg):
    tracker.add(con, "big", "router", "Big", tier=1, ask=" ".join(f"w{i}" for i in range(300)))
    view = " ".join(tracker.attention(con, cfg, width=100).split())
    assert "w58 w59 ... detail: factory track show big" in view
    assert "w60" not in view
