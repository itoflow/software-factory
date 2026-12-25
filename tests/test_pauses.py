import datetime as dt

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
    import io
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
    assert any(t.startswith("[pauses:new-rules]") and "the rules are agreed" in t for t in theirs)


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
