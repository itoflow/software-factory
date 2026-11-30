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
