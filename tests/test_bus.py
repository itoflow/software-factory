import pytest

from factory import bus, tracker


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
    bus.send(cfg.db, "a", "1", sender="router")
    bus.send(cfg.db, "a", "2", sender="router")
    bus.send(cfg.db, "b", "3", sender="router")
    got = {r["recipient"]: r["unread"] for r in bus.unread_by_recipient(cfg.db)}
    assert got == {"a": 2, "b": 1}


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
