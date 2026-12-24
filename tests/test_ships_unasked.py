"""'ship unasked' with ships.open_unasked_after_hours set, and 'ship hold'."""
import datetime as dt

import pytest

from factory import bus, ships, tracker

T0 = dt.datetime.now(dt.UTC).replace(microsecond=0)
HOUR = dt.timedelta(hours=1)


class Host:
    def __init__(self, *numbers, passes=True):
        self.heads = {n: "a" * 40 for n in numbers}
        self.passes = passes

    def open_prs(self, author):
        return [{"number": n, "title": f"Fix {n}, after #900", "isDraft": False, "mergeStateStatus": "CLEAN",
                 "autoMergeRequest": None, "headRefOid": head} for n, head in self.heads.items()]

    def in_queue(self, numbers):
        return set()

    def ready(self, n, patches=False, known=None):
        return {"head": "a", "base": "main", "draft": False, "merge": "CLEAN", "open_threads": 0,
                "checks": ["pass" if self.passes else "pending"]}

    def pr(self, n):
        return ("OPEN", None, None)


@pytest.fixture
def on(cfg):
    """The setting is on, and has been run once at T0."""
    cfg["ships"]["open_unasked_after_hours"] = 6
    con = ships.connect(cfg.db)
    ships.unasked(con, Host(), cfg, at=T0)
    return cfg, con


def say(cfg, sender, text, at, to="router"):
    bus.send(cfg.db, to, text, sender, at=at)


def told(cfg):
    return [m["text"] for m in bus.inbox(cfg.db, "router", peek=True) if m["sender"] == "ship-check"]


def test_an_ask_nobody_decided_goes_on_the_list_in_the_askers_words(on):
    cfg, con = on
    bus.send(cfg.db, "builder", "a first message, with the id of pull request 1", "router", at=T0)
    note = bus.send(cfg.db, "builder", "the export is fixed", "router", at=T0)
    say(cfg, "Builder", f"MERGE ASK re #{note}: PR #1, clean. Land it before #3.", T0 + HOUR)
    out = ships.unasked(con, Host(1), cfg, notify=True, at=T0 + 2 * HOUR)
    assert tracker.find(con, "merge-1") is None and out[0].startswith("!! READY, NOT ON THE LIST: #1 ")
    out = ships.unasked(con, Host(1), cfg, notify=True, at=T0 + 8 * HOUR)
    assert out == ["!! OPENED ON THE OWNER'S LIST: #1 (Builder, asked 7 h ago)"]
    row = tracker.get(con, "merge-1")
    assert (row["tier"], row["owner"]) == (2, "builder")
    assert "PR #1, clean. Land it before 3." in row["ask"]
    assert set(ships.merge_prs(row)) == {"1"}   # no other number for the gate to check
    assert "ok   merge-1 #1" in ships.gate(con, Host(1), cfg)
    assert "PUT ON THE OWNER'S LIST" in told(cfg)[-1]
    assert ships.unasked(con, Host(1), cfg, at=T0 + 9 * HOUR)[0].startswith("none:")


@pytest.mark.parametrize("notify, passes, sent, why", [
    (False, True, T0 + HOUR, "asked 8 h ago)"),                                  # a dry run writes nothing
    (True, False, T0 + HOUR, "'ship ready' does not pass: checks still running"),
    (True, True, T0 - HOUR, "asked before this was switched on"),
])
def test_what_is_never_opened(on, notify, passes, sent, why):
    cfg, con = on
    say(cfg, "builder", "READY #1", sent)
    out = ships.unasked(con, Host(1, passes=passes), cfg, notify=notify, at=sent + 8 * HOUR + dt.timedelta(minutes=1))
    assert why in out[0] and tracker.find(con, "merge-1") is None


def test_an_old_ask_sent_again_counts_from_the_new_one(on):
    cfg, con = on
    say(cfg, "builder", "MERGE ASK #1", T0 - HOUR)
    say(cfg, "builder", "MERGE ASK #1 again", T0 + HOUR)
    assert "asked 2 h ago" in ships.unasked(con, Host(1), cfg, notify=True, at=T0 + 3 * HOUR)[0]
    assert "OPENED" in ships.unasked(con, Host(1), cfg, notify=True, at=T0 + 7 * HOUR)[0]


@pytest.mark.parametrize("sender, text, opens", [
    ("router", "#1 is held: run a second review round", False),
    ("router", "Holding #1 until Friday", False),
    ("router", "parking #1", False),
    ("router", "sending back #1", False),
    ("router", "withdrawing #1", False),
    ("Builder", "please treat #1 as parked", False),
    ("router", "sent back: https://example.org/o/r/pull/1", False),
    ("router", "#1 looks good. Much further on in the same long message, we talk about who will hold the release.", True),
    ("someone", "hold #1", True),
])
def test_a_hold_written_beside_the_number_keeps_the_row_shut(on, sender, text, opens):
    cfg, con = on
    say(cfg, "builder", "MERGE ASK #1", T0 + HOUR)
    say(cfg, sender, text, T0 + 2 * HOUR, to="builder")
    out = ships.unasked(con, Host(1), cfg, notify=True, at=T0 + 8 * HOUR)
    assert (tracker.find(con, "merge-1") is not None) is opens
    assert opens or "speaks of a hold" in out[0]


LINK = "https://example.org/o/r/pull/1"


@pytest.mark.parametrize("asked, answer, why", [
    (None, "", "row merge-1-2 exists"),
    ({"ask": "Does #1 keep it?"}, "yes", "the owner answered row q"),
    ({"ask": f"Land {LINK} today?"}, "no", "the owner answered row q"),
    ({"link": LINK}, "no", "the owner answered row q"),
    ({}, "not #1, not this week", "the owner answered row q"),
])
def test_a_row_or_an_answer_about_it_keeps_the_row_shut(on, asked, answer, why):
    cfg, con = on
    if asked is None:
        tracker.add(con, "merge-1-2", "t", "Merge the pair")
    else:
        tracker.add(con, "q", "t", "Keep the old export?", **asked)
        tracker.answer(con, "q", "t", answer)
    con.commit()
    say(cfg, "builder", "MERGE ASK #1", T0 + HOUR)
    assert why in ships.unasked(con, Host(1), cfg, notify=True, at=T0 + 8 * HOUR)[0]


@pytest.mark.parametrize("text, opens", [
    ("MERGE ASK: #1", True),
    ("READY to merge: #1", True),
    ("READY: #1", True),
    ("READY #1", True),
    ("READY for second review round on #1", False),
    ("MERGE ASK for #5, which lands before #1", False),
    ("MERGE ASK re #500: #1", False),   # no such message, so 500 may be a pull request
])
def test_an_ask_is_for_the_first_number_after_the_words(on, text, opens):
    cfg, con = on
    say(cfg, "builder", text, T0 + HOUR)
    ships.unasked(con, Host(1), cfg, notify=True, at=T0 + 8 * HOUR)
    assert (tracker.find(con, "merge-1") is not None) is opens


def test_a_merged_siblings_number_is_no_message_id_without_re(on):
    cfg, con = on
    say(cfg, "builder", "hello", T0)   # message 1 exists, and pull request 1 has merged
    say(cfg, "builder", "MERGE ASK #1. Land it before #3.", T0 + HOUR)
    ships.unasked(con, Host(3), cfg, notify=True, at=T0 + 8 * HOUR)
    assert tracker.find(con, "merge-3") is None


@pytest.mark.parametrize("later, pushed", [(8, True), (75, False)])
def test_an_ask_from_before_a_hold_stays_shut_when_the_hold_ends(on, later, pushed):
    cfg, con = on
    host = Host(1)
    say(cfg, "builder", "MERGE ASK #1", T0 + HOUR)
    ships.hold(con, host, cfg, "1", "waits for the release", at=T0 + 2 * HOUR)
    if pushed:
        host.heads[1] = "b" * 40
    out = ships.unasked(con, host, cfg, notify=True, at=T0 + later * HOUR)
    assert "held before: waits for the release" in out[0] and tracker.find(con, "merge-1") is None
    say(cfg, "builder", "MERGE ASK #1", T0 + later * HOUR)
    assert "OPENED" in ships.unasked(con, host, cfg, notify=True, at=T0 + (later + 7) * HOUR)[0]


def test_the_clock_starts_at_the_first_ask_after_the_newest_hold(on):
    cfg, con = on
    say(cfg, "builder", "MERGE ASK #1", T0 + HOUR)
    say(cfg, "router", "hold #1: wait for staging", T0 + 2 * HOUR, to="builder")
    say(cfg, "builder", "MERGE ASK #1, staging passed", T0 + 7 * HOUR)
    assert "asked 1 h ago" in ships.unasked(con, Host(1), cfg, notify=True, at=T0 + 8 * HOUR)[0]
    say(cfg, "builder", "MERGE ASK #1, ping", T0 + 12 * HOUR)
    assert "OPENED" in ships.unasked(con, Host(1), cfg, notify=True, at=T0 + 13 * HOUR)[0]


@pytest.mark.parametrize("again", ["MERGE ASK #1: hold lifted, staging passed", "MERGE ASK #1: fixed what you sent back"])
def test_an_ask_that_speaks_of_the_ended_hold_is_no_hold(on, again):
    cfg, con = on
    say(cfg, "builder", "MERGE ASK #1", T0 + HOUR)
    say(cfg, "router", "hold #1: wait for staging", T0 + 2 * HOUR, to="builder")
    say(cfg, "builder", again, T0 + 3 * HOUR)
    assert "OPENED" in ships.unasked(con, Host(1), cfg, notify=True, at=T0 + 10 * HOUR)[0]


def test_a_pull_request_new_to_the_undecided_is_told_at_once(on):
    cfg, con = on
    host = Host(1)
    ships.unasked(con, host, cfg, notify=True, at=T0 + HOUR)
    host.heads[2] = "a" * 40
    ships.unasked(con, host, cfg, notify=True, at=T0 + 2 * HOUR)
    assert len(told(cfg)) == 2 and "#1 " in told(cfg)[1] and "#2 " in told(cfg)[1]
    del host.heads[2]
    ships.unasked(con, host, cfg, notify=True, at=T0 + 3 * HOUR)   # one fewer is no news
    assert len(told(cfg)) == 2


def test_a_row_added_while_ready_runs_does_not_stop_the_sweep(on):
    cfg, con = on

    class Racing(Host):
        def ready(self, n, patches=False, known=None):
            other = ships.connect(cfg.db)
            tracker.add(other, f"merge-{n}", "router", f"Merge #{n}")
            other.commit()
            other.close()
            return super().ready(n)

    say(cfg, "builder", "MERGE ASK #1", T0 + HOUR)
    assert "added meanwhile" in ships.unasked(con, Racing(1), cfg, notify=True, at=T0 + 8 * HOUR)[0]


def test_one_message_names_the_undecided_and_comes_again_until_decided(on):
    cfg, con = on
    say(cfg, "builder", "MERGE ASK #2", T0 - HOUR)
    host = Host(1, 2)
    ships.unasked(con, host, cfg, notify=True, at=T0 + HOUR)
    ships.unasked(con, host, cfg, notify=True, at=T0 + 6 * HOUR)
    assert len(told(cfg)) == 1 and "#1 " in told(cfg)[0] and "#2 " in told(cfg)[0]
    assert told(cfg)[0].index("#2 ") < told(cfg)[0].index("#1 ")   # oldest ask first
    say(cfg, "router", "noted, thanks", T0 + 2 * HOUR, to="builder")
    ships.unasked(con, host, cfg, notify=True, at=T0 + 7 * HOUR)
    assert len(told(cfg)) == 2
    say(cfg, "builder", "MERGE ASK #1", T0 + 8 * HOUR)
    say(cfg, "router", "noted #1, thanks", T0 + 9 * HOUR, to="builder")   # a reply decides nothing
    assert "OPENED" in ships.unasked(con, host, cfg, notify=True, at=T0 + 15 * HOUR)[0]


def test_a_long_list_still_fits_one_message(on):
    cfg, con = on
    cfg["bus"]["max_chars"] = 700
    out = ships.unasked(con, Host(*range(1, 40)), cfg, notify=True, at=T0 + HOUR)
    assert len(out) == 39 and len(told(cfg)) == 1
    assert len(told(cfg)[0]) <= 700 and "more (factory ship unasked)" in told(cfg)[0]


def test_a_hold_lasts_for_its_head_and_its_days(on, capsys):
    cfg, con = on
    host = Host(1)
    assert ships.main(["hold", "#1", "waits for the release"], cfg=cfg, git=host) == 0
    assert ships.main(["hold", "5", "not ours"], cfg=cfg, git=host) == 1
    assert ships.main(["hold", "1", "  "], cfg=cfg, git=host) == 2
    assert ships.unasked(con, host, cfg, notify=True, at=T0 + HOUR) == ["held: #1 Fix 1, after #900: waits for the release"]
    assert told(cfg) == []
    assert "NOT ON THE LIST" in ships.unasked(con, host, cfg, at=T0 + 73 * HOUR)[0]
    host.heads[1] = "b" * 40
    assert "NOT ON THE LIST" in ships.unasked(con, host, cfg, at=T0 + HOUR)[0]


def test_a_hold_also_quiets_the_notice_with_the_setting_off(cfg):
    con, host = ships.connect(cfg.db), Host(1)
    assert ships.hold(con, host, cfg, "1", "a teammate is testing it")[0] == 0
    assert ships.unasked(con, host, cfg, notify=True)[0].startswith("held: #1 ")
    assert told(cfg) == []
