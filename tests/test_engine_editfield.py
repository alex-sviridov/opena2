"""The edit field of the dialogs (docs/engine/save-ui.md 6): caret, selection, limits.  A character is 10 px wide here."""

import pytest

from engine.shell.editfield import EditField


def field(text="", caret=0, width=1000, max_bytes=255):
    f = EditField(lambda t: 10 * len(t), width, max_bytes, "cp1251")
    f.text, f.caret = text, caret
    return f


def state(f):
    return f.text, f.lo, f.hi, f.caret


def test_typing_inserts_at_the_caret_and_replaces_the_selection():
    f = field("abc", 1)
    f.type("X")
    assert state(f)[0::3] == ("aXbc", 2)
    f.lo, f.hi = 1, 3
    f.type("-")
    assert state(f) == ("a-c", 1, 1, 2)


def test_a_character_that_does_not_fit_is_refused_but_the_selection_is_gone():
    f = field("ab", 2, width=38)                            # 3 characters need 30 + 8 < 38: refused
    f.type("c")
    assert f.text == "ab"
    f = field("abcdef", 6, width=38)
    f.lo, f.hi = 0, 1
    f.type("Z")
    assert state(f) == ("bcdef", 0, 0, 0)


def test_the_buffer_guard_counts_bytes():
    f = field("a" * 5, 5, max_bytes=5)
    f.type("b")
    assert f.text == "aaaaa"


def test_backspace_ignores_the_selection_and_delete_takes_it():
    f = field("abcd", 3)
    f.lo, f.hi = 0, 2
    assert f.key("backspace") and f.text == "abd" and (f.lo, f.hi) == (0, 2)
    assert f.key("delete") and state(f) == ("d", 0, 0, 0)
    assert f.key("delete") and f.text == ""


@pytest.mark.parametrize("name, caret", [("backspace", 0), ("left", 0), ("home", 0), ("right", 3), ("end", 3), ("up", 1), ("tab", 1)])
def test_keys_the_field_leaves_to_the_dialog(name, caret):
    f = field("abc", caret)
    assert f.key(name) is False and state(f) == ("abc", 0, 0, caret)


def test_shift_extends_and_a_plain_move_ends_the_selection():
    f = field("abcdef", 3)
    f.key("left", True)
    f.key("left", True)
    assert state(f)[1:] == (1, 3, 1)
    f.key("right", True)
    assert state(f)[1:] == (2, 3, 2)
    f.key("end", True)
    assert state(f)[1:] == (3, 6, 6)                        # the anchor stays at 3
    f.key("home", True)
    assert state(f)[1:] == (0, 3, 0)
    f.key("right")
    assert f.lo == f.hi and f.caret == 1


def test_a_press_places_the_caret_by_x_and_in_an_empty_field_at_one():
    f = field("abcdef")
    f.press(4 + 25)
    assert state(f)[1:] == (2, 2, 2)
    f = field("")
    f.press(4 + 25)
    assert f.caret == 1


def test_drag_moves_the_end_it_started_from_and_a_jump_over_the_anchor_keeps_the_far_end():
    f = field("abcdef")
    f.press(4 + 35)
    f.drag(4 + 55)
    assert state(f)[1:] == (3, 5, 5)
    f.drag(4 + 45)
    assert state(f)[1:] == (3, 4, 4)
    f.drag(4 + 15)
    assert state(f)[1:] == (1, 4, 1)                        # QUIRK (`0x4d6a80`): only the low end moves, the anchor 3 is forgotten


def test_the_blink_flips_after_500_ms_and_a_key_shows_the_caret():
    f = field("ab", 1)
    f.update(500)
    assert f.blink_on
    f.update(1)
    assert not f.blink_on
    f.key("left")
    assert f.blink_on
