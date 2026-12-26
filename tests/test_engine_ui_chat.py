"""The chat input line (ui-layout 11.5): Enter opens it above the open bottom windows, typing echoes, Enter submits, Esc cancels, `#show map` is gated."""

import numpy as np

from engine.ui import GameUi, Layout, MainText
from engine.ui.chat import CHAT_MS, LINE_H, MAX_CHARS
from engine.sim import vision
from test_engine_death import world


def make(size=(800, 600)):
    w = world()
    main = MainText([""] * 0xDD + ["Player", "has decided to become super-lame and cheat!", "Player", "failed", "Player", "has succesfully entered a cheat code!"])
    return GameUi(Layout.for_size(*size), w, 1, main, MainText(), MainText()), w


def type_text(ui, text):
    for ch in text:
        ui.chat_key("", ch, 0)


def test_enter_opens_line_at_bottom_and_blocks_other_keys():
    ui, _ = make()
    assert not ui.chat.open
    assert ui.key("return") and ui.chat.open
    assert ui.chat.rect == (0, 600 - LINE_H, 640, LINE_H)
    assert ui.key("tab") and ui.panel_mode == "picture"          # the key is swallowed while the line is open


def test_line_sits_above_open_bottom_windows():
    ui, _ = make()
    ui.book.open_book()
    ui.open_chat()
    assert ui.chat.y == 600 - (LINE_H + 85)
    ui.chat_key("escape", "", 0)
    ui.pack.open_pack()
    ui.open_chat()
    assert ui.chat.y == 600 - (LINE_H + 85 + 90)       # both bars open: heights add


def test_typing_echo_backspace_and_cursor():
    ui, _ = make()
    ui.key("return")
    type_text(ui, "hi!")
    assert ui.chat.text == "hi!" and ui.chat.shown_text() == "hi!_"
    ui.chat_key("backspace", "", 0)
    assert ui.chat.text == "hi"
    type_text(ui, "x" * 400)
    assert len(ui.chat.text) == MAX_CHARS


def test_escape_cancels_and_sends_nothing():
    ui, _ = make()
    ui.key("return")
    type_text(ui, "hello")
    assert ui.chat_key("escape", "", 5) == ("cancel",)
    assert not ui.chat.open and ui.messages.queue == []
    ui.key("return")
    assert ui.chat.text == ""                                     # cleared at every activation


def test_enter_sends_echo_line_with_sender_colour_and_history():
    ui, w = make()
    p = w.players[1]
    ui.key("return")
    type_text(ui, "hello")
    assert ui.chat_key("return", "", 7) == ("send", "hello")
    assert not ui.chat.open
    (text, ms, col), = ui.messages.queue
    assert text == "%s: hello" % p.name and ms == CHAT_MS == 10000 and col == ("player", p.colour)
    ui.key("return")
    ui.chat_key("up", "", 8)
    assert ui.chat.text == "hello"


def test_empty_enter_closes_without_a_message():
    ui, _ = make()
    ui.key("return")
    ui.chat_key("return", "", 0)
    assert not ui.chat.open and ui.messages.queue == []


def test_cheat_commands_are_gated_by_the_cheat_level():
    ui, w = make()
    w.fog = np.zeros(w.fog.shape if getattr(w, "fog", None) is not None else (4, 4), dtype=w.fog.dtype if getattr(w, "fog", None) is not None else np.uint16)
    before = w.fog.copy()
    ui.key("return")
    type_text(ui, "#show map")
    ui.chat_key("return", "", 0)
    assert (w.fog == before).all() and ui.messages.queue == []   # level 0: refused, and a '#' text is never echoed
    ui.cheat_level = 0x33
    ui.key("return")
    type_text(ui, "#show map")
    ui.chat_key("return", "", 0)
    assert (w.fog & vision.v.IN_SIGHT).all()
    (text, ms, _), = ui.messages.queue                           # the server's reply `0x92` sub 7: a line (5000 ms) and the `message` sound
    assert text == "Player %s has succesfully entered a cheat code!" % w.players[1].name and ms == 5000
    assert ui.take_sounds() == [(15, 0x64)]


def test_chat_line_uses_the_channel_slot_with_alternative_message_colours():
    """`0x41385d`: `MessageColors` on in a mission = the channel table (channel 0 = slot `0x5f17fc` = yellow `0x620e10` after `FUN_004756c3(1)`)."""
    ui, w = make()
    ui.option_key("c", 1)
    ui.key("return")
    type_text(ui, "hi")
    ui.chat_key("return", "", 7)
    assert ui.messages.queue[-1][2] == "yellow"


def send(ui, text):
    del ui.messages.queue[:]
    ui.key("return")
    type_text(ui, text)
    ui.chat_key("return", "", 0)
    return [(m[0], m[2]) for m in ui.messages.queue]


def test_channel_prefix_is_dropped_and_picks_the_colour():
    """`0x48932e` `=` shout, `0x489396` `-` allies or, with a player's name after it, private; the slots of `FUN_004756c3(1)`."""
    ui, w = make()
    w.players[1].name, w.players[2].name = "Ann", "Bob"
    assert send(ui, "=hi") == [("Ann: hi", ("player", w.players[1].colour))]
    ui.messages.alternative = True
    assert send(ui, "hi") == [("Ann: hi", "yellow")]
    assert send(ui, "=hi") == send(ui, "=hi") == [("Ann: hi", ("player", 0))]          # no shout delay
    assert send(ui, "-hi") == [("Ann: hi", ("player", 1))]
    assert send(ui, "-Bob hi") == [("Ann:  hi", ("player", 4))]                         # the text starts right after the name
    assert send(ui, "-bob hi") == [("Ann: bob hi", ("player", 1))]                      # the name is case sensitive


def test_private_line_to_oneself_shows_twice():
    ui, w = make()
    w.players[1].name, w.players[2].name = "Ann", "Bob"
    assert [t for t, _ in send(ui, "-Ann hi")] == ["Ann:  hi"] * 2                      # one copy to the sender, one to the addressee


def test_a_bare_prefix_is_silent_and_a_prefixed_command_is_a_command():
    ui, _ = make()
    assert send(ui, "=") == send(ui, "-") == []                                        # `0x4f6c00`: an empty text is dropped
    assert send(ui, "=#show map") == []                                                # the server tests `#` after the prefix is gone (`0x4f6cdc`)


def test_cipher_code_switches_the_cheats_on():
    """`FUN_00567618` + ctor `0x5674dc`: the one cipher row decodes to the first 7 characters `##Cowar`; it sets the cheat byte 0x6a (sub 5 line); other '#' lines are silent at level 0."""
    ui, w = make()
    ui.key("return")
    type_text(ui, "##Cow")
    ui.chat_key("return", "", 0)
    assert ui.cheat_level == 0 and ui.messages.queue == []
    ui.key("return")
    type_text(ui, "##Coward")
    ui.chat_key("return", "", 0)
    assert ui.cheat_level == 0x6A
    (text, ms, _), = ui.messages.queue
    assert text == "Player %s has decided to become super-lame and cheat!" % w.players[1].name and ms == 5000
    assert ui.take_sounds() == [(15, 0x64)]


def cheating():
    ui, w = make()
    ui.cheat_level = 0x33
    return ui, w


def test_map_commands_are_prefix_tests():
    ui, w = cheating()
    w.fog = np.zeros((4, 4), np.uint16) if getattr(w, "fog", None) is None else w.fog
    assert send(ui, "#Show map") == []
    assert len(send(ui, "#show mapXYZ")) == 1 and (w.fog & vision.v.IN_SIGHT).all()


def test_other_cheats_become_commands_and_their_answers_lines():
    from engine.sim import Cheat
    from engine.world import CheatReply
    ui, w = cheating()
    assert send(ui, "#create 5 Gold") == [] and ui.take_commands() == [Cheat(1, "#create 5 Gold")]
    w.events[:] = [CheatReply(0, 7, "Ann"), CheatReply(0, 6, "Ann")]
    ui.take_sounds()
    ui.poll(0)
    assert [m[0] for m in ui.messages.queue] == ["Player Ann has succesfully entered a cheat code!", "Player Ann failed"]
    assert w.events == [] and ui.take_sounds() == [(15, 0x64)] * 2
    ui.cheat_level = 0
    assert send(ui, "#create 5 Gold") == [] and ui.take_commands() == []


def test_victory_opens_the_complete_dialog():
    ui, w = cheating()
    assert send(ui, "#victory") == [] and ui.frozen and ui.modals.top.kind == "complete" and ui.take_commands() == []
    assert not w.mission_complete


def test_event_runs_a_script_message(monkeypatch):
    ui, _ = cheating()
    got = []
    monkeypatch.setattr(ui, "_script_message", lambda n, now: got.append(n) or 0)
    send(ui, "#event 12abc")
    assert got == [12]
