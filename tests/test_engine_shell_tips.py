"""The tooltips of the shell's windows other than the options (docs/engine/shell.md 5.1, save-ui.md 2): which text a point has, and that the one box of `engine/shell/tips.py` is drawn
last on every screen.  The Save / Load windows and the town scene run on synthetic data; the screens that need pictures use the install."""

import os

import pytest

pytest.importorskip("pygame")
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import numpy as np  # noqa: E402

from engine import inn as I  # noqa: E402
from engine import saveslots as SS  # noqa: E402
from engine import townscene as TS  # noqa: E402
from engine.shell import Key, Move, Press, Release, Shell, Tooltip  # noqa: E402
from engine.shell import chargen as cg, newgame as NG, saveload as SL  # noqa: E402
from allods2.common import as_fs  # noqa: E402
from helpers import GFS, needs_graphics  # noqa: E402
from shell_scenarios import chargen_centre, make_shell, mask_centre  # noqa: E402
from test_engine_inn import shell_in_inn  # noqa: E402
from test_engine_saveslots import fake  # noqa: E402
from test_engine_shell_campaign import to_chargen  # noqa: E402
from test_engine_shell_saveload import mid, press_button  # noqa: E402
from test_engine_shop import shop_shell  # noqa: E402


class Numbers:
    """A text table whose line i is `<name>:<i>`."""

    def __init__(self, name):
        self.name = name

    def line(self, i):
        return "%s:%x" % (self.name, i)


def box(ops):
    assert not any(isinstance(o, Tooltip) for o in ops[:-1])
    return ops[-1] if ops and isinstance(ops[-1], Tooltip) else None


def dialog(cls, tmp_path, n=3):
    for i in range(n):
        fake(tmp_path / ("game%04d.sav" % i), "save %d" % i, mtime=1000 * (i + 1))
    d = cls(Shell(None, (800, 600)), SS.SaveSlots(tmp_path))
    d.texts.t["d"] = Numbers("d")
    return d


def row_point(d, i):
    x, y, _, _ = d.abs(d.list.rect)
    return x + 10, y + i * SL.ROW + 4


# -- Save / Load --------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("cls, lines", ((SL.LoadDialog, ["d:1a", "d:9e", "d:1b"]), (SL.SaveDialog, ["d:20", "d:9e", "d:21"])))
def test_button_texts_of_the_save_and_load_windows_whether_enabled_or_not(cls, lines, tmp_path):
    for n in (0, 3):
        d = dialog(cls, tmp_path, n)
        assert [d.tooltip_text(mid(d.abs(r))) for r in d.button_rects()] == lines
        assert d.enabled()[0] == (n == 3 and cls is SL.LoadDialog)
        assert d.tooltip_text((d.fx + 5, d.fy + 5)) == d.tooltip_text((0, 0)) == ""


def test_only_the_edit_field_of_the_save_window_has_the_name_text(tmp_path):
    d = dialog(SL.SaveDialog, tmp_path)
    assert d.tooltip_text(mid(d.edit_rect())) == "d:1e"


def test_a_row_shows_its_file_with_the_date_and_draws_the_description_only(tmp_path):
    d = dialog(SL.LoadDialog, tmp_path)
    assert d.list.rows == ["save 2", "save 1", "save 0"]
    assert [d.tooltip_text(row_point(d, i)) for i in range(4)] == [SS.entry_text(s) for s in d.slots] + [""]
    assert d.tooltip_text(row_point(d, 0)).startswith("save 2 ") and d.tooltip_text(row_point(d, 0)).count(":") == 2
    x, y, w, h = d.abs(d.list.rect)
    assert d.tooltip_text((x + w + 4, y + 4)) == ""                                  # the scroll bar
    s = dialog(SL.SaveDialog, tmp_path)
    assert s.tooltip_text(row_point(s, 0)) == ""                                     # the new file's row is empty
    assert [s.tooltip_text(row_point(s, i)) for i in (1, 2, 3, 4)] == [SS.entry_text(e) for e in s.slots] + [""]


def test_a_scrolled_list_answers_for_the_row_shown(tmp_path):
    d = dialog(SL.LoadDialog, tmp_path, 20)
    d.list.scroll(3)
    assert d.list.top == 3 and d.tooltip_text(row_point(d, 0)) == SS.entry_text(d.slots[3])


def test_the_box_over_the_load_window_its_clock_and_the_yes_no_window(tmp_path):
    d = dialog(SL.LoadDialog, tmp_path)
    p = mid(d.abs(d.button_rects()[1]))
    d.event(Move(*p))
    d.update(499)
    assert box(d.ops()) is None
    d.update(1)
    tip = box(d.ops())
    assert tip.lines == ("d:9e",) and (tip.x, tip.bottom) == p                       # screen points, on a screen larger than 640x480 too
    d.event(Key("down"))
    assert box(d.ops()) is None
    press_button(d, 1)
    assert d.box is not None and d.tooltip_text(p) == ""                             # no window under the modal one is asked, and it has no texts


def test_the_town_scene_hands_the_clock_to_the_window_it_opens(tmp_path):
    sh, _, _ = shop_shell()
    sh.go("town")
    town = sh.current
    town.main, town.hint = Numbers("m"), False
    p = town.point_of(TS.INN)
    sh.handle(Move(*p))
    sh.update(500)
    assert box(town.scene().ops).lines == ("m:ec",)
    sh.slots = SS.SaveSlots(tmp_path)
    town.dialog = d = SL.LoadDialog(sh, sh.slots)
    d.texts.t["d"] = Numbers("d")
    assert town.tooltip_text(p) == ""
    sh.handle(Move(*mid(d.abs(d.button_rects()[2]))))
    sh.update(500)
    assert box(town.scene().ops).lines == ("d:1b",)


# -- the town scene -------------------------------------------------------------------------------------------------------------------------------

def test_the_regions_of_a_town_and_of_kaarg():
    sh, _, _ = shop_shell()
    sh.go("town")
    town = sh.current
    town.main, town.hint = Numbers("m"), False
    seen = {}
    for kind in (1, 2):
        town.core.town = kind
        for region in (0, 1, 2, 4, 8, 0x10, 0x20, 0x200, 0x400, 0x800, 0x1000):
            town._region = lambda x, y: region
            seen[kind, region] = town.tooltip_text((5, 5))
    assert {k[1]: v for k, v in seen.items() if k[0] == 1 and v} == {1: "m:e9", 2: "m:ec", 4: "m:ea", 8: "m:ed", 0x10: "m:eb"}
    assert {k[1]: v for k, v in seen.items() if k[0] == 2 and v} == {1: "m:e9", 2: "m:ec", 4: "m:168", 8: "m:ed", 0x10: "m:eb", 0x200: "m:167", 0x400: "m:16a", 0x800: "m:169"}
    town.core.town, town._region = 1, lambda x, y: 1
    town.hint = True
    x, y, w, h = town.tips_win.rect
    ox, oy = town.origin
    assert town.tooltip_text((ox + x + 3, oy + y + 3)) == "" and town.tooltip_text((ox + x - 3, oy + y + 3)) == "m:e9"      # the tips window is above the picture
    town.open_menu()
    assert town.tooltip_text((ox + x - 3, oy + y + 3)) == ""


# -- new game and the class column ---------------------------------------------------------------------------------------------------------------

@needs_graphics
def test_new_game_texts():
    sh, _ = make_shell(GFS)
    sh.start("menu")
    sh.settings.tips = False
    sh.go("newgame")
    cur = sh.current
    cur.main = Numbers("m")
    got = {v: cur.tooltip_text(mask_centre(sh, cur.mask, v)) for v in range(20, 200, 20)}
    assert got == {20: "m:f7", 40: "m:f8", 60: "m:f9", 80: "m:fa", 100: "m:fc", 120: "m:fd", 140: "m:fb", 160: "m:ff", 180: "m:fe"}
    ox, oy = cur.origin
    nx, ny, w, h = NG.NAME_RECT
    assert cur.tooltip_text((ox + nx + 1, oy + ny + 1)) == cur.tooltip_text((ox + nx + w - 1, oy + ny + h - 1)) == "m:100"
    sh.handle(Move(*mask_centre(sh, cur.mask, 180)))
    sh.update(500)
    assert box(cur.scene().ops).lines == ("m:fe",)


@needs_graphics
def test_class_column_texts():
    for hero, code, base in ((0, 0, 0xAB), (3, 0x40, 0xB0)):
        sh, _ = make_shell(GFS)
        cur = to_chargen(sh, hero, code)
        cur.main, cur.hint = Numbers("m"), False
        assert [cur.tooltip_text(chargen_centre(sh, "class", k)) for k in range(4)] == ["m:%x" % (base + k) for k in range(4)]
        cur.hint = True
        ox, oy = cur.origin
        assert all(cur.tooltip_text((ox + x, oy + y)) == "" for x in range(cg.HINT[0], cg.HINT[0] + cg.HINT[2], 9) for y in range(cg.HINT[1], cg.HINT[1] + cg.HINT[3], 9))


@needs_graphics
def test_the_box_is_at_the_pointer_on_a_larger_screen():
    sh, _ = make_shell(GFS, (1024, 768))
    cur = to_chargen(sh)
    p = chargen_centre(sh, "plus", 1)
    sh.handle(Move(*p))
    sh.update(500)
    tip = box(cur.scene().ops)
    assert (tip.x, tip.bottom) == p


# -- the inn ------------------------------------------------------------------------------------------------------------------------------------------

def local(cur, x, y):
    return cur.origin[0] + x, cur.origin[1] + y


def test_the_info_panel_of_the_inn():
    sh, _ = shell_in_inn()
    cur = sh.current
    cur.main, cur.hint = Numbers("m"), False
    assert [cur.tooltip_text(local(cur, *mid(r))) for r in (*I.ARROWS, I.MODE_BUTTON)] == ["m:34", "m:35", "m:c" if cur.info_text else "m:d"]
    text = cur.info_text
    sh.panel.toggle()
    assert cur.info_text != text and cur.tooltip_text(local(cur, *mid(I.MODE_BUTTON))) == ("m:d" if text else "m:c")
    assert all(cur.tooltip_text(local(cur, *mid(r))) == "" for r in I.BUTTONS)


@needs_graphics
def test_the_dolls_of_the_inn_name_the_items_worn():
    sh, _ = shell_in_inn(2, 60, {n: (1 + n % 2, 2) for n in range(1, 8)}, fs=as_fs(GFS))
    cur = sh.current
    cur.hint = False
    if cur.info_text:
        sh.panel.toggle()
    ix, iy, iw, ih = I.INFO_PANEL
    texts = lambda x0, y0, w, h: {cur.tooltip_text(local(cur, x, y)) for x in range(x0, x0 + w, 3) for y in range(y0, y0 + h, 3)} - {""}
    own = texts(ix, iy + 40, iw, 160)
    assert own and not any(t.startswith("m:") for t in own)
    human = next(i for i, p in enumerate(cur.state.persons) if p.template is not None and p.template.kind == "human")
    cur.state.sel = human
    assert texts(12, 240, 160, 240)
    sh.panel.toggle()
    line = cur.main.line                                                              # text mode: the rows (`FUN_0046b9f0`), no doll
    assert texts(ix, iy, iw, ih) == {line(k) for k in (0xC, 0x34, 0x35, *range(0x9B, 0xB5))}
    assert cur.tooltip_text(local(cur, ix + 6, iy + 2 + 0x2C)) == line(0x9B) and cur.tooltip_text(local(cur, ix + 6, iy + 1 + 0x2C)) == ""
    sheet = texts(0, 0, 160, 238)                                                     # the left sheet: the point is not shifted by the rows' 12 px; no Weight / XP of a stranger
    assert {line(k) for k in range(0x9B, 0xA5)} <= sheet and not sheet & {line(0xA5), line(0xAA)}
    assert cur.tooltip_text(local(cur, 0x4F, 0x2C)) == line(0x9B) and cur.tooltip_text(local(cur, 0x50, 0x2C)) == line(0x9F)
    px, py = next((x, y) for x in range(12, 172, 3) for y in range(240, 480, 3) if cur.tooltip_text(local(cur, x, y)))
    sh.handle(Move(*local(cur, px, py)))
    sh.update(500)
    assert box(cur.scene().ops) is not None
    sh.handle(Release(*local(cur, px, py)))
    assert box(cur.scene().ops) is None


# -- a held button -------------------------------------------------------------------------------------------------------------------------------

def test_no_box_comes_while_the_left_button_rests_held(tmp_path):
    d = dialog(SL.LoadDialog, tmp_path)
    pos = mid(d.abs(d.button_rects()[1]))
    d.event(Move(*pos))
    d.update(200)
    d.event(Press(*pos))
    d.update(400)                                       # the crossing under the held button
    assert box(d.scene_ops()) is None
    d.tips_event(Release(*pos))
    d.update(1000)
    assert box(d.scene_ops()) is None                   # the crossing is over: a new box needs a move
    d.event(Move(pos[0] + 1, pos[1]))
    d.update(500)
    assert box(d.scene_ops()) is not None


def test_moves_with_the_right_button_held_are_seen_at_its_release(tmp_path):
    d = dialog(SL.LoadDialog, tmp_path)
    a, b = (mid(d.abs(d.button_rects()[i])) for i in (0, 1))
    d.event(Move(*a))
    d.event(Press(*a, 3))
    d.event(Move(*b))
    d.update(500)
    old = box(d.scene_ops())
    assert old is not None and list(old.lines) == [d.tooltip_text(a)]          # the clock ran on at the old place
    d.event(Release(*b, 3))
    assert box(d.scene_ops()) is None
    d.update(499)
    assert box(d.scene_ops()) is None
    d.update(1)
    assert list(box(d.scene_ops()).lines) == [d.tooltip_text(b)]


def test_a_window_opened_by_a_press_knows_the_held_button(tmp_path):
    sh = Shell(None, (800, 600))
    sh.handle(Press(5, 5))
    assert sh.held == {1}
    d = SL.LoadDialog(sh, SS.SaveSlots(tmp_path))
    d.texts.t["d"] = Numbers("d")
    pos = mid(d.abs(d.button_rects()[1]))
    d.event(Move(*pos))
    d.update(500)
    assert box(d.scene_ops()) is None
    sh.handle(Release(5, 5))
    assert sh.held == set() and d.tip_held == {1}       # the dialog's copy ends with its own release
    d.tips_event(Release(*pos))
    d.event(Move(pos[0] + 1, pos[1]))
    d.update(500)
    assert box(d.scene_ops()) is not None


# -- against the install --------------------------------------------------------------------------------------------------------------------------

@needs_graphics
def test_the_load_window_over_the_main_menu_draws_the_box_with_the_real_text(tmp_path):
    from engine.backend_pygame import shell as backend
    fake(tmp_path / "game0000.sav", "first", mtime=1000)
    sh, _ = make_shell(GFS)
    sh.slots = SS.SaveSlots(tmp_path)
    sh.start("menu")
    sh.go("load")
    d = sh.current.dialog
    art = backend.Painter(sh.fs)
    shot = lambda: np.asarray(backend.screenshot(sh, art)).copy()
    sh.handle(Move(*mid(d.abs(d.button_rects()[1]))))
    before = shot()
    sh.update(500)
    tip = box(sh.current.scene().ops)
    assert tip is not None and len(tip.lines) == 2 and all(tip.lines)
    ys, xs = np.nonzero((shot() != before).any(axis=2))
    assert ys.size and xs.min() >= tip.x and xs.max() <= tip.right and ys.min() >= tip.y and ys.max() <= tip.bottom
