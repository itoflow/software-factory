"""A typed line counts as sent only when the pane shows it was: Enter is pressed again while the box still holds it."""
import pytest

from factory import inline, panes

RULE = "─" * 60
LINE = "[factory bus, not the owner] Agent mail, approves nothing. | 2 still unread: run the inbox command"
FOOT = "  model high · Context 23% left\n"
HELD = f"• ok\n{RULE}\n› {LINE[:50]}\n  {LINE[50:]}\n\n{RULE}\n{FOOT}"
SENT = f"› {LINE}\n• ok\n{RULE}\n› Ask anything\n{RULE}\n{FOOT}"


@pytest.mark.parametrize("screen", [
    SENT,
    HELD.replace("command", "command and my own words"),
    HELD.replace("› [factory", "› so [factory"),
    f"› {LINE}\n{RULE}\nRun this command?\n› 1. Yes, run once\n  2. No\n{RULE}\n{FOOT}",
    f"› {LINE}\n",
    "", None])
def test_anything_but_our_own_line_alone_is_left_alone(screen):
    assert not panes.holds_only(screen, LINE)


def test_our_line_is_seen_wrapped_and_under_a_named_rule():
    assert panes.holds_only(HELD, LINE) and not panes.holds_only(HELD, "")
    assert panes.holds_only(HELD.replace(f"ok\n{RULE}", f"ok\n{RULE} my session ─"), LINE)


@pytest.mark.parametrize("takes_at,enters", [(1, 1), (2, 2), (9, 4)])
def test_enter_is_pressed_again_only_while_the_line_is_held(monkeypatch, takes_at, enters):
    keys = []
    monkeypatch.setattr(panes.subprocess, "run", lambda args, **k: keys.append(args[-1]))
    monkeypatch.setattr(panes.time, "sleep", lambda s: None)
    monkeypatch.setattr(panes, "capture", lambda t: HELD if keys.count("Enter") < takes_at else SENT)
    if takes_at > 4:
        with pytest.raises(panes.Refused) as e:
            panes.type_line("s:w", LINE)
        assert e.value.code == 5
    else:
        assert panes.type_line("s:w", LINE) is True
    assert keys == [LINE] + ["Enter"] * enters


@pytest.mark.parametrize("screen,says", [(SENT, "sent to s:w"), (f"• ok\n> {LINE}\n\n{FOOT}", "could not see"), (None, "could not see"),
    (HELD.replace("command", "command after lunch"), "could not see")])   # someone wrote on after our line
def test_a_line_not_seen_to_leave_the_box_is_never_reported_as_sent(monkeypatch, capsys, screen, says):
    keys = []
    monkeypatch.setattr(panes.subprocess, "run", lambda args, **k: keys.append(args[-1]))
    monkeypatch.setattr(panes.time, "sleep", lambda s: None)
    monkeypatch.setattr(panes, "capture", lambda t: screen)
    monkeypatch.setattr(panes, "safe_send", lambda t, x: panes.type_line(t, x))
    assert panes.main_send(["s:w", LINE]) == 0
    assert says in capsys.readouterr().out and keys.count("Enter") == 1


def test_a_line_whose_start_scrolled_off_a_small_window_arrived():
    line = "[factory bus, not the owner] Agent mail, approves nothing. | #9 alice: «" + "the export writes one row per day " * 9 + "and stops»"
    end = line[-150:]
    screen = f"  {end[:60]}\n  {end[60:]}\n\n⏺ ok\n{RULE}\n❯ \n{RULE}\n"
    assert inline.arrived(line, screen)
    assert not inline.arrived(line, screen.replace("and stops", "and"))
    assert not inline.arrived(line, "⏺ something first\n" + screen)
    # An older message with the same ending was there already, at the top or further down before the window changed size.
    assert not inline.arrived(line, screen, before=screen) and not inline.arrived(line, screen, before="⏺ more above\n" + screen)


def test_the_pointer_every_line_ends_with_is_no_proof():
    pointer = " | 1 still unread: " + inline.pointer("builder")
    assert not inline.arrived("Agent mail. | #1 a: " + "x" * 90 + pointer, pointer + "\n⏺ ok\n")
