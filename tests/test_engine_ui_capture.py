"""A bar toggled by a key while a world press is held (ui-layout 5.1, `0x40c2d4` / `0x40c34d`): the toggle releases the capture like the button would.  Synthetic,
but for the scripted loop at the end, which needs the install."""

import dataclasses
import os

import pytest

from engine.sim import CastSpell, MoveUnits, SelectUnits
from engine.ui import CursorState as S, GameUi, Layout, MainText, OrderInput, SelectionInput
from engine.ui import spellbook as sb
from engine.ui.orders import CAST, MOVE
from engine.view.pick import PickRect
from gear_helpers import item, world_with_hero
from helpers import GFS, needs_graphics

L640 = Layout.for_size(640, 480)
FIRE_ARROW = sb.slot_of_spell(1)


class Rig:
    """`GameUi` + the two inputs wired as the loop wires them; `cursor` is what the chooser gives away from the bars."""

    def __init__(self, sel=(), cursor=S.MOVE, picks=()):
        self.world, self.hero = world_with_hero()
        self.ui = GameUi(L640, self.world, 1, MainText(), MainText(), MainText())
        self.orders = OrderInput(1, 640, lambda: sel, lambda: "own" if sel else "none", mask_fn=lambda: 1 << FIRE_ARROW)
        self.orders.book = self.ui.book
        self.select = SelectionInput(1, 640, lambda: picks, lambda e: 1, lambda: sel)
        self.cursor, self.pos, self.hovered = cursor, (100, 100), None
        self.out, self.seen = [], []
        self.ui.capture_release = lambda: self.release(self.pos)

    def release(self, pos):
        def dispatch():
            over = self.ui.book.contains(pos) or self.ui.pack.contains(pos)
            return S.DEFAULT if over else self.cursor, (3, 4), self.hovered
        if self.select.corner is not None:
            self.seen.append((self.ui.pack.open, self.ui.book.open))
        self.out += self.orders.world_release(self.select, pos, False, dispatch)


@pytest.mark.parametrize("key,bars", [("i", (True, False)), ("`", (True, False)), ("b", (False, True)), ("q", (False, True)), (" ", (True, False))])
def test_a_key_toggle_releases_the_held_click_after_the_toggle_and_the_button_then_does_nothing(key, bars):
    r = Rig(sel=(7,))
    r.select.press(100, 100)
    r.ui.key(key)
    assert r.out == [MoveUnits(1, (7,), (3, 4))] and r.seen == [bars]           # Space: inside the first message, the book is not open yet
    assert r.select.corner is None
    r.release((300, 300))                                                       # the button comes up later: `mgr+0x9c` is 0
    assert len(r.out) == 1


def test_the_held_frame_selects_what_it_holds():
    r = Rig(sel=(7,), picks=[PickRect(5, 90, 90, 120, 120), PickRect(6, 300, 300, 320, 320)])
    r.select.press(80, 80)
    r.orders.pending = MOVE
    r.pos = (200, 200)
    r.ui.key("b")
    assert r.out == [SelectUnits(1, (5,), toggle=False)] and r.orders.pending == 0


def test_closing_a_bar_releases_too():
    r = Rig(sel=(7,))
    r.ui.pack.open_pack()
    r.select.press(100, 100)
    r.ui.key("i")
    assert not r.ui.pack.open and r.out == [MoveUnits(1, (7,), (3, 4))]


def test_a_click_under_the_bar_that_just_opened_orders_nothing_but_ends_the_mode():
    r = Rig(sel=(7,))
    r.pos = (100, 440)
    r.orders.pending = MOVE
    r.select.press(100, 440)
    r.ui.key("b")
    assert r.ui.book.contains(r.pos) and r.out == [] and r.orders.pending == 0 and r.select.corner is None


def test_the_cast_mode_over_the_new_book_ends_and_the_book_stays_open():
    r = Rig(sel=(7,), cursor=S.CAST)
    r.pos = (100, 440)
    r.orders.pending, r.orders.spell = CAST, 1
    r.select.press(100, 440)
    r.ui.key("b")
    assert r.out == [] and r.orders.pending == 0 and r.ui.book.open              # only the cast branch closes it (`0x41790b`)


def test_space_with_both_bars_open_does_not_reopen_the_book_its_cast_closed():
    r = Rig(sel=(7,), cursor=S.CAST)
    r.hovered = 9
    r.ui.key(" ")
    r.orders.pending, r.orders.spell, r.orders.slot = CAST, 1, FIRE_ARROW
    r.select.press(100, 100)
    r.ui.key(" ")
    assert r.out == [CastSpell(1, (7,), 1, 9)] and not r.ui.pack.open and not r.ui.book.open


def test_space_of_a_dead_hero_and_keys_without_a_capture_release_nothing():
    r = Rig(sel=(7,))
    r.ui.key("i")
    r.ui.key("i")
    assert r.out == [] and r.seen == []
    r.world.players[1].main_hero = r.hero.id
    r.hero.hp = -40
    r.select.press(100, 100)
    r.ui.key(" ")
    assert r.out == [] and r.select.corner == (100, 100)                        # `0x40cd6e`: neither message is sent


def test_a_carried_item_stays_on_the_pointer():
    r = Rig()
    r.hero.stats = dataclasses.replace(r.hero.stats, name="Fighter_Hero")       # `is_hero`: a hero template name
    r.hero.pack = (item("Sword"),)
    r.world.players[1].selection = (r.hero.id,)
    r.ui.pack.open_pack()
    r.ui.sync_pack()
    c = r.ui.pack.cell_rect(0)
    assert r.ui.pack_mouse_move((c.x + 20, c.y + 20), True, False) and r.ui.pack.carried is not None
    r.ui.key("i")
    assert not r.ui.pack.open and r.ui.pack.carried is not None and r.out == []


def test_the_clip_is_the_one_of_the_press_until_the_capture_ends():
    r = Rig()
    r.ui.pack.open_pack()
    assert r.select.confine((600, 470)) == (600, 470)                           # no capture: the pointer is free
    r.select.press(100, 100, L640.capture_clip(r.ui.pack.open, r.ui.book.open))
    assert r.select.confine((600, 470)) == (479, 389) and r.select.confine((-3, 50)) == (0, 50) and r.select.confine(None) is None
    r.ui.pack.close()
    assert r.select.confine((600, 470)) == (479, 389)                           # `0x40c4ec`: computed by the press only
    r.release((100, 100))
    assert r.select.confine((600, 470)) == (600, 470)


@needs_graphics
def test_the_loop_releases_a_held_frame_on_a_key():
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame = pytest.importorskip("pygame")
    from allods2.assets import AssetCache
    from allods2.cli import open_map
    from engine.backend_pygame import window
    from engine.view import Camera, DrawOptions, TerrainView, build_draw_list
    from engine.world import World
    assets = AssetCache(GFS)
    w = World.from_map(open_map("53", GFS), assets)                             # the one map with a unit of the human
    u = next(u for u in w.units.values() if u.owner == 1)
    v = L640.viewport
    cam = Camera(v.w, v.h, w.width, w.height, u.x * 32 - v.w // 2, u.y * 32 - v.h // 2, border=256)
    pick = next(r for r in build_draw_list(w, cam, 0, assets, DrawOptions()).picks if r.entity == u.id)
    a, b = (pick.x1 - 20, pick.y1 - 20), (pick.x2 + 20, pick.y2 + 20)
    ev = pygame.event.Event
    window.ensure_display(*L640.size)
    pygame.event.post(ev(pygame.MOUSEBUTTONDOWN, pos=a, button=1))
    pygame.event.post(ev(pygame.MOUSEMOTION, pos=b, rel=(b[0] - a[0], b[1] - a[1]), buttons=(1, 0, 0)))
    pygame.event.post(ev(pygame.KEYDOWN, key=pygame.K_i, mod=0, unicode="i"))
    pygame.event.post(ev(pygame.MOUSEBUTTONUP, pos=(20, 20), button=1))
    bars = []
    sim = window.run(w, TerrainView(w, assets.tileset()), cam, L640, assets=assets, max_frames=8, frame_hook=lambda f, ui, world: bars.append(ui.pack.open))
    assert w.players[1].selection == (u.id,) and bars[-1]
    assert [c for _, c in sim.log if isinstance(c, (SelectUnits, MoveUnits))] == [SelectUnits(1, (u.id,))]      # the button's own release adds nothing


def _run_loop(monkeypatch, unit_y, script):
    """Map 53 at 640x480 with the human's unit centred on view row `unit_y`; `script(frame, ui, post)` runs before each frame.  Returns (its id, its player, the log, the clips given
    to the OS pointer); the frames after the script leave time for the tick that runs the commands."""
    monkeypatch.setenv("SDL_VIDEODRIVER", os.environ.get("SDL_VIDEODRIVER", "dummy"))
    pygame = pytest.importorskip("pygame")
    from allods2.assets import AssetCache
    from allods2.cli import open_map
    from engine.backend_pygame import window
    from engine.view import Camera, DrawOptions, TerrainView, build_draw_list
    from engine.world import World
    assets = AssetCache(GFS)
    w = World.from_map(open_map("53", GFS), assets)
    u = next(u for u in w.units.values() if u.owner == 1)
    v = L640.viewport
    cam = Camera(v.w, v.h, w.width, w.height, u.x * 32 - v.w // 2, u.y * 32 - v.h // 2)                 # no border: the unit stands near the top edge
    pick = next(r for r in build_draw_list(w, cam, 0, assets, DrawOptions()).picks if r.entity == u.id)
    cam.move_by(0, (pick.y1 + pick.y2) // 2 - unit_y)
    pick = next(r for r in build_draw_list(w, cam, 0, assets, DrawOptions()).picks if r.entity == u.id)
    clips = []
    monkeypatch.setattr(window, "confine_pointer", clips.append)

    def post(kind, pos, held=True):
        extra = dict(rel=(1, 1), buttons=(int(held), 0, 0)) if kind == "MOUSEMOTION" else dict(button=1)
        pygame.event.post(pygame.event.Event(getattr(pygame, kind), pos=pos, **extra))
    window.ensure_display(*L640.size)
    pygame.event.clear()
    sim = window.run(w, TerrainView(w, assets.tileset()), cam, L640, assets=assets, max_frames=40, frame_hook=lambda f, ui, world: script(f, ui, post, pick))
    return u.id, w.players[1], [c for _, c in sim.log if isinstance(c, (SelectUnits, MoveUnits))], clips


@needs_graphics
@pytest.mark.parametrize("bar", [False, True])
def test_the_loop_stops_the_frame_at_the_top_of_an_open_bar(monkeypatch, bar):
    def script(f, ui, post, pick):
        if f == 0:
            assert 390 < pick.y1 and pick.y2 < 480                              # the unit stands wholly under the inventory
            if bar:
                ui.toggle_pack()
        elif f == 1:
            post("MOUSEBUTTONDOWN", (20, 300))
        elif f == 3:
            post("MOUSEMOTION", (630, 475))
            post("MOUSEBUTTONUP", (630, 475))
    uid, _, log, clips = _run_loop(monkeypatch, 435, script)
    assert log == ([] if bar else [SelectUnits(1, (uid,))])
    assert clips == [L640.capture_clip(bar, False), None]                       # held from the press to the release


@needs_graphics
@pytest.mark.parametrize("book,moved", [(False, True), (True, False), (True, True)])
def test_the_loop_drops_the_capture_over_the_book_that_opened_during_the_drag(monkeypatch, book, moved):
    """`C` opens the book without a release (`0x418ba0`), the clip is still that of the press; the book ends the capture, nothing is selected (`0x4c77a2`)."""
    seen = []

    def script(f, ui, post, pick):
        if f == 0:
            post("MOUSEBUTTONDOWN", (20, 20))
        elif f == 2:
            if book:
                ui.book.open_book()
            post("MOUSEMOTION", (470, 390))                                     # still above the book
        elif f == 4:
            if moved:
                post("MOUSEMOTION", (470, 440))
            post("MOUSEBUTTONUP", (470, 440))
            seen.append(ui.book.open)
    uid, _, log, clips = _run_loop(monkeypatch, 240, script)
    assert log == ([] if book else [SelectUnits(1, (uid,))]) and seen == [book] and clips == [L640.capture_clip(False, False), None]


def test_confine_pointer_sets_and_frees_the_rect_of_the_display_window(monkeypatch):
    monkeypatch.setenv("SDL_VIDEODRIVER", os.environ.get("SDL_VIDEODRIVER", "dummy"))
    pygame = pytest.importorskip("pygame")
    from engine.backend_pygame import window
    window.ensure_display(*L640.size)
    with pytest.warns(DeprecationWarning):
        win = pygame.Window.from_display_module()
    window.confine_pointer(L640.capture_clip(True, False))
    assert tuple(win.mouse_rect) == (0, 0, 480, 390)
    window.confine_pointer(None)
    assert win.mouse_rect is None
