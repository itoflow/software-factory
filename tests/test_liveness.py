import datetime as dt
import os
import time

from factory import bus, liveness


def _watches(cfg, rows):
    cfg["watches"] = rows


def test_a_stale_log_and_a_gone_process_are_flagged_once_a_day(cfg, tmp_path):
    stale = tmp_path / "stale.log"
    stale.write_text("x")
    old = time.time() - 3600
    os.utime(stale, (old, old))
    fresh = tmp_path / "fresh.log"
    fresh.write_text("x")
    _watches(cfg, [
        {"name": "stalewatch", "owner": "alpha", "log": str(stale), "match": "stale_watch.py"},
        {"name": "livewatch", "owner": "alpha", "log": str(fresh), "match": "live_watch.py"},
        {"name": "over", "owner": "alpha", "log": str(stale), "match": "x", "until": "2020-01-01T00:00Z"},
    ])
    cmds = ["python3 live_watch.py --every 300"]
    at = dt.datetime.fromtimestamp(old + 3600, dt.UTC)
    out = liveness.check(cfg, cmds=cmds, at=at)
    assert out[0] == "watches: 2 listed, 1 down"
    assert out[1] == "   DOWN stalewatch (alpha): log not written for 60 min; process gone (a reboot or crash stops it)"
    assert [m["text"][:22] for m in bus.inbox(cfg.db, "alpha")] == ["[liveness:stalewatch] "]
    liveness.check(cfg, cmds=cmds, at=at)
    assert bus.inbox(cfg.db, "alpha") == []


def test_a_scheduled_watch_is_judged_by_its_process_and_its_done_line(cfg, tmp_path):
    done = tmp_path / "done.log"
    done.write_text("01:45 first look\n03:40 FINISHED\n")
    old = time.time() - 5 * 3600
    os.utime(done, (old, old))
    _watches(cfg, [
        {"name": "sched", "owner": "alpha", "log": str(tmp_path / "not-yet.log"), "match": "sched.py", "quiet_min": 0},
        {"name": "finished", "owner": "alpha", "log": str(done), "match": "gone.py", "quiet_min": 0, "done": "FINISHED"},
    ])
    out = liveness.check(cfg, dry=True, cmds=[], at=dt.datetime.now(dt.UTC))
    assert out[:2] == ["watches: 2 listed, 1 down", "   DOWN sched (alpha): process gone (a reboot or crash stops it)"]
    assert bus.inbox(cfg.db, "alpha") == []                                              # dry run
