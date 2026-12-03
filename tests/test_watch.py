import pytest

from factory import bus, tracker
from factory.watch import Watcher, nudge_line
from tests.conftest import BUSY, IDLE_CLAUDE, MENU, write_threads


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def setup(cfg):
    write_threads(cfg, [["router", "router"], ["builder", "builder"]])
    return cfg


def make(cfg, panes_by_window, clock, sent):
    return Watcher(cfg, capture_fn=lambda target: panes_by_window.get(target.split(":", 1)[1]),
                   windows_fn=lambda: list(panes_by_window), send_fn=lambda t, x: sent.append((t, x)),
                   notify_fn=lambda *a: None, clock=clock)


def test_nudges_an_idle_pane_once_per_cooldown(setup):
    cfg = setup
    bus.send(cfg.db, "builder", "please rebase", sender="router")
    t0 = bus.now_s().timestamp()
    sent = []
    make(cfg, {"builder": IDLE_CLAUDE, "router": IDLE_CLAUDE}, Clock(t0 + 30), sent).run()
    assert sent == []  # too new
    make(cfg, {"builder": IDLE_CLAUDE, "router": IDLE_CLAUDE}, Clock(t0 + 200), sent).run()
    assert sent == [("factory:builder", nudge_line("builder"))]
    assert "please rebase" not in sent[0][1]  # never the message itself
    make(cfg, {"builder": IDLE_CLAUDE, "router": IDLE_CLAUDE}, Clock(t0 + 300), sent).run()
    assert len(sent) == 1  # cooldown


def test_busy_pane_is_not_nudged_and_stuck_mail_alerts_the_router(setup):
    cfg = setup
    bus.send(cfg.db, "builder", "x", sender="router")
    t0 = bus.now_s().timestamp()
    sent = []
    make(cfg, {"builder": BUSY, "router": IDLE_CLAUDE}, Clock(t0 + 4000), sent).run()
    assert not [s for s in sent if s[0].endswith("builder")]
    alerts = bus.inbox(cfg.db, "router")
    assert alerts and "Mail stuck: builder" in alerts[0]["text"]


def test_dialog_goes_on_the_owner_view_and_clears(setup):
    cfg = setup
    sent = []
    clock = Clock(1_000_000)
    make(cfg, {"builder": MENU, "router": IDLE_CLAUDE}, clock, sent).run()
    con = tracker.connect(cfg.db)
    assert tracker.find(con, "dialog-builder") is None  # not yet: under dialog_after_s
    clock.t += 200
    make(cfg, {"builder": MENU, "router": IDLE_CLAUDE}, clock, sent).run()
    row = tracker.get(tracker.connect(cfg.db), "dialog-builder")
    assert row["tier"] == 1 and row["state"] == "open"
    clock.t += 120
    make(cfg, {"builder": IDLE_CLAUDE, "router": IDLE_CLAUDE}, clock, sent).run()
    assert tracker.get(tracker.connect(cfg.db), "dialog-builder")["state"] == "done"
    assert sent == []  # the watcher never types into a pane with a menu


def test_finished_run_opens_a_row_for_its_owner(setup):
    cfg = setup
    d = cfg.path("runs", "review-1")
    d.mkdir(parents=True)
    (d / "started").write_text("x")
    (d / "owner").write_text("builder")
    (d / "last.md").write_text("all good")
    make(cfg, {"router": IDLE_CLAUDE, "builder": IDLE_CLAUDE}, Clock(1e6), []).run()
    row = tracker.get(tracker.connect(cfg.db), "run-done-review-1")
    assert row["owner"] == "builder" and row["state"] == "open"
    assert (d / "reported").exists()


def test_closed_run_window_gets_a_fallback_report(setup):
    cfg = setup
    d = cfg.path("runs", "gone")
    d.mkdir(parents=True)
    (d / "started").write_text("x")
    make(cfg, {"router": IDLE_CLAUDE}, Clock(1e6), []).run()
    assert (d / "last.md").read_text().startswith("# NO REPORT")
    assert tracker.find(tracker.connect(cfg.db), "run-done-gone") is not None


def test_frozen_run_window_gets_a_fallback_after_idle_time(setup):
    cfg = setup
    d = cfg.path("runs", "stuck")
    d.mkdir(parents=True)
    (d / "started").write_text("x")
    panes_ = {"router": IDLE_CLAUDE, "run-stuck": "same screen"}
    clock = Clock(1e6)
    make(cfg, panes_, clock, []).run()
    assert not (d / "last.md").exists()
    clock.t += cfg["watch"]["run_idle_s"] + 1
    make(cfg, panes_, clock, []).run()
    assert "has not changed" in (d / "last.md").read_text()


def test_disk_low_alerts_once_then_recovers(cfg):
    from factory import bus, watch
    free = [5.0]
    w = watch.Watcher(cfg, windows_fn=lambda: set(), capture_fn=lambda t: None, clock=lambda: 1000.0, free_gb_fn=lambda: free[0])
    w.disk()
    w.disk()
    msgs = bus.inbox(cfg.db, "router")
    assert len(msgs) == 1 and msgs[0]["text"].startswith("DISK LOW: 5 GB")
    free[0] = 22.0
    w.disk()
    assert bus.inbox(cfg.db, "router") == []
    free[0] = 30.0
    w.disk()
    assert bus.inbox(cfg.db, "router")[0]["text"].startswith("Disk recovered")
