"""The money cell of the main hero's backpack strip and its amount dialog (ui-layout 11.13: `0x411852`, `0x4a3a1d`, `FUN_00440da0`).  Synthetic; the drawing test needs the install."""

import pytest

from engine.sim import DropGold, MoveItem, gear
from engine.ui import MainText
from engine.ui import pack as pk
from engine.ui.golddialog import parse_amount
from helpers import GFS, needs_data
from test_engine_ui_pack import cell_pos, hero_world, ui_for


def money_ui(gold=2500, n_items=2):
    w, u = hero_world(n_items=n_items)
    w.players[1].main_hero, w.players[1].gold = u.id, gold
    return w, u, ui_for(w)


def drag(ui, k, shift=False):
    return ui.pack_mouse_move(cell_pos(ui, k), True, shift)


def test_money_is_the_last_cell_of_the_main_hero_only():
    w, u, ui = money_ui()
    pack = ui.pack.pack_of(w)
    assert (len(pack), pack[-1].code, pack[-1].count) == (3, pk.MONEY, 2500)
    assert [c.item.code for c in ui.pack.views(w).cells][-1] == pk.MONEY
    assert ui.pack.tooltip_text(cell_pos(ui, 2), w, ui.main) == "m4a"
    w.players[1].main_hero = u.id + 1
    assert len(ui.pack.pack_of(w)) == 2


def test_money_cell_stays_with_no_gold_and_counts_for_scrolling():
    w, _, ui = money_ui(gold=0, n_items=5)
    assert ui.pack.pack_of(w)[-1].count == 0 and ui.pack.views(w).right is not None       # 5 columns, 6 entries
    w, _, ui = money_ui(gold=0)
    assert not drag(ui, 2) and ui.pack.carried is None
    ui.mouse_down(cell_pos(ui, 2), clicks=2)
    assert not ui.frozen


@pytest.mark.parametrize("gold,shift,taken", [(2500, False, 1000), (2500, True, 2500), (300, False, 300)])
def test_drag_takes_a_thousand_or_all_with_shift(gold, shift, taken):
    w, _, ui = money_ui(gold)
    assert drag(ui, 2, shift) and ui.pack.carried.count == taken
    assert ui.pack.pack_of(w)[-1].count == gold - taken and w.players[1].gold == gold
    assert ui.pack.left_up(cell_pos(ui, 0), w, 1) == ()                                   # back in the strip: no command, the cell is whole again
    assert ui.pack.carried is None and ui.pack.pack_of(w)[-1].count == gold


def test_release_on_the_map_sends_the_gold_and_the_server_value_ends_the_difference():
    w, u, ui = money_ui()
    drag(ui, 2)
    cmds = ui.pack.drop_on_ground(w, 1, (u.x, u.y))
    assert cmds == (DropGold(1, (u.id,), 1000, (u.x, u.y)),) and ui.pack.shown_gold(w) == 1500
    assert gear.drop_gold(w, w.players[1], u, 1000, (u.x, u.y))
    ui.sync_pack()
    assert ui.pack.shown_gold(w) == w.players[1].gold == 1500


def test_release_on_the_info_panel_returns_the_money():
    w, _, ui = money_ui()
    drag(ui, 2)
    assert ui.pack.equip_carried(w, 1) == () and ui.pack.carried is None and ui.pack.shown_gold(w) == 2500


def test_a_cancelled_carry_keeps_the_gold_missing_until_the_next_gold_message():
    w, _, ui = money_ui()                                                                 # quirk of `FUN_0048ae1e`
    drag(ui, 2)
    ui.pack.cancel_carry()
    assert ui.pack.shown_gold(w) == 1500 and w.players[1].gold == 2500
    w.players[1].gold = 2600
    assert ui.pack.shown_gold(w) == 2600


def test_an_item_dropped_on_the_money_cell_goes_to_the_end():
    w, u, ui = money_ui()
    drag(ui, 0)                                                                           # the only piece leaves: the money moves one cell left
    assert ui.pack.pack_of(w)[1].code == pk.MONEY
    (cmd,) = ui.pack.left_up(cell_pos(ui, 1), w, 1)
    assert isinstance(cmd, MoveItem)
    first = u.pack[0].code
    gear.move_item(w, u, cmd.src_kind, cmd.dst_kind, cmd.src_index, cmd.dst_index, cmd.count)
    assert u.pack[-1].code == first


def test_f_key_on_money_does_nothing():
    w, _, ui = money_ui()
    assert ui.pack.bind_key(4, cell_pos(ui, 2), w)
    assert ui.pack.use_key(4, w, 1) == () and ui.pack.carried is None and ui.pack.shown_gold(w) == 2500


@pytest.mark.parametrize("text,n", [("0", 0), ("250", 250), ("12.9", 12), (" 7x", 7), ("-5", 0), ("99999", 2500), ("1e3", 1000), ("abc", 0), ("", 0)])
def test_the_amount_is_read_as_a_float_and_clamped(text, n):
    assert parse_amount(text, 2500) == n


def open_dialog():
    w, u, ui = money_ui()
    ui.dialogs = MainText(["d%02x" % i for i in range(0x40)])
    ui.mouse_down(cell_pos(ui, 2), clicks=2)
    assert ui.modals.kinds() == ("gold",)
    return w, u, ui, ui.modals.top


def test_dialog_geometry_texts_and_focus():
    _, _, ui, d = open_dialog()
    assert (d.frame.x, d.frame.y, d.frame.w, d.frame.h) == (0x64, 480 - 0xC8, 0x128, 0xA8)
    assert d.edit.text == "0" and d.focus == "edit" and [b.label for b in d.buttons] == ["d00", "d01"] and [t for t, _ in d.labels] == ["d30", "d31"]
    assert ui.modal_tip((d.buttons[0].rect.x + 1, d.buttons[0].rect.y + 1)) == "d2e"
    ui.key("tab")
    assert d.focus == 0
    ui.key("tab", shift=True)
    assert d.focus == "edit"


def test_enter_drops_the_typed_amount_at_the_hero():
    w, u, ui, d = open_dialog()
    ui.key("delete")
    for ch in "350":
        ui.key("", ch)
    ui.key("return")
    assert not ui.frozen and ui.take_commands() == [DropGold(1, (u.id,), 350, (u.x, u.y))] and ui.take_commands() == []
    assert ui.pack.shown_gold(w) == 2150


def test_escape_cancel_and_zero_drop_nothing():
    w, _, ui, d = open_dialog()
    ui.key("escape")
    ui.pack.on_money()
    ui.key("return")                                                                      # "0"
    ui.pack.on_money()
    r = d.buttons[1].rect
    ui.mouse_down((r.x + 2, r.y + 2))
    ui.mouse_up((r.x + 2, r.y + 2))
    assert not ui.frozen and ui.take_commands() == [] and ui.pack.shown_gold(w) == 2500


def test_the_field_keeps_its_caret_between_openings():
    _, _, ui, d = open_dialog()                                                           # one object per game; setting the text does not move the caret
    for ch in "12":
        ui.key("", ch)
    ui.key("escape")
    ui.pack.on_money()
    assert ui.modals.top is d and (d.edit.text, d.edit.caret) == ("0", 2)


@needs_data
def test_the_money_cell_and_the_dialog_are_drawn():
    pygame = pytest.importorskip("pygame")
    from engine.backend_pygame.panels import Panels
    from engine.backend_pygame.window import ensure_display
    w, _, ui = money_ui(1234567)
    ui.dialogs = MainText.load(GFS, "main/text/dialogs.txt")
    window = ensure_display(640, 480)
    panels = Panels(GFS, ui.layout)
    assert panels.item_surface(pk.MONEY).get_size() == (80, 80)
    window.fill((0, 0, 0))
    panels.draw_pack(window, ui, ui.pack.views(w), ui.main)
    ui.pack.on_money()
    before = pygame.surfarray.array3d(window)
    panels.draw_dialogs(window, ui, None)
    r = ui.modals.top.edit_rect
    after = pygame.surfarray.array3d(window)
    assert (before != after)[r.x:r.right, r.y:r.bottom].any()
