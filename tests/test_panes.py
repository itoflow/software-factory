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
])
def test_state(text, want):
    assert panes.state(text) == want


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
