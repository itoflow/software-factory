import datetime as dt
import os
import signal
import subprocess
import sys
import time

from factory import bus, liveness


def sent(cfg):
    """Every liveness message ever sent, read or not."""
    con = bus.connect(cfg.db)
    try:
        return [r[0] for r in con.execute("SELECT text FROM messages WHERE sender='liveness' ORDER BY id")]
    finally:
        con.close()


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


def test_a_new_kind_of_problem_the_same_day_still_sends(cfg, tmp_path):
    log = tmp_path / "w.log"
    log.write_text("x")
    old = time.time() - 3600
    os.utime(log, (old, old))
    _watches(cfg, [{"name": "w", "owner": "alpha", "log": str(log), "match": "w.py"}])
    at = dt.datetime.fromtimestamp(old + 3600, dt.UTC)
    alive = ["python3 w.py"]
    liveness.check(cfg, cmds=alive, at=at)                     # the log is quiet
    liveness.check(cfg, cmds=alive, at=at)                     # the same problem: no second line
    assert len(sent(cfg)) == 1 and sent(cfg)[0].startswith("[liveness:w] (quiet) ")
    liveness.check(cfg, cmds=[], at=at)                        # the process went too: a new kind
    liveness.check(cfg, cmds=[], at=at)
    assert [m.split(" your watch")[0] for m in sent(cfg)] == ["[liveness:w] (quiet)", "[liveness:w] (gone+quiet)"]
    log.unlink()
    liveness.check(cfg, cmds=[], at=at)                        # the log vanished: another kind
    assert sent(cfg)[-1].startswith("[liveness:w] (gone+missing) ")
    assert len(sent(cfg)) == 3


def test_reason_names_each_kind_once_in_order():
    assert liveness.reason(["log not written for 60 min"]) == "quiet"
    assert liveness.reason(["log missing", liveness.GONE]) == "gone+missing"
    assert liveness.reason(["log not written for 5 min", "log not written for 9 min"]) == "quiet"


def test_a_stopped_process_does_not_count_as_running(cfg, tmp_path):
    mark = "liveness-test-mark-7"
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", mark])
    try:
        _watches(cfg, [{"name": "stoppable", "owner": "alpha", "log": str(tmp_path / "none.log"), "match": mark, "quiet_min": 0}])
        time.sleep(0.3)
        assert liveness.check(cfg, dry=True)[0] == "watches: 1 listed, 0 down"
        os.kill(p.pid, signal.SIGSTOP)
        time.sleep(0.3)
        out = liveness.check(cfg, dry=True)
        assert out[0] == "watches: 1 listed, 1 down" and "process gone" in out[1]
    finally:
        p.kill()
        p.wait()
