import datetime as dt

import pytest

from factory import bus, panes, tracker, watch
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


def make(cfg, panes_by_window, clock, sent, killed=None):
    return Watcher(cfg, capture_fn=lambda target: panes_by_window.get(target.split(":", 1)[1]),
                   windows_fn=lambda: list(panes_by_window), send_fn=lambda t, x: sent.append((t, x)),
                   notify_fn=lambda *a: None, clock=clock, mode_fn=lambda target: False,
                   kill_fn=lambda t: (killed.append(t) if killed is not None else None) or True)


@pytest.mark.parametrize("walked_away", [True, False])
def test_a_scrolled_pane_gets_its_nudge_only_once_nobody_is_reading_it(setup, walked_away):
    cfg, sent, scrolled, t0 = setup, [], [True], bus.now_s().timestamp()
    bus.send(cfg.db, "builder", "please rebase", sender="router")

    def leave(target, idle_s):
        assert (target, idle_s) == ("factory:builder", 1800)
        scrolled[0] = not walked_away
        return walked_away

    def run(at):
        w = Watcher(cfg, capture_fn=lambda t: IDLE_CLAUDE, windows_fn=lambda: ["builder", "router"], mode_fn=lambda t: scrolled[0],
                    send_fn=lambda t, x: sent.append((t, x)), notify_fn=lambda *a: None, clock=Clock(t0 + at), leave_scroll_fn=leave)
        w.run()
        return "\n".join(w.log)

    assert "NUDGE-REFUSED builder: its pane is scrolled back" in run(200) and sent == []   # just seen: the reader may only have detached
    assert "NUDGE-REFUSED builder" in run(1900) and sent == []
    assert ("LEFT-SCROLL factory:builder" in run(2000)) is walked_away
    assert sent == ([("factory:builder", nudge_line("builder"))] if walked_away else [])


def test_a_second_scroll_gets_its_own_wait(setup):
    cfg, sent, scrolled, t0 = setup, [], [True], bus.now_s().timestamp()

    def leave(target, idle_s):
        scrolled[0] = False
        return True

    def run(at):
        w = Watcher(cfg, capture_fn=lambda t: IDLE_CLAUDE, windows_fn=lambda: ["builder", "router"], mode_fn=lambda t: scrolled[0],
                    send_fn=lambda t, x: sent.append(t), notify_fn=lambda *a: None, clock=Clock(t0 + at), leave_scroll_fn=leave)
        w.run()
        return "\n".join(w.log)

    bus.send(cfg.db, "builder", "please rebase", sender="router")
    assert "NUDGE-REFUSED builder" in run(200)
    scrolled[0] = False   # the reader went back to the live view and read the mail, so the next pass has nothing to send
    bus.inbox(cfg.db, "builder")
    run(320)
    bus.send(cfg.db, "builder", "one more thing", sender="router")
    scrolled[0] = True
    assert "LEFT-SCROLL" not in run(2100) and sent == []
    assert "LEFT-SCROLL" in run(3900) and sent == ["factory:builder"]


@pytest.mark.parametrize("name", ["router", "Router"])
@pytest.mark.parametrize("scrolled,why", [(True, "its pane is scrolled back or shows a tmux picker"), (False, "it gets the notices but has not read them")])
def test_the_routers_own_stuck_mail_reaches_the_owner_once(setup, scrolled, why, name):
    setup["router"]["name"] = name
    cfg, told, works, t0 = setup, [], [False], bus.now_s().timestamp()
    bus.send(cfg.db, "router", "merge ask", sender="builder")

    def owner(*a):
        told.append(a)
        return works[0]

    def run(at):
        Watcher(cfg, capture_fn=lambda t: IDLE_CLAUDE, windows_fn=lambda: ["builder", "router"], mode_fn=lambda t: scrolled,
                send_fn=lambda t, x: None, notify_fn=owner, clock=Clock(t0 + at), leave_scroll_fn=lambda t, s: False).run()

    run(4000)
    works[0] = True
    run(4120)   # the first notification failed, so it is sent again, and then rests
    run(4240)
    assert told == [("Router not reading", f"1 unread for {m} min; {why}.") for m in (66, 68)]


@pytest.mark.parametrize("fail", [OSError("gone"), watch.subprocess.TimeoutExpired("osascript", 5)])
def test_a_failed_desktop_notification_never_ends_the_pass(monkeypatch, fail):
    def boom(*a, **k):
        raise fail

    monkeypatch.setattr(watch.sys, "platform", "darwin")
    monkeypatch.setattr(watch.subprocess, "run", boom)
    assert watch.notify("t", "x") is False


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
    assert [s for s in sent if s[0].endswith("builder")] == []  # the watcher never types into a pane with a menu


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
    assert len(mail) == 1 and mail[0]["text"].startswith("RUN-DONE review-1 (row run-done-review-1): all good")
    make(cfg, {"router": IDLE_CLAUDE, "builder": IDLE_CLAUDE}, Clock(1e6 + 60), []).run()
    assert bus.inbox(cfg.db, "builder") == []                       # once per run, not every pass


def test_a_run_owner_named_by_window_or_unknown_resolves_to_a_read_mailbox(cfg):
    write_threads(cfg, [["router", "router"], ["builder", "b-win"]])
    for run, owner in (("by-window", "B-WIN"), ("stranger", "nobody")):
        d = cfg.path("runs", run)
        d.mkdir(parents=True)
        (d / "started").write_text("x")
        (d / "owner").write_text(owner)
        (d / "last.md").write_text("done")
    make(cfg, {"router": IDLE_CLAUDE, "b-win": IDLE_CLAUDE}, Clock(1e6), []).run()
    con = tracker.connect(cfg.db)
    assert tracker.get(con, "run-done-by-window")["owner"] == "builder"
    assert tracker.get(con, "run-done-stranger")["owner"] == "router"
    assert len(bus.inbox(cfg.db, "builder")) == 1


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


CANARY_APPROVAL = """ Bash command

   API_TOKEN=canary_secret curl https://example.com/canary_path

 Do you want to proceed?
 ❯ 1. Yes
   2. No

 Esc to cancel · Tab to amend
"""


def test_a_run_frozen_on_a_dialog_gets_a_fallback_naming_its_kind_and_no_request_text(setup):
    cfg = setup
    d = cfg.path("runs", "asks")
    d.mkdir(parents=True)
    (d / "started").write_text("x")
    panes_ = {"router": IDLE_CLAUDE, "run-asks": CANARY_APPROVAL}
    clock = Clock(1e6)
    make(cfg, panes_, clock, []).run()
    clock.t += cfg["watch"]["run_idle_s"] + 1
    make(cfg, panes_, clock, []).run()
    report = (d / "last.md").read_text()
    assert "tool permission dialog" in report
    mail = " ".join(m["text"] for m in bus.inbox(cfg.db, "router"))
    assert "RUN-DONE asks" in mail
    for canary in ("canary_secret", "canary_path"):
        assert canary not in report and canary not in mail


@pytest.mark.parametrize("screen", ["Do you want to create tests for it?\n❯ \n",
                                    "⏺ Apply this change to the parser? Then run the suite.\n❯ \n"])
def test_an_idle_run_that_printed_a_question_keeps_its_screen_tail(setup, screen):
    cfg = setup
    d = cfg.path("runs", "asked")
    d.mkdir(parents=True)
    (d / "started").write_text("x")
    panes_ = {"router": IDLE_CLAUDE, "run-asked": screen}
    clock = Clock(1e6)
    make(cfg, panes_, clock, []).run()
    clock.t += cfg["watch"]["run_idle_s"] + 1
    make(cfg, panes_, clock, []).run()
    report = (d / "last.md").read_text()
    assert "dialog" not in report and screen.splitlines()[0] in report


def test_a_fallback_summary_stops_before_the_pane_copy_and_a_normal_report_keeps_its_block(tmp_path):
    from factory import watch
    report = tmp_path / "last.md"
    report.write_text("# NO REPORT: short reason.\n\n~~~\nscreen text canary_screen\n~~~\n")
    assert watch.summarize_report(report) == "# NO REPORT: short reason."
    report.write_text("# Done\n~~~\n3 tests passed\n~~~\n")
    assert watch.summarize_report(report) == "# Done ~~~ 3 tests passed ~~~"


def test_an_approval_the_screen_state_misses_still_gets_no_screen_copy(setup):
    cfg = setup
    d = cfg.path("runs", "narrow")
    d.mkdir(parents=True)
    (d / "started").write_text("x")
    # A narrow pane: the last option wraps over many lines, so the question and options sit above the lines the
    # screen-state check reads, while the dialog reader still finds the question.
    narrow = CANARY_APPROVAL.replace("\n Esc to cancel · Tab to amend\n", "").replace(
        "   2. No\n", "   2. No, and tell the agent\n" + "".join(f"      what to do word{i}\n" for i in range(16)))
    assert panes.state(narrow) != "dialog" and panes.dialog(narrow)[0] == "tool permission"
    panes_ = {"router": IDLE_CLAUDE, "run-narrow": narrow}
    clock = Clock(1e6)
    make(cfg, panes_, clock, []).run()
    clock.t += cfg["watch"]["run_idle_s"] + 1
    make(cfg, panes_, clock, []).run()
    report = (d / "last.md").read_text()
    assert "tool permission dialog" in report and "canary_secret" not in report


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


def test_finished_run_pushes_one_compact_bus_notice_and_deduplicates(setup):
    cfg = setup
    d = cfg.path("runs", "sample-run")
    d.mkdir(parents=True)
    (d / "started").write_text("2026-12-13T03:00:00Z\n")
    (d / "owner").write_text("router\n")
    last = d / "last.md"
    last.write_text("\n# Summary\n" + ("word " * 80) + "TAIL-BEYOND-200\n")

    clock = Clock(1_000_000)
    panes_ = {"router": IDLE_CLAUDE, "builder": IDLE_CLAUDE}
    make(cfg, panes_, clock, []).run()
    msgs = bus.inbox(cfg.db, "router")
    assert len(msgs) == 1
    assert msgs[0]["sender"] == "watch"
    assert "RUN-DONE sample-run (row run-done-sample-run):" in msgs[0]["text"]
    assert "# Summary word word" in msgs[0]["text"]
    assert "TAIL-BEYOND-200" not in msgs[0]["text"]
    assert str(last) in msgs[0]["text"]

    # Second pass must not push a duplicate bus notice.
    clock.t += 120
    make(cfg, panes_, clock, []).run()
    assert bus.inbox(cfg.db, "router") == []

    # Fallback pushes to custom owner, and a real last.md written later re-pushes once.
    fb = cfg.path("runs", "stalled")
    fb.mkdir(parents=True)
    (fb / "started").write_text("x\n")
    (fb / "owner").write_text("builder\n")
    make(cfg, panes_, clock, []).run()
    bmsgs = bus.inbox(cfg.db, "builder")
    assert len(bmsgs) == 1 and "NO REPORT" in bmsgs[0]["text"] and str(fb / "last.md") in bmsgs[0]["text"]

    (fb / "last.md").write_text("DONE: fixed and tested\n")
    clock.t += 120
    make(cfg, panes_, clock, []).run()
    bmsgs2 = bus.inbox(cfg.db, "builder")
    assert len(bmsgs2) == 1 and "DONE: fixed and tested" in bmsgs2[0]["text"]


def test_usage_limit_alerts_once_per_episode_and_rearms_after_recovery(setup):
    from tests.conftest import LIMIT

    cfg = setup
    clock = Clock(1_000_000)
    after = cfg["watch"]["dialog_after_s"]
    states = {"router": IDLE_CLAUDE, "builder": LIMIT}

    make(cfg, states, clock, []).run()
    assert bus.inbox(cfg.db, "router") == []

    clock.t += after + 20
    make(cfg, states, clock, []).run()
    msgs = bus.inbox(cfg.db, "router")
    assert len(msgs) == 1
    assert "USAGE LIMIT: builder" in msgs[0]["text"]
    assert "limit-builder" in msgs[0]["text"]

    # Still parked at limit 3 hours later: no repeat alert.
    clock.t += 3 * 3600
    make(cfg, states, clock, []).run()
    assert bus.inbox(cfg.db, "router") == []

    # Pane recovers: episode clears.
    states["builder"] = IDLE_CLAUDE
    clock.t += 60
    make(cfg, states, clock, []).run()
    assert tracker.get(tracker.connect(cfg.db), "limit-builder")["state"] == "done"
    assert bus.inbox(cfg.db, "router") == []

    # New limit episode alerts once again.
    states["builder"] = LIMIT
    clock.t += 60
    make(cfg, states, clock, []).run()
    clock.t += after + 20
    make(cfg, states, clock, []).run()
    msgs2 = bus.inbox(cfg.db, "router")
    assert len(msgs2) == 1 and "USAGE LIMIT: builder" in msgs2[0]["text"]


def test_a_read_run_window_closes_once_its_text_holds_still(setup):
    cfg = setup
    d = cfg.path("runs", "done-1")
    d.mkdir(parents=True)
    for f, t in (("started", "x"), ("owner", "builder"), ("last.md", "ok")):
        (d / f).write_text(t)
    panes_, clock, killed = {"router": IDLE_CLAUDE, "builder": IDLE_CLAUDE, "run-done-1": "result shown"}, Clock(1e6), []
    make(cfg, panes_, clock, [], killed).run()                       # reported; row open: the owner has not read it
    clock.t += 3600
    make(cfg, panes_, clock, [], killed).run()
    assert killed == []
    con = tracker.connect(cfg.db)
    con.execute("UPDATE items SET state='done' WHERE id='run-done-done-1'")
    con.commit()
    make(cfg, panes_, clock, [], killed).run()                       # read: first sight of its text
    panes_["run-done-1"] = "owner typed a question"
    clock.t += 700
    make(cfg, panes_, clock, [], killed).run()                       # text changed: wait again
    assert killed == []
    clock.t += 601
    make(cfg, panes_, clock, [], killed).run()
    assert killed == ["factory:run-done-1"]


def test_board_work_tells_an_idle_lane_once_and_a_lapsed_lease_tells_the_poster(setup):

    from factory import board
    from factory.watch import board_line
    cfg = setup
    t0 = bus.now_s()
    con = board.connect(cfg.db)
    board.post(con, "router", "builder", "fix the parser", "brief", at=t0)
    sent = []
    make(cfg, {"builder": IDLE_CLAUDE, "router": IDLE_CLAUDE}, Clock(t0.timestamp() + 10), sent).run()
    assert sent == [("factory:builder", board_line("builder", 1))]
    make(cfg, {"builder": IDLE_CLAUDE, "router": IDLE_CLAUDE}, Clock(t0.timestamp() + 60), sent).run()
    assert len(sent) == 1  # cooldown
    board.claim(con, "builder", "builder", "30m", at=t0)
    make(cfg, {"builder": IDLE_CLAUDE, "router": IDLE_CLAUDE}, Clock(t0.timestamp() + 31 * 60), sent).run()
    told = bus.inbox(cfg.db, "router")
    assert len(told) == 1 and "ran out" in told[0]["text"]
    make(cfg, {"builder": BUSY, "router": IDLE_CLAUDE}, Clock(t0.timestamp() + 32 * 60), sent).run()
    assert bus.inbox(cfg.db, "router") == []


def test_a_run_still_working_renews_its_owner_leases(setup):
    import datetime as dt

    from factory import board
    cfg = setup
    t0 = bus.now_s()
    con = board.connect(cfg.db)
    board.post(con, "router", "builder", "long build", at=t0)
    board.claim(con, "builder", "builder", "30m", at=t0)
    run = cfg.path("runs") / "long"
    run.mkdir(parents=True)
    (run / "started").write_text("x")
    (run / "owner").write_text("builder")
    make(cfg, {"builder": BUSY, "router": IDLE_CLAUDE, "run-long": BUSY}, Clock(t0.timestamp() + 25 * 60), [] ).run()
    row = con.execute("SELECT lease_until FROM board").fetchone()
    assert row[0] == board.fmt_s(t0 + dt.timedelta(minutes=55))


def test_board_work_waits_while_the_thread_has_unread_mail(setup):
    from factory import board
    cfg = setup
    t0 = bus.now_s()
    board.post(board.connect(cfg.db), "router", "builder", "job", at=t0)
    bus.send(cfg.db, "builder", "PAUSE", sender="router", at=t0)
    sent = []
    make(cfg, {"builder": IDLE_CLAUDE, "router": IDLE_CLAUDE}, Clock(t0.timestamp() + 200), sent).run()
    assert sent == [("factory:builder", nudge_line("builder"))]  # the mail line only


def test_a_board_error_does_not_stop_the_pass(setup, monkeypatch):
    import sqlite3

    from factory import board
    cfg = setup
    monkeypatch.setattr(board, "free_lanes", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("locked")))
    bus.send(cfg.db, "builder", "x", sender="router")
    sent = []
    log = make(cfg, {"builder": IDLE_CLAUDE, "router": IDLE_CLAUDE}, Clock(bus.now_s().timestamp() + 200), sent).run()
    assert sent == [("factory:builder", nudge_line("builder"))] and any("BOARD-ERROR" in x for x in log)
    assert cfg.path("watch.heartbeat").exists()


def test_a_board_send_that_fails_leaves_the_rest_of_the_pass_running(setup):
    import subprocess

    from factory import board
    cfg = setup
    t0 = bus.now_s()
    board.post(board.connect(cfg.db), "router", "builder", "job", at=t0)

    def closed(target, text):
        raise subprocess.CalledProcessError(1, "tmux")
    w = Watcher(cfg, capture_fn=lambda target: IDLE_CLAUDE, windows_fn=lambda: ["builder", "router"], send_fn=closed,
                notify_fn=lambda *a: None, clock=Clock(t0.timestamp() + 10), mode_fn=lambda target: False)
    log = w.run()
    assert any("BOARD-REFUSED builder: typing failed" in x for x in log) and cfg.path("watch.heartbeat").exists()


def test_a_pane_that_stopped_being_idle_since_the_pass_looked_gets_no_board_line(setup):
    from factory import board
    cfg = setup
    t0 = bus.now_s()
    board.post(board.connect(cfg.db), "router", "builder", "job", at=t0)
    captures = iter([IDLE_CLAUDE, BUSY])
    sent = []
    w = Watcher(cfg, capture_fn=lambda target: next(captures) if target.endswith("builder") else IDLE_CLAUDE,
                windows_fn=lambda: ["builder", "router"], send_fn=lambda t, x: sent.append((t, x)),
                notify_fn=lambda *a: None, clock=Clock(t0.timestamp() + 10), mode_fn=lambda target: False)
    log = w.run()
    assert sent == [] and any("BOARD-REFUSED builder: its pane is no longer idle" in x for x in log)


def test_mail_to_another_name_for_the_same_window_holds_board_work(cfg):
    from factory import board
    write_threads(cfg, [["router", "router"], ["planner", "planner"], ["planning", "planner"]])
    t0 = bus.now_s()
    bus.send(cfg.db, "planning", "PAUSE: hold new work", "router", at=t0)
    board.post(board.connect(cfg.db), "router", "planner", "plan the parser", at=t0)
    sent = []
    make(cfg, {"router": IDLE_CLAUDE, "planner": IDLE_CLAUDE}, Clock(t0.timestamp() + 10), sent).run()
    assert sent == []


def test_shared_window_renews_exact_owner_and_suppresses_work_on_other_alias(cfg):
    import datetime as dt

    from factory import board
    # Alias 'planning' listed BEFORE exact thread name 'planner' on the same window
    write_threads(cfg, [["router", "router"], ["planning", "planner"], ["planner", "planner"]])
    t0 = bus.now_s()
    con = board.connect(cfg.db)
    board.post(con, "router", "planner", "task one", at=t0)
    assert board.claim(con, "planner", "planner", at=t0)["id"] == "b1"
    board.post(con, "router", "planning", "task two on alias", at=t0)
    # Child run owned by 'planner' stays alive and changing across 35 minutes
    d = cfg.path("runs", "child")
    d.mkdir(parents=True)
    (d / "started").write_text("2026-01-01T00:00:00Z\n")
    (d / "owner").write_text("planner\n")
    sent = []
    # Pass 1 at +20m: renews planner's lease (not planning) and does NOT nudge planning while window is leased
    clk = Clock(t0.timestamp() + 20 * 60)
    log1 = make(cfg, {"router": IDLE_CLAUDE, "planner": IDLE_CLAUDE, "run-child": "working step 1"}, clk, sent).run()
    assert sent == [] and not any("BOARD-LAPSED" in x for x in log1)
    # Pass 2 at +35m (past original 30m lease): still renewed and no lapse notice
    clk.t = t0.timestamp() + 35 * 60
    log2 = make(cfg, {"router": IDLE_CLAUDE, "planner": IDLE_CLAUDE, "run-child": "working step 2"}, clk, sent).run()
    assert sent == [] and not any("BOARD-LAPSED" in x for x in log2)
    assert con.execute("SELECT state FROM board WHERE id='b1'").fetchone()[0] == "claimed"
    assert board.free_lanes(con, at=t0 + dt.timedelta(minutes=35)).get("planner") is None
    # board_line must not override FACTORY_WHO: a hosting window (planning) claiming lane planner keeps its own owner
    from factory.watch import board_line
    assert "FACTORY_WHO=" not in board_line("planner", 1) and "board claim --lane planner" in board_line("planner", 1)
    # Hosting window 'planning' runs the watcher's exact claim (owner=planning, lane=planner), launches child as planning,
    # renews past 30m with zero lapses, and finishes cleanly as planning.
    board.done(con, "planner", "b1", "cleanup", at=t0 + dt.timedelta(minutes=36))
    t1 = t0 + dt.timedelta(minutes=40)
    b3 = board.post(con, "router", "planner", "host-owned task", at=t1)
    claimed = board.claim(con, "planning", "planner", at=t1)
    assert claimed["id"] == b3 and claimed["lease_owner"] == "planning"
    (d / "owner").write_text("planning\n")
    clk.t = t1.timestamp() + 20 * 60
    log3 = make(cfg, {"router": IDLE_CLAUDE, "planner": IDLE_CLAUDE, "run-child": "step 3"}, clk, sent).run()
    clk.t = t1.timestamp() + 35 * 60
    log4 = make(cfg, {"router": IDLE_CLAUDE, "planner": IDLE_CLAUDE, "run-child": "step 4"}, clk, sent).run()
    assert not any("BOARD-LAPSED" in x for x in log3 + log4)
    board.done(con, "planning", b3, "finished by hosting window", at=t1 + dt.timedelta(minutes=36))
    assert con.execute("SELECT state, claims FROM board WHERE id=?", (b3,)).fetchone()[:2] == ("done", 1)


@pytest.mark.parametrize("pane, minutes, hears", [(BUSY, 15, True), (MENU, 15, True), (None, 15, True), (IDLE_CLAUDE, 15, False), (MENU, 0, False)])
def test_named_threads_hear_once_an_hour_that_nothing_reaches_the_router(setup, pane, minutes, hears):
    cfg, t0 = setup, bus.now_s().timestamp()
    cfg["watch"].update({"router_unreached_minutes": minutes, "router_unreached_tell": ["", "planner", "router"]})   # one bad name
    bus.send(cfg.db, "router", "merge ask", sender="builder")
    panes_now = {"builder": IDLE_CLAUDE, **({"router": pane} if pane else {})}

    def heard(at_min):
        make(cfg, panes_now, Clock(t0 + 200 + at_min * 60), []).run()
        return sum("THE ROUTER GETS NO MAIL" in m["text"] for m in bus.inbox(cfg.db, "planner", peek=True))

    assert [heard(m) for m in (0, 14, 16, 40, 80)] == ([0, 0, 1, 1, 2] if hears else [0] * 5)
    assert not any("GETS NO MAIL" in m["text"] for m in bus.inbox(cfg.db, "router", peek=True))


def test_the_minutes_start_again_once_the_router_can_be_typed_to(setup):
    cfg, t0 = setup, bus.now_s().timestamp()
    cfg["watch"].update({"router_unreached_minutes": 15, "router_unreached_tell": ["planner"]})
    bus.send(cfg.db, "router", "merge ask", sender="builder")
    for at_min, pane in ((0, BUSY), (10, IDLE_CLAUDE), (16, BUSY), (26, BUSY)):
        make(cfg, {"router": pane}, Clock(t0 + 200 + at_min * 60), []).run()
    assert bus.inbox(cfg.db, "planner", peek=True) == []
    make(cfg, {"router": BUSY}, Clock(t0 + 200 + 32 * 60), []).run()
    assert len(bus.inbox(cfg.db, "planner", peek=True)) == 1


def test_mail_read_between_two_passes_starts_the_minutes_again(setup):
    cfg, t0 = setup, bus.now_s()
    cfg["watch"].update({"router_unreached_minutes": 15, "router_unreached_tell": ["planner"]})

    def send(text, at_s):
        bus.send(cfg.db, "router", text, sender="builder", at=t0 + dt.timedelta(seconds=at_s))

    def run(at_s):
        make(cfg, {"router": BUSY}, Clock((t0 + dt.timedelta(seconds=at_s)).timestamp()), []).run()

    send("one", 0)
    run(200)
    bus.inbox(cfg.db, "router")
    send("two", 810)
    run(900)
    run(1110)
    assert bus.inbox(cfg.db, "planner", peek=True) == []


def test_new_mail_after_prior_mail_was_read_uses_short_cooldown_while_unread_mail_keeps_long_ceiling(setup):
    cfg = setup
    cfg["bus"].update({"nudge_after_s": 5, "nudge_cooldown_s": 600, "new_mail_cooldown_s": 15})
    t0 = bus.now_s()
    sent = []

    def pass_at(offset_s):
        w = make(cfg, {"builder": IDLE_CLAUDE, "router": IDLE_CLAUDE}, Clock(t0.timestamp() + offset_s), sent)
        w.run()
        return w

    bus.send(cfg.db, "builder", "msg 1", sender="router", at=t0)
    pass_at(10)
    assert len(sent) == 1

    # Msg 1 still unread + msg 2 arrives behind it -> oldest_id <= nudged_max -> full 600s ceiling holds.
    bus.send(cfg.db, "builder", "msg 2", sender="router", at=t0 + dt.timedelta(seconds=20))
    pass_at(40)
    assert len(sent) == 1

    # Thread reads msg 1 and msg 2, then msg 3 arrives -> brand-new mail uses new_mail_cooldown_s (15s).
    bus.inbox(cfg.db, "builder")
    bus.send(cfg.db, "builder", "msg 3", sender="router", at=t0 + dt.timedelta(seconds=45))
    w_wait = pass_at(55)  # 45s since last nudge (>=15s), age=10s (>=5s) -> delivered immediately
    assert len(sent) == 2 and w_wait.next_delay_s() is None

    # Msg 4 arrives right after msg 3 is read -> waits only until 15s since msg 3's nudge, not 600s.
    bus.inbox(cfg.db, "builder")
    bus.send(cfg.db, "builder", "msg 4", sender="router", at=t0 + dt.timedelta(seconds=56))
    w_cd = pass_at(62)  # age=6s (>=5s), but elapsed since nudge=7s (<15s) -> reports ~8s delay
    assert len(sent) == 2 and w_cd.next_delay_s() == pytest.approx(8.0)
    pass_at(70)  # elapsed=15s -> delivered
    assert len(sent) == 3


def test_legacy_state_without_nudged_max_keeps_full_cooldown_on_upgrade(setup):
    cfg = setup
    cfg["bus"].update({"nudge_after_s": 5, "nudge_cooldown_s": 600, "new_mail_cooldown_s": 15})
    t0 = bus.now_s()
    bus.send(cfg.db, "builder", "already nudged before upgrade", sender="router", at=t0)
    cfg.path("watch_state.json").write_text(f'{{"nudge:builder": {t0.timestamp() + 10}}}')
    sent = []
    make(cfg, {"builder": IDLE_CLAUDE, "router": IDLE_CLAUDE}, Clock(t0.timestamp() + 60), sent).run()
    assert sent == []


def test_fast_pass_skips_blockers_runs_and_disk_while_renewing_live_run_leases(setup):
    from factory import board
    cfg = setup
    cfg["bus"]["nudge_after_s"] = 5
    t0 = bus.now_s()
    con = board.connect(cfg.db)
    board.post(con, "router", "builder", "long build", at=t0)
    board.claim(con, "builder", "builder", "30m", at=t0)
    run = cfg.path("runs", "long")
    run.mkdir(parents=True)
    (run / "started").write_text("x")
    (run / "owner").write_text("builder")
    bus.send(cfg.db, "router", "ping", sender="builder", at=t0)
    sent = []
    disk_calls = []
    w = Watcher(
        cfg,
        capture_fn=lambda t: {"router": IDLE_CLAUDE, "builder": MENU, "run-long": BUSY}.get(t.split(":", 1)[1]),
        windows_fn=lambda: ["router", "builder", "run-long"],
        send_fn=lambda t, x: sent.append((t, x)),
        notify_fn=lambda *a: None,
        clock=Clock(t0.timestamp() + 25 * 60),
        mode_fn=lambda t: False,
        free_gb_fn=lambda: disk_calls.append(1) or 1.0,
    )
    w.run(full=False)
    assert sent == [("factory:router", nudge_line("router"))]
    assert disk_calls == []  # disk skipped on fast pass
    assert tracker.find(tracker.connect(cfg.db), "dialog-builder") is None  # blockers skipped on fast pass
    assert con.execute("SELECT lease_until FROM board").fetchone()[0] == board.fmt_s(t0 + dt.timedelta(minutes=55))
    assert not any("BOARD-LAPSED" in x for x in w.log)


def test_next_delay_reflects_too_new_busy_and_blocked_panes(setup):
    cfg = setup
    cfg["bus"]["nudge_after_s"] = 5
    cfg["watch"].update({"loop_busy_retry_s": 5, "loop_blocked_retry_s": 30})
    t0 = bus.now_s()
    bus.send(cfg.db, "builder", "hi", sender="router", at=t0)

    w_new = make(cfg, {"builder": IDLE_CLAUDE, "router": IDLE_CLAUDE}, Clock(t0.timestamp() + 2), [])
    w_new.run(full=False)
    assert w_new.next_delay_s() == pytest.approx(3.0)

    w_busy = make(cfg, {"builder": BUSY, "router": IDLE_CLAUDE}, Clock(t0.timestamp() + 10), [])
    w_busy.run(full=False)
    assert w_busy.next_delay_s() == pytest.approx(5.0)

    w_dlg = make(cfg, {"builder": MENU, "router": IDLE_CLAUDE}, Clock(t0.timestamp() + 10), [])
    w_dlg.run(full=False)
    assert w_dlg.next_delay_s() == pytest.approx(30.0)


def test_watch_loop_wakes_on_bus_wake_retries_and_runs_periodic_full_pass(setup):
    from factory import board
    cfg = setup
    cfg["watch"].update({"loop_poll_s": 1, "loop_full_s": 120})
    clk = Clock(1000.0)
    calls = []
    emitted = []

    def runner(full):
        calls.append((clk.t, full))
        if len(calls) == 1:
            return (["pass1"], None)
        if len(calls) == 2:
            # Simulate a mid-pass wake: bus.send fires while pass 2 is executing.
            bus.send(cfg.db, "builder", "mid-pass", sender="router")
            return (["pass2"], 4.0)
        if len(calls) == 3:
            raise RuntimeError("transient sqlite busy")
        return (["pass4"], None)

    def fake_sleep(dt_s):
        clk.t += dt_s
        if len(calls) == 1 and clk.t >= 1002.0:
            board.post(board.connect(cfg.db), "router", "builder", "wake via board")

    watch.watch_loop(cfg, runner=runner, clock=clk, sleep_fn=fake_sleep, max_passes=5, on_lines=emitted.extend)
    # Pass 1: startup full pass at t=1000; Pass 2: fast wake at t=1002; Pass 3: immediate mid-pass wake at t=1002;
    # Pass 4: blocked retry (+30s after exception) at t=1032; Pass 5: periodic full pass (+120s) at t=1120.
    assert [full for _, full in calls] == [True, False, False, False, True]
    assert calls[0][0] == pytest.approx(1000.0)
    assert calls[1][0] == pytest.approx(1002.0)
    assert calls[2][0] == pytest.approx(1002.0)
    assert calls[3][0] == pytest.approx(1032.0)
    assert calls[4][0] == pytest.approx(1120.0)
    assert any("WATCH-ERROR RuntimeError" in x for x in emitted)


def test_watch_main_skips_cleanly_when_lock_is_held(setup, monkeypatch):
    cfg = setup
    ran = []
    monkeypatch.setattr(watch.Watcher, "run", lambda self, full=True: ran.append(full) or [])
    with watch._watch_lock(cfg, blocking=True) as got:
        assert got is True
        assert watch.main([], cfg=cfg) == 0
    assert ran == []
    assert watch.main([], cfg=cfg) == 0
    assert ran == [True]


def test_inline_burst_schedules_short_cooldown_for_unshown_messages(setup, monkeypatch):
    import textwrap
    monkeypatch.setattr(watch, "TOOK_WAITS", (0,))
    cfg = setup
    cfg["bus"].update({"inline_mail": ["builder"], "nudge_after_s": 5, "nudge_cooldown_s": 600, "new_mail_cooldown_s": 15})
    t0 = bus.now_s()
    # 4 ordinary messages (~607 chars each): only #1 fits whole in inline.LIMIT (780 chars), leaving #2-#4 unshown.
    for i in range(1, 5):
        bus.send(cfg.db, "builder", f"item {i} " + ("x" * 600), sender="router", at=t0)

    def nudge_at(offset_s):
        typed, screen = [], [IDLE_CLAUDE]

        def send_fn(_t, line):
            typed.append(line)
            screen[0] = "❯ " + "\n  ".join(textwrap.wrap(line, 70)) + "\n" + IDLE_CLAUDE

        w = Watcher(cfg, capture_fn=lambda t: screen[0], windows_fn=lambda: ["builder", "router"],
                    send_fn=send_fn, notify_fn=lambda *a: None, clock=Clock(t0.timestamp() + offset_s),
                    mode_fn=lambda t: False)
        w.run(full=False)
        return typed, w

    typed1, w1 = nudge_at(10)
    assert len(typed1) == 1 and "#1 router:" in typed1[0] and "#2" not in typed1[0]
    assert [m["id"] for m in bus.inbox(cfg.db, "builder", peek=True)] == [2, 3, 4]
    assert w1.next_delay_s() == pytest.approx(15.0)

    # At +25s (15s later, NOT 600s): #2 is delivered and marked read.
    typed2, w2 = nudge_at(25)
    assert len(typed2) == 1 and "#2 router:" in typed2[0]
    assert [m["id"] for m in bus.inbox(cfg.db, "builder", peek=True)] == [3, 4]
    assert w2.next_delay_s() == pytest.approx(15.0)

    # Drain remaining, then verify a long previewed message (#5) + unshown (#6) stays on full 600s cooldown.
    bus.inbox(cfg.db, "builder")
    bus.send(cfg.db, "builder", "z" * 900, sender="router", at=t0 + dt.timedelta(seconds=30))
    bus.send(cfg.db, "builder", "after long", sender="router", at=t0 + dt.timedelta(seconds=30))
    typed3, w3 = nudge_at(45)
    assert len(typed3) == 1 and "«zzz" in typed3[0]
    assert w3.next_delay_s() is None
    typed4, _ = nudge_at(70)
    assert typed4 == []  # #5 was previewed and stays unread -> full 600s ceiling holds


def test_inbox_read_wakes_loop_for_ready_board_work(setup):
    from factory import board
    cfg = setup
    cfg["bus"].update({"nudge_after_s": 5, "nudge_cooldown_s": 600})
    cfg["watch"].update({"loop_poll_s": 1, "loop_full_s": 120})
    t0 = bus.now_s()
    bus.send(cfg.db, "builder", "urgent note", sender="router", at=t0)
    board.post(board.connect(cfg.db), "router", "builder", "queued board task", at=t0)
    clk = Clock(t0.timestamp() + 5)
    sent = []

    def runner(full):
        w = make(cfg, {"builder": IDLE_CLAUDE, "router": IDLE_CLAUDE}, clk, sent)
        return w.run(full=full), w.next_delay_s()

    def fake_sleep(dt_s):
        clk.t += dt_s
        if len(sent) == 1 and clk.t >= t0.timestamp() + 7:
            bus.inbox(cfg.db, "builder")

    watch.watch_loop(cfg, runner=runner, clock=clk, sleep_fn=fake_sleep, max_passes=2, on_lines=lambda _: None)
    assert len(sent) == 2
    assert sent[0][1] == nudge_line("builder")
    assert sent[1][1] == watch.board_line("builder", 1)
    assert clk.t < t0.timestamp() + 15  # woke right after inbox read, not at +120s full pass
