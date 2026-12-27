import datetime as dt
import sys
import threading
import time

import pytest
from conftest import write_threads

from factory import bus, standing, sweep

DAY0 = dt.datetime(2026, 1, 20, 7, tzinfo=dt.UTC)


@pytest.fixture
def work(cfg):
    write_threads(cfg, [[n, n, "shell", "", "", "/tmp", "", ""] for n in ("router", "writer")])

    def listed(command, days=2, owner="writer", **more):
        cfg["standing"] = [{"name": "blog", "owner": owner, "days": days, "command": command, **more}]
        return cfg
    return listed


def mail(cfg, who):
    return [m["text"] for m in bus.inbox(cfg.db, who)]


def test_the_owner_hears_once_a_day_until_there_is_a_new_result(work, tmp_path):
    log = tmp_path / "posts.txt"
    log.write_text("2026-01-18 a post\n2026-01-11 an older one\n")
    cfg = work(f"cat {log}", what="a post published")
    heard = []
    for d in range(4):
        for hour in (0, 1):
            standing.check(cfg, at=DAY0 + dt.timedelta(days=d, hours=hour))
        heard.append(len(mail(cfg, "writer")))
        if d == 2:
            log.write_text("2026-01-23 a new post\n")
    assert heard == [0, 1, 1, 0]


def test_the_line_says_what_stopped_and_since_when(work):
    cfg = work("echo 2026-01-10", what="a post published")
    out = standing.check(cfg, at=DAY0)
    assert out == ["standing work: 1 listed, 1 stopped", "   STOPPED blog (writer): last on 2026-01-10, 10 days ago; its limit is 2", "   TOLD writer"]
    assert mail(cfg, "writer")[0].startswith("[standing:blog] standing work of yours has stopped (a post published): last on 2026-01-10")


@pytest.mark.parametrize("command, why", [
    ("echo 2026-01-20; exit 3", "ended with 3"),
    ("true", "printed no date"),
    ("echo 2026-13-40", "printed no date"),
    ("echo 2026-01-22", "still to come"),
    ("", "needs a command"),
    (42, "needs a command"),
])
def test_a_date_that_cannot_be_read_is_never_fine(work, command, why):
    cfg = work(command)
    assert why in standing.check(cfg, at=DAY0)[1]
    assert why in mail(cfg, "writer")[0]


@pytest.mark.parametrize("command", ["sleep 30", "sleep 30 | cat; echo 2026-01-20"])
def test_a_command_that_hangs_is_a_fault_and_is_ended_whole(work, monkeypatch, command):
    monkeypatch.setattr(standing, "TIMEOUT_S", 0.2)
    began = time.monotonic()
    assert "ran over" in standing.check(work(command), at=DAY0)[1]
    assert time.monotonic() - began < 10


def test_a_child_that_left_the_group_does_not_hold_up_the_check(work, monkeypatch):
    monkeypatch.setattr(standing, "TIMEOUT_S", 1)
    began = time.monotonic()
    cfg = work(f"{sys.executable} -c 'import os, time; os.setsid() if os.fork() == 0 else None; time.sleep(20)'")
    assert "ran over" in standing.check(cfg, at=DAY0)[1]
    assert time.monotonic() - began < 15


def test_two_checks_at_once_send_one_line(work):
    cfg = work("sleep 0.5; echo 2026-01-01")
    threads = [threading.Thread(target=standing.check, args=(cfg,), kwargs={"at": DAY0}) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(mail(cfg, "writer")) == 1


def test_what_the_command_printed_stays_out_of_the_mail(work):
    cfg = work("echo private 2026-01-01; echo hidden >&2; exit 1")
    text = "\n".join(standing.check(cfg, at=DAY0) + mail(cfg, "writer"))
    assert "private" not in text and "hidden" not in text


def test_a_local_day_one_ahead_of_utc_is_a_result(work):
    assert standing.check(work("echo 2026-01-21"), at=DAY0) == ["standing work: 1 listed, 0 stopped"]


def test_an_owner_without_a_mailbox_reaches_the_router_once_a_day(work):
    cfg = work("echo 2026-01-01", owner="gone")
    for hour in (0, 1):
        standing.check(cfg, at=DAY0 + dt.timedelta(hours=hour))
    (only,) = mail(cfg, "router")
    assert only.startswith("(for gone, who has no mailbox) [standing:blog]")


def test_a_dry_run_sends_nothing(work):
    cfg = work("echo 2026-01-01")
    assert standing.check(cfg, dry=True, at=DAY0)[-1] == "   WOULD TELL writer"
    assert mail(cfg, "writer") == []


def test_the_sweep_lists_it(work):
    out, _ = sweep.run(work("echo 2020-01-01"), ships=False, cost=False)
    assert "   standing work: 1 listed, 1 stopped" in out
