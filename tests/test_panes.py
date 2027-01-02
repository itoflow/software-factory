import pytest

from factory import panes
from tests.conftest import BUSY, DRAFT, IDLE_CLAUDE, LIMIT, MENU


@pytest.mark.parametrize("text,want", [
    (IDLE_CLAUDE, "idle"), (BUSY, "busy"), (MENU, "dialog"), (DRAFT, "unknown"), (LIMIT, "limit"),
    ("", "unknown"), (None, "unknown"),
    ("output\n> \n  esc to cancel · shift+tab to cycle\n", "idle"),
    ("Edit file?\n Enter to confirm · Esc to cancel\n", "dialog"),
    ("$ echo 'unclosed\n> \n", "unknown"),
    ("result\n› \n", "idle"),
    # A reply that quotes the limit wording mid-sentence is not a limit dialog.
    ("● The supervisor matched \"You've hit your weekly limit\" in my reply.\n❯ \n", "idle"),
    ("  ⎿  Session limit reached ∙ resets 3pm\n❯ \n", "limit"),
])
def test_state(text, want):
    assert panes.state(text) == want


# A permission menu in a 40-column pane: the command wraps, the footer still starts its line.
NARROW_MENU = """ Bash command
   mkdir -p /tmp/probe/a and rmdir
   /tmp/probe/a
 Do you want to proceed?
 ❯ 1. Yes
   2. Yes, and don't ask again for
      mkdir -p commands in
      /tmp/project
   3. No
 Esc to cancel · Tab to amend
"""
# Codex approval overlay with the cursor moved to the last row.
CODEX_NO_ROW = """• I'll create the probe file.
  Would you like to run the following command?
  $ touch /tmp/probe
  1. Yes, proceed (y)
  2. Yes, and don't ask again for this command in this session (p)
› 3. No, and tell Codex what to do differently (esc)
  Press enter to confirm or esc to cancel
"""
# A picker whose key words sit behind three other footer hints.
PICKER = """  Select model
    1.  Default (recommended)
  ❯ 2.  Small and fast
  ↑/↓ to navigate · s to use this session only · Enter to save · Esc to cancel
"""
# A tool server's question form (Claude Code). It draws no numbered option and no "Esc to cancel".
FORM = """  MCP server “staging-tools” requests your input
  The research run needs additional input.

  ❯ Chart type*:             ▸ not set
                             Should the chart be a line chart or a bar chart?
    Chart type — other answer: not set

    Accept    Decline

  ↑/↓ to navigate · backspace to unset · → to expand · esc to answer later
"""
# An agent's own reply that quotes menu words mid-sentence: not a menu.
PROSE = """⏺ Trust-menu gap: the send script would type into the trust menu. My pick is to refuse on "Enter to confirm" and "Esc to cancel".
  Asked whether to proceed, the run said Do you want to proceed? was never shown.
  The overlay title ends in (Esc to cancel) on that screen, which is fine.
  The box said MCP server “staging-tools” requests your input, with "esc to answer later" under it.
❯ 
"""


# Gemini CLI's folder-trust dialog draws its cursor as a filled circle.
GEMINI_TRUST = """ Do you trust the files in this folder?
 ● 1. Trust folder
   2. Trust parent folder
   3. Don't trust
"""


@pytest.mark.parametrize("text", [NARROW_MENU, CODEX_NO_ROW, PICKER, GEMINI_TRUST, FORM, "  Select model (Esc to cancel)\n"])
def test_real_menus_are_dialogs_at_any_width(text):
    assert panes.state(text) == "dialog"
    with pytest.raises(panes.Refused):
        _send(text)


def test_a_question_form_is_named_and_a_new_question_is_a_new_dialog():
    kind, title, fingerprint = panes.dialog(FORM)
    assert (kind, title) == ("question form", "")
    assert panes.dialog(FORM.replace("Chart type", "Date range"))[2] != fingerprint


def test_prose_quoting_menu_words_is_not_a_menu():
    assert panes.state(PROSE) == "idle"
    assert _send(PROSE) == [("s:w", "hello")]


def test_dim_ghost_text_counts_as_empty():
    ghost = "out\n\x1b[0m❯ \x1b[2mTry \"fix the tests\"\x1b[0m\n"
    assert panes.state(ghost) == "idle"


def _send(pane, mode=False):
    typed = []
    panes.safe_send("s:w", "hello", capture_fn=lambda t: pane, mode_fn=lambda t: mode,
                    type_fn=lambda t, x: typed.append((t, x)))
    return typed


def test_safe_send_types_into_a_quiet_pane():
    assert _send(IDLE_CLAUDE) == [("s:w", "hello")]


def test_safe_send_refuses_a_permission_menu():
    with pytest.raises(panes.Refused) as e:
        _send(MENU)
    assert e.value.code == 2


def test_safe_send_refuses_a_scrolled_pane():
    with pytest.raises(panes.Refused) as e:
        _send(IDLE_CLAUDE, mode=True)
    assert e.value.code == 3


@pytest.mark.parametrize("mode,clients,left", [
    ("1 copy-mode", "@1 1000\n@2 9990\n", True),    # the terminal on this window was last touched long ago
    ("1 copy-mode", "@1 1000\n@1 9990\n", False),   # somebody is reading it in a second terminal
    ("1 copy-mode", "", True),                       # nobody is attached
    ("1 tree-mode", "", False),                      # a tmux picker, not a scroll
    ("2 copy-mode", "", False),                      # a scroll on top of a picker
    ("0 ", "", False),
])
def test_only_a_plain_scroll_nobody_is_reading_is_left(monkeypatch, mode, clients, left):
    calls = []

    def fake_run(cmd, **_):
        calls.append(cmd[1])
        shown = ("0\n" if "if-shell" in calls else "1\n") if cmd[-1] == "#{pane_in_mode}" else f"@1 {mode}\n"
        return panes.subprocess.CompletedProcess(cmd, 0, {"display-message": shown, "list-clients": clients}.get(cmd[1], ""), "")

    monkeypatch.setattr(panes.subprocess, "run", fake_run)
    assert panes.leave_stale_scroll("s:w", 1800, now=10_000) is left
    assert ("if-shell" in calls) is left and "send-keys" not in calls


@pytest.mark.parametrize("count,held", [("0", False), ("1", True), ("2", True)])
def test_stacked_tmux_modes_still_hold_the_pane(monkeypatch, count, held):
    monkeypatch.setattr(panes.subprocess, "run", lambda cmd, **_: panes.subprocess.CompletedProcess(cmd, 0, count + "\n", ""))
    assert panes.in_copy_mode("s:w") is held


def test_safe_send_refuses_a_missing_pane():
    with pytest.raises(panes.Refused) as e:
        _send(None)
    assert e.value.code == 1


@pytest.mark.parametrize("line,want", [
    ("\x1b[2mhint\x1b[0m", ""),
    ("❯ \x1b[2mTry a prompt\x1b[22m", "❯ "),
    ("\x1b[38;2;200;200;200m❯ \x1b[0m", "❯ "),
    ("\x1b[48;2;1;2;3mX\x1b[0m", "X"),
    ("\x1b[38;5;2mX\x1b[0m", "X"),
])
def test_strip_dim_reads_color_codes_right(line, want):
    assert panes.ANSI_RE.sub("", panes.strip_dim(line)) == want


# An agent with its list of conversations open beside the chat: the input box is empty, but letters are now commands.
LIST_OPEN = """ Conversations          │ All tests pass.
 ● Fix the export       │
   Release notes        │ >
   Old spike            │
  ? all keys · n new    │ esc to cancel
"""


def test_an_open_conversation_list_holds_the_pane_like_a_dialog():
    assert panes.state(LIST_OPEN) == "dialog" and panes.dialog(LIST_OPEN)[0] == "conversation list"
    sent = []
    with pytest.raises(panes.Refused):
        panes.safe_send("s:w", "new task", capture_fn=lambda t: LIST_OPEN, mode_fn=lambda t: False, type_fn=lambda t, x: sent.append(x))
    assert not sent
    assert panes.state("● The footer says ? all keys while the list is open.\n❯ \n") == "idle"
    assert panes.state("● it says\n  ? all keys opens the help.\n❯ \n") == "idle"


@pytest.mark.parametrize("footer", ["│ ? all keys · n new     │", "  ↑/↓ move · ? all keys  │ esc to cancel", "  ? all keys"])
def test_the_list_is_seen_behind_a_border_or_another_hint(footer):
    screen = footer + "\n❯ \n"
    assert panes.state(screen) == "dialog" and panes.dialog(screen)[0] == "conversation list"


@pytest.mark.parametrize("busy_line", [
    "⣾ Thinking about the patch",
    "⣽ Running check",
    "● Running (pytest -q)",
    "│ ● Running (read_file)",
    "  press ↑ to edit queued messages",
    "  press ↑ to edit queued messages      auto · model · high",
    "  Queued message (alt+m to send immediately)",
    "▸ [factory bus, not the owner] Agent mail with a longer queued summary line (alt+m to send immediately)",
])
def test_eight_dot_spinner_running_tool_and_queued_footer_are_busy_even_over_empty_prompt(busy_line):
    screen = f"{busy_line}\n╭──────────────╮\n│ >            │\n╰──────────────╯\n  esc to cancel · shift+tab\n"
    assert panes.state(screen) == "busy"


@pytest.mark.parametrize("prose", [
    '● Explaining the footer "press ↑ to edit queued messages" in prose.',
    '● Mentioning "(alt+m to send immediately)" inside a sentence.',
    '▸ Use the "urgent" shortcut (alt+m to send immediately)',
    '● The spinner uses Braille glyph ⣾ when busy.',
    '● The note says ● Running (check) mid-sentence.',
])
def test_prose_quoting_busy_phrases_or_eight_dot_glyph_stays_idle(prose):
    screen = f"{prose}\n❯ \n"
    assert panes.state(screen) == "idle"
