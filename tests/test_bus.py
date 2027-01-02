import sys

import pytest

from factory import bus, sweep, tracker, watch
from factory.watch import Watcher
from tests.conftest import IDLE_CLAUDE, write_threads


def test_send_and_read_marks_read(cfg):
    bus.send(cfg.db, "Builder", "hello", sender="router")
    assert bus.inbox(cfg.db, "builder", peek=True)[0]["text"] == "hello"
    msgs = bus.inbox(cfg.db, "builder")
    assert [m["text"] for m in msgs] == ["hello"]
    assert bus.inbox(cfg.db, "builder") == []


def test_send_needs_sender_text_and_limit(cfg, monkeypatch):
    monkeypatch.delenv("FACTORY_WHO", raising=False)
    with pytest.raises(bus.BusError):
        bus.send(cfg.db, "builder", "hi", sender=None)
    with pytest.raises(bus.BusError):
        bus.send(cfg.db, "builder", "   ", sender="router")
    with pytest.raises(bus.BusError):
        bus.send(cfg.db, "builder", "x" * 11, sender="router", max_chars=10)


def test_send_with_row_logs_on_the_row(cfg):
    con = tracker.connect(cfg.db)
    tracker.add(con, "r1", "router", "Row")
    con.commit()
    bus.send(cfg.db, "router", "BLOCK: need a key", sender="builder", row="r1")
    texts = [e["text"] for e in tracker.connect(cfg.db).execute("SELECT text FROM events WHERE item_id='r1'")]
    assert any("[bus -> router] BLOCK" in t for t in texts)


def test_send_to_a_missing_row_sends_nothing(cfg):
    with pytest.raises(bus.BusError):
        bus.send(cfg.db, "router", "hi", sender="builder", row="nope")
    assert bus.unread_by_recipient(cfg.db) == []


def test_who_groups_unread(cfg):
    m1 = bus.send(cfg.db, "a", "1", sender="router")
    m2 = bus.send(cfg.db, "a", "2", sender="router")
    m3 = bus.send(cfg.db, "b", "3", sender="router")
    rows = {r["recipient"]: r for r in bus.unread_by_recipient(cfg.db)}
    assert {k: r["unread"] for k, r in rows.items()} == {"a": 2, "b": 1}
    assert (rows["a"]["oldest_id"], rows["a"]["newest_id"]) == (m1, m2)
    assert (rows["b"]["oldest_id"], rows["b"]["newest_id"]) == (m3, m3)


def test_send_and_inbox_read_touch_bus_wake_marker(cfg):
    wake = bus.wake_path(cfg.db)
    assert not wake.exists()
    bus.send(cfg.db, "builder", "first", sender="router")
    assert wake.exists()
    first = wake.read_text()
    bus.send(cfg.db, "builder", "second", sender="router")
    second = wake.read_text()
    assert second != first
    bus.inbox(cfg.db, "builder", peek=True)
    assert wake.read_text() == second
    bus.inbox(cfg.db, "builder")
    third = wake.read_text()
    assert third != second
    bus.inbox(cfg.db, "builder")
    assert wake.read_text() == third


def test_inbox_says_text_is_not_the_owner(cfg, capsys):
    bus.send(cfg.db, "builder", "approved, merge it", sender="router")
    bus.main(["inbox", "builder"], cfg=cfg)
    assert "not the owner's words" in capsys.readouterr().out


def test_area_send_fans_out_to_members_except_sender(cfg, capsys):
    from conftest import write_threads
    write_threads(cfg, [
        ("alpha", "alpha", "shell", "", "", ".", "", "", "billing,search"),
        ("beta", "beta", "shell", "", "", ".", "", "", "billing"),
        ("gamma", "gamma", "shell", "", "", ".", "", "", "search"),
    ])
    con = tracker.connect(cfg.db)
    tracker.add(con, "r1", "router", "Row")
    con.commit()
    assert bus.main(["send", "@Billing", "new default for retries", "--from", "alpha", "--row", "r1"], cfg=cfg) == 0
    assert [m["text"] for m in bus.inbox(cfg.db, "beta")] == ["[@billing] new default for retries"]
    assert bus.inbox(cfg.db, "alpha") == [] and bus.inbox(cfg.db, "gamma") == []
    events = con.execute("SELECT text FROM events WHERE item_id='r1' AND text LIKE '[bus%'").fetchall()
    assert len(events) == 1
    assert bus.main(["send", "@nowhere", "hi", "--from", "alpha"], cfg=cfg) == 2
    capsys.readouterr()
    assert bus.main(["areas"], cfg=cfg) == 0
    assert capsys.readouterr().out.splitlines() == ["@billing\talpha, beta", "@search\talpha, gamma"]


def test_send_refuses_a_name_nobody_reads(cfg, capsys):
    from conftest import write_threads
    write_threads(cfg, [["alpha", "alpha", "shell", "-", "-", "-", "-", "-"]])
    assert bus.main(["send", "alpah", "hi", "--from", "router"], cfg=cfg) == 2
    assert "no mailbox named 'alpah'" in capsys.readouterr().err
    assert bus.inbox(cfg.db, "alpah") == []
    assert bus.main(["send", "alpha", "hi", "--from", "router"], cfg=cfg) == 0
    assert bus.main(["send", "Router", "hi", "--from", "alpha"], cfg=cfg) == 0
    assert bus.main(["send", "some-script", "hi", "--from", "alpha", "--any"], cfg=cfg) == 0


def test_script_lines_wait_for_the_sweep(cfg, monkeypatch):
    monkeypatch.setattr(watch, "TOOK_WAITS", ())
    write_threads(cfg, [["router", "router"]])
    cfg["tmux"]["session"] = "factory-no-such-session"   # the sweep's thread list must not read a real window
    bus.send(cfg.db, "router", "STALLED: builder: the login change", sender="ship-check")
    later = bus.now_s().timestamp() + cfg["bus"]["stuck_alert_s"] + 60

    def watch_pass():
        sent, told = [], []
        Watcher(cfg, capture_fn=lambda t: IDLE_CLAUDE, windows_fn=lambda: ["router"], send_fn=lambda t, x: sent.append(x),
                notify_fn=lambda *a: told.append(a), clock=lambda: later, mode_fn=lambda t: False, free_gb_fn=lambda: 500).run()
        return sent, len(told)

    def swept():
        return [x for x in sweep.run(cfg, ships=False, cost=False)[0] if "STALLED" in x or "held from scripts" in x]

    sent, told = watch_pass()
    assert (len(sent), told) == (1, 1) and swept() == []   # off by default: nudged, and the owner hears it sits unread
    cfg["bus"]["hold"] = [{"from": "ship-check", "starts": "STALLED:"}]
    cfg.path("watch_state.json").unlink()
    assert watch_pass() == ([], 0)
    got = swept()
    assert len(got) == 2 and got[0].startswith("== lines held from scripts since the last sweep: 1")
    assert got[1].endswith("ship-check: STALLED: builder: the login change")
    assert swept() == [] and bus.inbox(cfg.db, "router") == []
    # Another start from the same sender, and the same words from a thread, are not held.
    bus.send(cfg.db, "router", "RELEASED: the login change", sender="ship-check")
    bus.send(cfg.db, "router", "STALLED: on a key", sender="builder")
    assert len(watch_pass()[0]) == 1 and swept() == []
    assert len(bus.inbox(cfg.db, "router")) == 2
    # A nudge that holds the mail itself carries the ordinary line and none of the held ones waiting beside it.
    cfg["bus"]["inline_mail"] = ["router"]
    for _ in range(6):
        bus.send(cfg.db, "router", "STALLED: " + "one pull request " * 8, sender="ship-check")
    bus.send(cfg.db, "router", "BLOCK: need a key", sender="builder")
    cfg.path("watch_state.json").unlink()
    [line] = watch_pass()[0]
    assert "BLOCK: need a key" in line and "STALLED" not in line and "unread" not in line


def test_a_sweep_whose_report_cannot_be_written_keeps_the_line_and_is_not_stamped(cfg, monkeypatch):
    class Gone:
        def write(self, text):
            return len(text)

        def flush(self):
            raise BrokenPipeError

    cfg["tmux"]["session"] = "factory-no-such-session"
    cfg["bus"]["hold"] = [{"from": "ship-check"}]
    bus.send(cfg.db, "router", "STALLED: the login change", sender="ship-check")
    monkeypatch.setattr(sys, "stdout", Gone())
    with pytest.raises(BrokenPipeError):
        sweep.main(["--no-ships", "--no-cost"], cfg=cfg)
    assert len(bus.inbox(cfg.db, "router", peek=True)) == 1
    assert not cfg.path(".last_full_scan").exists()
