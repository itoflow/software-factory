"""A pane blocked on a dialog: its kind, no request text anywhere, one fingerprint per dialog, one alert per episode."""
import re
import sys

import pytest

from factory import bus, panes, tracker
from factory.watch import Watcher
from tests import test_panes
from tests.conftest import IDLE_CLAUDE, LIMIT, MENU, write_threads
from tests.test_panes import CODEX_NO_ROW, GEMINI_TRUST, NARROW_MENU, PICKER

# Captures in the shapes the agent interfaces draw. Paths are neutral; each request holds a canary word.
WRAPPED_SQL = "\n".join(f"  canary_orders_{i} JOIN canary_ledger_{i} ON a.id = b.id AND" for i in range(9)) + (
    "\n\nDo you want to proceed?\n❯ 1. Yes\n  2. No, and tell Claude what to do differently (esc)\n")
COMMAND = """ Bash command

   API_TOKEN=supersecret123 curl https://example.com/status
   Check the status page

 Do you want to proceed?
 ❯ 1. Yes
   2. Yes, and don't ask again for curl commands in /tmp/project
   3. No

 Esc to cancel · Tab to amend
"""
MCP_TOOL = """ Tool use

   analytics - query(sql: "SELECT canary_mcp FROM canary_table") (MCP)

 Do you want to proceed?
 ❯ 1. Yes
   2. Yes, and don't ask again for analytics - query commands in /tmp/project
   3. No

 Esc to cancel · Tab to amend
"""
FILE_ACCESS = """ Create file
   /tmp/project/canary_file.py
 ╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌
   1 print("canary body")
 ╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌

 Do you want to create canary_file.py?
 ❯ 1. Yes
   2. Yes, allow all edits during this session (shift+tab)
   3. No, and tell Claude what to do differently (esc)
"""
FOLDER_TRUST = """ Accessing workspace:

 /tmp/project

 Is this a project you created or one you trust?

 ❯ 1. Yes, I trust this folder
   2. No, exit

 Enter to confirm · Esc to cancel
"""
SURVEY = " How's the CLI experience so far? Help us improve:\n [1] Good  [2] Fine  [3] Bad  [0] Skip\n\n? for shortcuts\n"
SURVEY_NARROW = " How's the CLI experience so far?\n Help us improve:\n [1] Good  [2] Fine\n [3] Bad  [0] Skip\n"
GEMINI_PICKER = " Select theme\n  ● Dark\n    Light\n\n  ↑/↓ Navigate · enter Confirm\n"
ASSISTANT = "• Checking the failing tests first, then I'll run the suite again.\n  The probe file will be created in the next step.\n\n"
CODEX_OLDER = CODEX_NO_ROW.replace("/tmp/probe", "/tmp/older")
# A footer-less menu whose last option wraps in a narrow pane, and a status bar under the menu.
BARE = " Do you want to proceed?\n ❯ 1. Yes\n   2. No, and tell Claude what to do differently (esc)\n"
BARE_NARROW = " Do you want to proceed?\n ❯ 1. Yes\n   2. No, and tell Claude what to\n      do differently (esc)\n"


@pytest.mark.parametrize("text,kind", [
    (FOLDER_TRUST, "folder trust"), (GEMINI_TRUST, "folder trust"), (FILE_ACCESS, "file access"),
    (COMMAND, "tool permission"), (MCP_TOOL, "tool permission"), (WRAPPED_SQL, "tool permission"), (MENU, "tool permission"),
    (NARROW_MENU, "tool permission"), (CODEX_NO_ROW, "tool permission"), (PICKER, "picker"),
    ("Continue? [y/N]\n", "confirmation"), (GEMINI_PICKER, "other"),
    (" Allow execution of: 'ls'?\n ● 1. Yes, allow once\n   2. No (esc)\n", "tool permission"),
    (SURVEY, "rating survey"), (SURVEY_NARROW, "rating survey"),
    (SURVEY.replace("? for shortcuts", "esc to cancel"), "rating survey"), (SURVEY + COMMAND, "tool permission"),
])
def test_dialog_shapes_are_blocked_and_named_by_kind(text, kind):
    assert panes.state(text) == "dialog"
    assert panes.dialog(text)[0] == kind


def test_nothing_is_typed_at_a_rating_question():
    with pytest.raises(panes.Refused):
        test_panes._send(SURVEY)


@pytest.mark.parametrize("part", [SURVEY, SURVEY_NARROW, SURVEY.splitlines()[0], SURVEY.splitlines()[1]])
def test_a_rating_question_above_an_input_box_or_a_menu_is_old_text(part):
    assert panes.state(part + "\n" + IDLE_CLAUDE) == "idle"
    assert panes.dialog(part + "\n Approve this edit\n Enter to confirm · Esc to cancel\n")[0] == "other"


def test_a_rating_question_is_one_dialog_at_any_width():
    assert panes.dialog(SURVEY)[2] == panes.dialog(SURVEY_NARROW)[2]


@pytest.mark.parametrize("text", [
    IDLE_CLAUDE, LIMIT, test_panes.PROSE,
    # New dialog words quoted mid-sentence, or as a plain question in prose, stay printed output.
    "Do you want to create tests for it?\n❯ \n",       # a plain question: no file name, no menu
    "Apply this change to the other file too.\nAllow execution of tests to continue.\n❯ \n",
    '⏺ The dialogs read "Allow execution of", "Apply this change?" and "Is this a project you created or one you trust?".\n❯ \n',
    "⏺ Yes, I trust this folder is the menu option here, and enter Confirm is its footer.\n❯ \n",
])
def test_screens_that_were_not_a_dialog_still_are_not(text):
    assert panes.state(text) == ("limit" if text == LIMIT else "idle")


@pytest.mark.parametrize("line", [
    "Is this a project you created or one you trust?", "Allow execution of: 'ls'?", "Apply this change?",
    "Do you want to create a.py?", "> Yes, I trust this folder", "↑/↓ Navigate · enter Confirm",
])
def test_each_added_phrase_alone_is_a_dialog(line):
    assert panes.state("some output\n" + line + "\n") == "dialog"


def test_the_picker_is_named_by_its_title_never_by_the_cursor_line():
    kind, title, _ = panes.dialog(PICKER)
    assert (kind, title) == ("picker", "Select model")
    assert "❯" not in title and "Small" not in title
    assert panes.dialog("  Select model (Esc to cancel)\n  1. Default\n")[:2] == ("picker", "Select model")


STABLE = [
    ("a redraw with the cursor moved", MENU, MENU.replace("❯ 1.", "  1.").replace("  2. No", "❯ 2. No")),
    ("blank lines and output above", MENU, "earlier output\nmore\n\n" + MENU),
    ("a question wrapped at another width", CODEX_NO_ROW, CODEX_NO_ROW.replace("Would you like to run the following", "Would you like to run the\n  following")),
    ("a long option wrapped in a narrow pane", BARE, BARE_NARROW),
    ("a status bar under the menu", BARE, BARE + "\n ~/project  gpt  97% context left\n"),
    ("a changing status bar under the menu", BARE + "\n  12:01  97% left\n", BARE + "\n  12:05  96% left\n"),
    ("assistant text above a Codex approval", CODEX_NO_ROW, ASSISTANT + CODEX_NO_ROW),
    ("an older Codex approval scrolling away above", CODEX_OLDER + "\n" + ASSISTANT + CODEX_NO_ROW, CODEX_NO_ROW),
    ("an older approval partly scrolled off", COMMAND, "   3. No\n\n Esc to cancel · Tab to amend\n" + COMMAND),
    ("an older approval above a request", FOLDER_TRUST + "\n" + COMMAND, COMMAND),
]


@pytest.mark.parametrize("name,a,b", STABLE, ids=[s[0] for s in STABLE])
def test_one_dialog_keeps_one_fingerprint(name, a, b):
    assert panes.dialog(a) == panes.dialog(b)
    assert panes.state(a) == panes.state(b) == "dialog"


def test_another_question_or_request_or_kind_is_another_fingerprint():
    fp = panes.dialog(COMMAND)
    assert panes.dialog(COMMAND.replace("curl commands", "rm commands")) != fp
    assert panes.dialog(MCP_TOOL) != fp
    assert panes.dialog(FILE_ACCESS) != fp and panes.dialog(FOLDER_TRUST) != fp
    assert panes.dialog(CODEX_NO_ROW.replace("Would you like to run", "Would you like to make"))[2] != panes.dialog(CODEX_NO_ROW)[2]
    assert panes.dialog(PICKER.replace("Select model", "Select reasoning effort"))[2] != panes.dialog(PICKER)[2]


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def setup(cfg):
    write_threads(cfg, [["router", "router"], ["builder", "builder"]])
    return cfg


NOTIFIED: list = []     # every desktop notification the watcher raised


@pytest.fixture(autouse=True)
def _no_notifications_left_over():
    NOTIFIED.clear()


def run(cfg, builder, clock):
    panes_by_window = {"router": IDLE_CLAUDE, "builder": builder}
    return " ".join(Watcher(cfg, capture_fn=lambda target: panes_by_window.get(target.split(":", 1)[1]),
                            windows_fn=lambda: list(panes_by_window), send_fn=lambda t, x: None,
                            notify_fn=lambda *a: NOTIFIED.append(a), clock=clock, mode_fn=lambda target: False).run())


def alerts(cfg):
    return [m["text"] for m in bus.inbox(cfg.db, "router", peek=True)]


def row_state(cfg):
    row = tracker.find(tracker.connect(cfg.db), "dialog-builder")
    return row and tracker.get(tracker.connect(cfg.db), "dialog-builder")["state"]


def everything_written(cfg):
    """Every row of every table (items, events, bus messages), the watcher's state file and the notifications."""
    con = tracker.connect(cfg.db)
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    assert {"items", "messages"} <= set(tables)
    rows = " ".join(str(tuple(r)) for name in tables for r in con.execute(f"SELECT * FROM {name}"))
    return rows + " " + cfg.path("watch_state.json").read_text() + " " + str(NOTIFIED)


def blocked_since(cfg, clock, pane):
    """Watch a blocked pane past the alert threshold; return the watcher's output."""
    out = run(cfg, pane, clock)
    clock.t += cfg["watch"]["dialog_after_s"] + 20
    return out + run(cfg, pane, clock)


@pytest.mark.parametrize("pane,canaries", [
    (WRAPPED_SQL, ["canary", "orders", "ledger"]),
    (COMMAND, ["supersecret123", "curl", "example.com", "API_TOKEN", "status page"]),
    (MCP_TOOL, ["analytics", "SELECT", "canary_mcp", "canary_table"]),
    (FILE_ACCESS, ["canary_file", "canary body", "/tmp/project", "print"]),
], ids=["wrapped-sql", "secret-command", "mcp-tool", "file-access"])
def test_no_word_of_a_request_reaches_an_alert_row_message_state_or_notification(setup, pane, canaries):
    cfg = setup
    out = blocked_since(cfg, Clock(1_000_000), pane)
    got = alerts(cfg)
    assert len(got) == 1 and "builder" in got[0] and NOTIFIED and "RAISE dialog-builder" in out
    seen = (got[0] + " " + everything_written(cfg) + " " + out).lower()
    assert [c for c in canaries if c.lower() in seen] == []


def test_the_model_picker_alert_names_select_model_and_not_the_cursor_line(setup):
    cfg = setup
    blocked_since(cfg, Clock(1_000_000), PICKER)
    seen = alerts(cfg)[0] + " " + everything_written(cfg)
    assert "Select model" in alerts(cfg)[0] and "picker dialog" in alerts(cfg)[0]
    assert "❯" not in seen and "Small and fast" not in seen and "2." not in alerts(cfg)[0]


def test_a_rating_question_raises_one_alert_that_names_it_and_a_resize_adds_none(setup):
    cfg, clock = setup, Clock(1_000_000)
    blocked_since(cfg, clock, SURVEY)
    clock.t += 130
    out = run(cfg, SURVEY_NARROW, clock)
    assert "RAISE" not in out and "CLEAR" not in out
    assert len(alerts(cfg)) == 1 and "rating survey dialog" in alerts(cfg)[0]


def test_a_redrawn_dialog_is_one_episode_and_realerts_at_the_interval(setup):
    cfg, clock = setup, Clock(1_000_000)
    again = cfg["watch"]["dialog_realert_s"] = 900   # one number: the same gap each time
    blocked_since(cfg, clock, MENU)
    raised = clock.t
    assert len(alerts(cfg)) == 1 and "STILL" not in alerts(cfg)[0]
    for shown in (MENU.replace("❯ 1.", "  1.").replace("  2. No", "❯ 2. No"), "\n\n\n" + MENU):   # redrawn, cursor moved
        clock.t += 130
        assert "RAISE" not in run(cfg, shown, clock)
    assert len(alerts(cfg)) == 1 and row_state(cfg) == "open"
    clock.t = raised + again - 1
    assert "REALERT" not in run(cfg, MENU, clock) and len(alerts(cfg)) == 1
    clock.t = raised + again
    assert "REALERT dialog-builder" in run(cfg, MENU, clock)
    got = alerts(cfg)
    assert len(got) == 2 and got[-1].startswith("STILL BLOCKED: builder") and "tool permission" in got[-1]
    clock.t += again - 1                       # the interval runs from the last alert
    assert "REALERT" not in run(cfg, MENU, clock)
    clock.t += 1
    assert "REALERT" in run(cfg, MENU, clock) and len(alerts(cfg)) == 3


def test_a_dialog_left_waiting_is_repeated_ever_less_often(setup):
    cfg, clock = setup, Clock(1_000_000)
    blocked_since(cfg, clock, MENU)
    for n, gap in enumerate([900, 3600, 4 * 3600, 12 * 3600, 12 * 3600], start=2):   # the last gap repeats
        clock.t += gap - 1
        run(cfg, MENU, clock)
        assert len(alerts(cfg)) == n - 1
        clock.t += 1
        run(cfg, MENU, clock)
        assert len(alerts(cfg)) == n
    run(cfg, IDLE_CLAUDE, clock)          # answered
    blocked_since(cfg, clock, MENU)       # the next dialog starts again at the first gap
    before = len(alerts(cfg))
    clock.t += 900
    run(cfg, MENU, clock)
    assert len(alerts(cfg)) == before + 1


def test_realert_zero_turns_the_repeat_off(setup):
    cfg, clock = setup, Clock(1_000_000)
    cfg["watch"]["dialog_realert_s"] = 0
    blocked_since(cfg, clock, MENU)
    clock.t += 10 * 3600
    run(cfg, MENU, clock)
    assert len(alerts(cfg)) == 1


def test_an_old_state_file_that_stored_a_flag_does_not_repeat_at_once(setup):
    cfg, clock = setup, Clock(1_000_000)
    blocked_since(cfg, clock, MENU)
    state = cfg.path("watch_state.json")
    state.write_text(state.read_text().replace(f"{clock.t}", "true"))
    assert "true" in state.read_text()
    clock.t += 130
    assert "REALERT" not in run(cfg, MENU, clock) and len(alerts(cfg)) == 1


def test_a_scrolled_off_older_dialog_neither_closes_the_row_nor_alerts_again(setup):
    cfg, clock = setup, Clock(1_000_000)
    stacked = CODEX_OLDER + "\n" + ASSISTANT + CODEX_NO_ROW
    blocked_since(cfg, clock, stacked)
    assert len(alerts(cfg)) == 1
    for shown in (ASSISTANT + CODEX_NO_ROW, CODEX_NO_ROW.replace("Would you like to run the following", "Would you like to run the\n  following")):
        clock.t += 130
        out = run(cfg, shown, clock)             # the old one scrolled away; the question wrapped
        assert "CLEAR" not in out and "RAISE" not in out
    assert len(alerts(cfg)) == 1 and row_state(cfg) == "open"


def test_a_different_dialog_in_the_same_pane_is_a_new_episode(setup):
    cfg, clock = setup, Clock(1_000_000)
    after = cfg["watch"]["dialog_after_s"]
    blocked_since(cfg, clock, COMMAND)
    assert len(alerts(cfg)) == 1
    clock.t += 30
    out = run(cfg, FILE_ACCESS, clock)
    assert "CLEAR dialog-builder" in out and "RAISE" not in out and row_state(cfg) == "done"   # it waits dialog_after_s again
    clock.t += after + 20
    assert "RAISE dialog-builder" in run(cfg, FILE_ACCESS, clock)
    assert len(alerts(cfg)) == 2 and "file access dialog" in alerts(cfg)[-1] and row_state(cfg) == "open"
    clock.t += 30
    assert "CLEAR dialog-builder" in run(cfg, COMMAND.replace("curl commands", "rm commands"), clock)   # same kind, other options


def test_the_same_kind_with_other_options_is_a_new_episode(setup):
    cfg, clock = setup, Clock(1_000_000)
    blocked_since(cfg, clock, COMMAND)
    assert len(alerts(cfg)) == 1
    clock.t += 30
    out = run(cfg, COMMAND.replace("curl commands", "rm commands"), clock)
    assert "CLEAR dialog-builder" in out and "RAISE" not in out and row_state(cfg) == "done"
    clock.t += cfg["watch"]["dialog_after_s"] + 20
    assert "RAISE dialog-builder" in run(cfg, COMMAND.replace("curl commands", "rm commands"), clock)
    assert len(alerts(cfg)) == 2 and "tool permission dialog" in alerts(cfg)[-1]


def test_a_usage_limit_keeps_its_own_alert_and_beats_a_dialog_row(setup):
    cfg, clock = setup, Clock(1_000_000)
    blocked_since(cfg, clock, LIMIT)
    got = alerts(cfg)
    assert len(got) == 1 and got[0].startswith("USAGE LIMIT: builder")
    assert tracker.find(tracker.connect(cfg.db), "dialog-builder") is None


def test_printed_dialog_words_above_an_empty_prompt_raise_nothing(setup):
    cfg = setup
    blocked_since(cfg, Clock(1_000_000), test_panes.PROSE)
    assert alerts(cfg) == [] and tracker.find(tracker.connect(cfg.db), "dialog-builder") is None and not NOTIFIED


HOME_PATH = re.compile(r"(?<![\w.])/(?:Users|home)/")


def test_fixtures_hold_no_home_directory_paths():
    named = {f"{m.__name__}.{k}": v for m in (test_panes, sys.modules[__name__]) for k, v in vars(m).items()
             if isinstance(v, str) and not k.startswith("_")}
    assert len(named) > 15 and [k for k, v in named.items() if HOME_PATH.search(v)] == []
