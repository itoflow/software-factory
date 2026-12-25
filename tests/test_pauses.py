import datetime as dt
import io
import re
import sqlite3
import threading

import pytest
from conftest import write_threads

from factory import bus, pauses, sweep, tracker
from factory.timeutil import fmt, now, parse_when


@pytest.fixture
def on(cfg):
    cfg["pauses"]["enforce"] = True
    write_threads(cfg, [[n, n, "shell", "", "", "/tmp", "", ""] for n in ("router", "builder", "reviewer")])
    return cfg


def days(n):
    return fmt(now() + dt.timedelta(days=n))


def row(cfg, rid, owner="builder", **fields):
    """A row written straight to the database, so a test can give it any past date."""
    con = tracker.connect(cfg.db)
    with con:
        tracker.add(con, rid, "t", rid, owner=owner)
        if fields:
            con.execute(f"UPDATE items SET {', '.join(f + '=?' for f in fields)} WHERE id=?", [*fields.values(), rid])
    con.close()


def parked(cfg, rid, date, waits="a merge", **kw):
    row(cfg, rid, state="parked", waits_on=waits, next_check_utc=date, **kw)


def get(cfg, rid):
    return tracker.get(tracker.connect(cfg.db), rid)


def mail(cfg, who):
    return [m["text"] for m in bus.inbox(cfg.db, who)]


def cli(cfg, *argv):
    return tracker.main(["--who", "t", *argv], cfg=cfg)


def test_the_gate_is_off_by_default(cfg):
    assert cli(cfg, "add", "a", "--title", "A", "--state", "parked") == 0
    assert cli(cfg, "heard", "a", "later", "--next", "+90d") == 0


@pytest.mark.parametrize("given", [
    [],                                          # neither
    ["waits_on=a merge", "next=+32d"],           # too far ahead
    ["waits_on=a merge", "next=now"],            # not ahead
    ["waits_on= ", "next=+2d"],                  # no reason
])
def test_parking_without_a_reason_and_a_near_date_is_refused(on, given, capsys):
    assert cli(on, "add", "a", "--title", "A") == 0
    assert cli(on, "set", "a", "state=parked", *given) == 2
    assert "a parked row says what ends the pause" in capsys.readouterr().err
    assert get(on, "a")["state"] == "open"
    assert cli(on, "set", "a", "state=parked", "waits_on=a merge", "next=+30d") == 0


def test_a_new_parked_row_needs_a_date_of_its_own(on):
    add = ["add", "a", "--title", "A", "--state", "parked", "--waits-on", "a merge"]
    assert cli(on, *add) == 2
    assert tracker.find(tracker.connect(on.db), "a") is None
    assert cli(on, *add, "--next", "+2d") == 0


def test_a_parked_row_cannot_lose_its_reason_or_move_too_far(on):
    cli(on, "add", "a", "--title", "A", "--state", "parked", "--waits-on", "a merge", "--next", "+2d")
    assert cli(on, "set", "a", "waits_on=") == 2
    assert cli(on, "set", "a", "next=+90d") == 2
    assert cli(on, "heard", "a", "still waiting", "--next", "+90d") == 2
    assert cli(on, "heard", "a", "still waiting", "--next", "+9d") == 0
    assert cli(on, "set", "a", "state=open") == 0


def test_an_old_parked_row_takes_other_edits(on):
    row(on, "a", state="parked")
    assert cli(on, "set", "a", "owner=reviewer") == 0


def test_batch_refuses_too(on, monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO("add a --title A\nset a state=parked\n"))
    assert cli(on, "batch") == 2
    assert tracker.find(tracker.connect(on.db), "a") is None


def test_ending_a_pause_opens_its_rows_and_tells_each_owner_once(on):
    pauses.start(on, "new-rules", "builds", "the rules are agreed", "+1d")
    parked(on, "study", days(1), "pause:new-rules")
    parked(on, "prompt", days(1), "pause:new-rules; no paid runs")
    row(on, "asked", owner="reviewer", state="waiting", waits_on="pause:new-rules.")
    parked(on, "other", days(1), "pause:new-rules-2")
    assert sorted(pauses.end(on, "new-rules", "t")) == ["asked", "prompt", "study"]
    assert [get(on, i)["state"] for i in ("study", "prompt", "asked", "other")] == ["open", "open", "open", "parked"]
    assert get(on, "study")["waits_on"] is None and get(on, "study")["next_check_utc"] <= parse_when("now")
    theirs = mail(on, "builder")
    assert len(theirs) == 1 and "study" in theirs[0] and "prompt" in theirs[0] and "other" not in theirs[0]
    assert len(mail(on, "reviewer")) == 1
    assert "over when" not in "\n".join(pauses.listing(on))
    with pytest.raises(tracker.TrackerError, match="no pause"):
        pauses.end(on, "new-rules", "t")


@pytest.mark.parametrize("name, by", [("two words", "+1d"), ("a", "+32d"), ("a", "now"), ("a", "soon")])
def test_start_needs_a_plain_name_and_a_near_date(cfg, name, by):
    with pytest.raises(tracker.TrackerError):
        pauses.start(cfg, name, "builds", "a ruling", by)


def test_a_name_is_on_once_and_free_again_after_its_end(cfg):
    pauses.start(cfg, "a", "builds", "a ruling", "+1d")
    with pytest.raises(tracker.TrackerError, match="already on"):
        pauses.start(cfg, "a", "builds", "a ruling", "+1d")
    pauses.end(cfg, "a", "t")
    pauses.start(cfg, "a", "runs", "a fix", "+1d")


def test_an_owner_hears_once_for_each_date_that_passes(on):
    parked(on, "due", days(-0.5))
    parked(on, "ahead", days(2))
    pauses.check(on, dry=True)
    assert mail(on, "builder") == []
    pauses.check(on)
    pauses.check(on)
    theirs = mail(on, "builder")
    assert len(theirs) == 1 and "due" in theirs[0] and "ahead" not in theirs[0]
    assert mail(on, "router") == []
    con = tracker.connect(on.db)
    with con:
        con.execute("UPDATE items SET next_check_utc=? WHERE id='due'", (days(-0.1),))
    con.close()
    pauses.check(on)
    assert len(mail(on, "builder")) == 1


def test_the_router_hears_once_a_day_of_late_rows_and_pauses(on):
    pauses.start(on, "new-rules", "builds", "the rules are agreed", "+1d")
    parked(on, "old", days(-4))
    assert not any("new-rules" in x for x in pauses.check(on))
    assert len([t for t in mail(on, "router") if "1 parked row(s) 3 days or more past their date: old (builder)" in t]) == 1
    later = now() + dt.timedelta(days=2)
    out = pauses.check(on, at=later)
    assert any("factory pauses end new-rules" in x for x in out)
    theirs = mail(on, "router")
    assert any(t.startswith("[pauses:pause:new-rules]") and "Over? factory pauses end new-rules" in t for t in theirs)


def test_a_second_pass_the_same_day_sends_the_router_nothing_new(on):
    parked(on, "old", days(-4))
    assert pauses.check(on) and mail(on, "router")
    assert any(x.startswith("!!") for x in pauses.check(on))
    assert mail(on, "router") == []


def test_an_owner_with_no_mailbox_goes_to_the_router(on):
    parked(on, "lost", days(-0.5), owner="ghost")
    pauses.check(on)
    assert mail(on, "router")[0].startswith("(for ghost, who has no mailbox) Parked rows")


def test_the_sweep_runs_it_only_with_the_gate_on(on, capsys):
    parked(on, "due", days(-0.5))
    on["pauses"]["enforce"] = False
    out, _ = sweep.run(on, ships=False, cost=False)
    assert "== pauses:" not in out and mail(on, "builder") == []
    on["pauses"]["enforce"] = True
    out, _ = sweep.run(on, ships=False, cost=False)
    assert "   TOLD builder: due" in out and len(mail(on, "builder")) == 1


def test_end_leaves_a_row_that_is_already_open_alone(on):
    pauses.start(on, "review-hold", "builds", "a ruling", "+1d")
    for rid in ("a", "b"):
        parked(on, rid, days(1), "pause:review-hold")
    row(on, "moved", state="open", waits_on="pause:review-hold", next_check_utc=days(7))
    before = dict(get(on, "moved"))
    assert sorted(pauses.end(on, "review-hold", "t")) == ["a", "b"]
    assert dict(get(on, "moved")) == before
    theirs = mail(on, "builder")
    assert len(theirs) == 1 and "moved" not in theirs[0]


@pytest.mark.parametrize("state", ["parked", "waiting"])
def test_a_row_cannot_wait_on_a_pause_that_is_not_on(on, state, capsys):
    put = [f"state={state}", "waits_on=pause:review-hold", "next=+1d"]
    assert cli(on, "add", "a", "--title", "A") == 0
    assert cli(on, "set", "a", *put) == 2
    assert "no pause 'review-hold' is on" in capsys.readouterr().err
    pauses.start(on, "review-hold", "builds", "a ruling", "+1d")
    assert cli(on, "set", "a", *put) == 0
    pauses.end(on, "review-hold", "t")
    assert cli(on, "set", "a", *put) == 2
    assert cli(on, "add", "b", "--title", "B", "--state", state, "--waits-on", "pause:review-hold", "--next", "+1d") == 2
    assert get(on, "a")["state"] == "open"


def whole_ids(texts, ids):
    """Each id arrives whole, exactly once, over however many messages."""
    got = [i for text in texts for i in re.findall(r"row-\d\d-x+", text)]
    assert sorted(got) == sorted(ids) and len(texts) > 1 and all(len(text) <= 4000 for text in texts)


def test_every_id_arrives_whole_when_they_do_not_fit_one_message(on):
    ids = [f"row-{i:02}-" + "x" * 84 for i in range(50)]
    pauses.start(on, "big", "builds", "a ruling", "+1d")
    for rid in ids:
        parked(on, rid, days(-4), "pause:big")
    pauses.check(on)
    whole_ids(mail(on, "builder"), ids)
    whole_ids(mail(on, "router"), ids)
    pauses.check(on)
    assert mail(on, "builder") == [] and mail(on, "router") == []
    pauses.end(on, "big", "t")
    whole_ids(mail(on, "builder"), ids)


def test_end_that_cannot_write_its_mail_leaves_the_pause_on(on, capsys):
    pauses.start(on, "review-hold", "builds", "a ruling", "+1d")
    parked(on, "a", days(1), "pause:review-hold")
    on["bus"]["max_chars"] = 32
    assert pauses.main(["end", "review-hold"], cfg=on) == 2
    assert "the limit is 32" in capsys.readouterr().err
    assert get(on, "a")["state"] == "parked" and "review-hold: since" in pauses.listing(on)[0]
    on["bus"]["max_chars"] = 4000
    assert pauses.end(on, "review-hold", "t") == ["a"]
    assert len(mail(on, "builder")) == 1


def test_two_passes_at_once_send_one_copy(on, monkeypatch):
    parked(on, "due", days(-0.5))
    look_up, second = bus.check_recipient, []

    def overlap(cfg, to):
        if not second:   # the first pass has read what was told and not yet sent: start a second one here
            second.append(threading.Thread(target=pauses.check, args=(on,)))
            second[0].start()
            second[0].join(timeout=1)
        look_up(cfg, to)

    monkeypatch.setattr(bus, "check_recipient", overlap)
    pauses.check(on)
    second[0].join()
    assert len(mail(on, "builder")) == 1


def test_a_pause_named_late_does_not_hide_behind_the_late_rows(on):
    pauses.start(on, "late", "builds", "a ruling", "+1d")
    parked(on, "old", days(-4))
    pauses.check(on, at=now() + dt.timedelta(days=2))
    theirs = mail(on, "router")
    assert any(x.startswith("[pauses:pause:late] to be looked at by") for x in theirs)
    assert any("3 days or more past their date: old (builder)" in x for x in theirs)


def test_a_pause_with_a_very_long_condition_does_not_stop_the_other_reminders(on):
    name = "a" * 40
    pauses.start(on, name, "builds", "https://example.com/" + "x" * 5000, "+1d")
    pauses.start(on, "short", "runs", "a ruling", "+1d")
    parked(on, "due", days(1))
    later = now() + dt.timedelta(days=2)
    pauses.check(on, at=later)
    assert [x.split("] ")[0] for x in mail(on, "router")] == [f"[pauses:pause:{name}", "[pauses:pause:short"]
    assert "due" in mail(on, "builder")[0]
    pauses.check(on, at=later)
    assert mail(on, "router") == [] and mail(on, "builder") == []


def test_a_batch_still_waiting_for_its_input_does_not_hold_the_lock(cfg, monkeypatch):
    row(cfg, "a")

    def slowly():
        other = sqlite3.connect(cfg.db, timeout=0)
        other.execute("BEGIN IMMEDIATE")   # raises "locked" if the batch already holds it
        other.close()
        yield "set a notes=done\n"

    class Stdin(io.TextIOBase):
        lines = slowly()

        def readline(self, *_):
            return next(self.lines, "")

    monkeypatch.setattr("sys.stdin", Stdin())
    assert cli(cfg, "batch") == 0
    assert get(cfg, "a")["notes"] == "done"


def test_a_pause_cannot_end_between_the_check_and_the_write(on, monkeypatch):
    pauses.start(on, "review-hold", "builds", "a ruling", "+1d")
    row(on, "a")
    checked = tracker.check_parked

    def then_another_writer(*args):
        checked(*args)
        other = sqlite3.connect(on.db, timeout=0)
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            other.execute("BEGIN IMMEDIATE")
        other.close()

    monkeypatch.setattr(tracker, "check_parked", then_another_writer)
    assert cli(on, "set", "a", "state=parked", "waits_on=pause:review-hold", "next=+1d") == 0
    assert cli(on, "add", "b", "--title", "b", "--state", "parked", "--waits-on", "pause:review-hold", "--next", "+1d") == 0


@pytest.mark.parametrize("note", [
    lambda cfg: tracker.main(["--who", "t", "heard", "a", "still waiting"], cfg=cfg),
    lambda cfg: bus.send(cfg.db, "builder", "still waiting", "t", row="a"),
])
def test_a_note_does_not_move_the_date_of_a_parked_row(cfg, note):
    date = days(-1)
    parked(cfg, "a", date)
    note(cfg)
    assert get(cfg, "a")["next_check_utc"] == date
    assert any("past its date: [a]" in x for x in pauses.listing(cfg))
