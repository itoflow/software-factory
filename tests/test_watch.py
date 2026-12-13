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


def test_a_second_dialog_after_the_first_cleared_is_a_new_episode(setup):
    cfg = setup
    clock = Clock(1_000_000)
    after = cfg["watch"]["dialog_after_s"]
    states = {"router": IDLE_CLAUDE, "builder": MENU}
    make(cfg, states, clock, []).run()
    clock.t += after + 20
    assert "RAISE dialog-builder" in " ".join(make(cfg, states, clock, []).run())
    states["builder"] = IDLE_CLAUDE
    clock.t += 5
    make(cfg, states, clock, []).run()
    assert tracker.get(tracker.connect(cfg.db), "dialog-builder")["state"] == "done"
    states["builder"] = MENU                                   # a different dialog, soon after
    clock.t += 5
    assert "RAISE" not in " ".join(make(cfg, states, clock, []).run())   # it waits dialog_after_s again
    clock.t += after + 20
    assert "RAISE dialog-builder" in " ".join(make(cfg, states, clock, []).run())
    assert tracker.get(tracker.connect(cfg.db), "dialog-builder")["state"] == "open"


def test_a_closed_window_ends_the_episode(setup):
    cfg = setup
    clock = Clock(1_000_000)
    after = cfg["watch"]["dialog_after_s"]
    make(cfg, {"router": IDLE_CLAUDE, "builder": MENU}, clock, []).run()
    clock.t += after + 20
    make(cfg, {"router": IDLE_CLAUDE, "builder": MENU}, clock, []).run()
    clock.t += 5
    make(cfg, {"router": IDLE_CLAUDE}, clock, []).run()          # the window closed
    assert tracker.get(tracker.connect(cfg.db), "dialog-builder")["state"] == "done"
    assert "dialog:builder" not in cfg.path("watch_state.json").read_text()
    again = {"router": IDLE_CLAUDE, "builder": MENU}             # the thread restarts on a new dialog
    clock.t += 5
    make(cfg, again, clock, []).run()
    clock.t += after + 20
    assert "RAISE dialog-builder" in " ".join(make(cfg, again, clock, []).run())
    assert tracker.get(tracker.connect(cfg.db), "dialog-builder")["state"] == "open"


def test_a_dialog_then_a_limit_in_the_same_window_each_alert(setup):
    from tests.conftest import LIMIT
    cfg = setup
    clock = Clock(1_000_000)
    after = cfg["watch"]["dialog_after_s"]
    states = {"router": IDLE_CLAUDE, "builder": MENU}
    make(cfg, states, clock, []).run()
    clock.t += after + 20
    make(cfg, states, clock, []).run()
    states["builder"] = LIMIT
    clock.t += 5
    make(cfg, states, clock, []).run()
    clock.t += after + 20
    make(cfg, states, clock, []).run()
    con = tracker.connect(cfg.db)
    assert tracker.get(con, "dialog-builder")["state"] == "done" and tracker.get(con, "limit-builder")["state"] == "open"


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
    mail = bus.inbox(cfg.db, "builder")
    assert len(mail) == 1 and "Run review-1 finished. all good" in mail[0]["text"]
    make(cfg, {"router": IDLE_CLAUDE, "builder": IDLE_CLAUDE}, Clock(1e6 + 60), []).run()
    assert bus.inbox(cfg.db, "builder") == []                       # once per run, not every pass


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
