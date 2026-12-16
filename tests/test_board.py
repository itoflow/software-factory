"""The board: threads pull leased tasks; two claims never get the same task."""
import datetime as dt
import threading

import pytest

from factory import board

T0 = dt.datetime(2027, 1, 14, 10, 0, tzinfo=dt.UTC)


@pytest.fixture
def con(tmp_path):
    return board.connect(tmp_path / "t.sqlite")


def test_claim_takes_the_oldest_ready_task_of_its_lane_with_a_lease(con):
    a = board.post(con, "planner", "builder", "first", "brief a", at=T0)
    board.post(con, "planner", "builder", "second", at=T0 + dt.timedelta(minutes=1))
    board.post(con, "planner", "reviewer", "other lane", at=T0)
    row = board.claim(con, "builder", "builder", "30m", at=T0 + dt.timedelta(minutes=2))
    assert (row["id"], row["brief"], row["lease_owner"], row["lease_until"]) == (a, "brief a", "builder", "2027-01-14T10:32:00Z")
    assert board.claim(con, "builder-2", "builder", at=T0 + dt.timedelta(minutes=2))["title"] == "second"
    assert board.claim(con, "builder-3", "builder", at=T0 + dt.timedelta(minutes=2)) is None


def test_a_task_waits_until_everything_it_follows_is_done(con):
    fix = board.post(con, "planner", "builder", "fix", at=T0)
    board.post(con, "planner", "reviewer", "review the fix", after=[fix], at=T0)
    assert board.claim(con, "reviewer", "reviewer", at=T0) is None
    board.claim(con, "builder", "builder", at=T0)
    board.done(con, "builder", fix, "pushed", at=T0)
    assert board.claim(con, "reviewer", "reviewer", at=T0)["title"] == "review the fix"


def test_a_lapsed_lease_goes_back_to_the_lane_and_is_reported_until_told(con):
    t = board.post(con, "planner", "builder", "job", at=T0)
    board.claim(con, "builder", "builder", "30m", at=T0)
    assert board.claim(con, "builder-2", "builder", at=T0 + dt.timedelta(minutes=29)) is None
    notices = board.lapsed(con, at=T0 + dt.timedelta(minutes=31))
    assert [(r["task_id"], r["lease_owner"]) for r in notices] == [(t, "builder")]
    assert len(board.lapsed(con, at=T0 + dt.timedelta(minutes=32))) == 1  # looking does not mark it told
    board.told(con, notices[0]["n"])
    assert board.lapsed(con, at=T0 + dt.timedelta(minutes=32)) == []
    row = board.claim(con, "builder-2", "builder", at=T0 + dt.timedelta(minutes=33))
    assert (row["lease_owner"], row["claims"], row["lapses"]) == ("builder-2", 2, 1)


def test_a_lease_taken_over_before_any_scan_still_reports_and_a_second_lapse_reports_again(con):
    board.post(con, "planner", "builder", "job", at=T0)
    board.claim(con, "builder", "builder", "30m", at=T0)
    board.claim(con, "builder-2", "builder", "30m", at=T0 + dt.timedelta(minutes=31))  # straight takeover
    board.claim(con, "builder-3", "builder", "30m", at=T0 + dt.timedelta(minutes=62))
    owners = [r["lease_owner"] for r in board.lapsed(con, at=T0 + dt.timedelta(minutes=63))]
    assert owners == ["builder", "builder-2"]


def test_renewing_never_revives_a_lapsed_lease_nor_shortens_a_long_one(con):
    t = board.post(con, "planner", "builder", "job", at=T0)
    board.claim(con, "builder", "builder", "2h", at=T0)
    board.renew(con, "builder", lease="30m", at=T0 + dt.timedelta(minutes=2))
    assert board._get(con, t)["lease_until"] == "2027-01-14T12:00:00Z"
    assert board.renew(con, "builder", at=T0 + dt.timedelta(hours=2, seconds=1)) == []
    with pytest.raises(board.BoardError):
        board.renew(con, "builder", t, at=T0 + dt.timedelta(hours=2, seconds=1))


def test_a_blank_lane_or_a_comma_in_an_id_is_refused(con):
    with pytest.raises(board.BoardError):
        board.post(con, "planner", "", "job")
    with pytest.raises(board.BoardError):
        board.post(con, "planner", "builder", "job", task_id="a,b")


def test_free_lanes_skips_a_lane_whose_thread_holds_a_live_lease(con):
    board.post(con, "planner", "builder", "one", at=T0)
    board.post(con, "planner", "builder", "two", at=T0)
    board.post(con, "planner", "reviewer", "three", at=T0)
    assert board.free_lanes(con, T0) == {"builder": 2, "reviewer": 1}
    board.claim(con, "builder", "builder", at=T0)
    assert board.free_lanes(con, T0) == {"reviewer": 1}


def test_renewing_keeps_the_task_and_only_the_holder_may_renew(con):
    t = board.post(con, "planner", "builder", "long build", at=T0)
    board.claim(con, "builder", "builder", "30m", at=T0)
    assert board.renew(con, "builder", lease="30m", at=T0 + dt.timedelta(minutes=25)) == [t]
    assert board.claim(con, "builder-2", "builder", at=T0 + dt.timedelta(minutes=40)) is None
    with pytest.raises(board.BoardError):
        board.renew(con, "builder-2", t, at=T0 + dt.timedelta(minutes=40))


def test_release_returns_the_task_and_another_thread_cannot_finish_a_live_lease(con):
    t = board.post(con, "planner", "builder", "job", at=T0)
    board.claim(con, "builder", "builder", at=T0)
    with pytest.raises(board.BoardError):
        board.done(con, "builder-2", t, "not mine", at=T0)
    board.release(con, "builder", t, "blocked on a key", at=T0)
    assert board.claim(con, "builder-2", "builder", at=T0)["lease_owner"] == "builder-2"


def test_two_threads_claiming_at_once_never_share_a_task(tmp_path):
    path = tmp_path / "t.sqlite"
    first = board.connect(path)
    for i in range(20):
        board.post(first, "planner", "builder", f"job {i}", at=T0)
    got, errors = [], []

    def worker(name):
        c = board.connect(path)
        try:
            while (row := board.claim(c, name, "builder")) is not None:
                got.append(row["id"])
        except Exception as e:       # surfaced below: a lock error would fail the test
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(f"b{i}",)) for i in range(4)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert errors == [] and sorted(got) == sorted(f"b{i}" for i in range(1, 21))


def test_cli_claim_prints_the_brief_and_exits_3_when_nothing_is_ready(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FACTORY_DB", str(tmp_path / "t.sqlite"))
    monkeypatch.setenv("FACTORY_HOME", str(tmp_path))
    assert board.main(["--who", "planner", "post", "--lane", "builder", "--title", "job", "--brief", "do the thing"]) == 0
    assert board.main(["--who", "builder", "claim", "--lane", "builder"]) == 0
    out = capsys.readouterr().out
    assert "leased to builder" in out and "do the thing" in out
    assert board.main(["--who", "builder", "claim", "--lane", "builder"]) == 3


def test_tasks_posted_in_one_second_are_claimed_in_posting_order(con):
    for title in ("first", "second", "third"):
        board.post(con, "planner", "builder", title, task_id={"first": "z", "second": "b10", "third": "a"}[title], at=T0)
    assert [board.claim(con, "builder", "builder", at=T0)["title"] for _ in range(3)] == ["first", "second", "third"]


def test_a_release_from_a_lapsed_holder_cannot_undo_a_takeover(con, monkeypatch):
    t = board.post(con, "planner", "builder", "job", at=T0)
    board.claim(con, "builder", "builder", "30m", at=T0)
    real_get = board._get

    def get_then_taken_over(c, task_id):   # another thread takes the task over between the read and the write
        row = real_get(c, task_id)
        board.claim(c, "builder-2", "builder", "2h", at=T0 + dt.timedelta(minutes=31))
        return row
    monkeypatch.setattr(board, "_get", get_then_taken_over)
    with pytest.raises(board.BoardError):
        board.release(con, "builder", t, "late", at=T0 + dt.timedelta(minutes=31))
    monkeypatch.setattr(board, "_get", real_get)
    assert board._get(con, t)["lease_owner"] == "builder-2"


def test_the_poster_cannot_end_a_task_someone_else_now_holds(con):
    t = board.post(con, "builder", "builder", "self-posted", at=T0)
    board.claim(con, "builder", "builder", "30m", at=T0)
    board.claim(con, "builder-2", "builder", "30m", at=T0 + dt.timedelta(minutes=31))
    with pytest.raises(board.BoardError):
        board.release(con, "builder", t, "back", at=T0 + dt.timedelta(minutes=32))
    with pytest.raises(board.BoardError):
        board.done(con, "builder", t, "done", at=T0 + dt.timedelta(minutes=32))


def test_a_lease_that_ran_out_is_reported_even_when_the_task_ends_before_any_scan(con):
    t = board.post(con, "planner", "builder", "job", at=T0)
    board.claim(con, "builder", "builder", "30m", at=T0)
    board.done(con, "builder", t, "late but done", at=T0 + dt.timedelta(minutes=31))
    assert [r["lease_owner"] for r in board.lapsed(con, at=T0 + dt.timedelta(minutes=32))] == ["builder"]
