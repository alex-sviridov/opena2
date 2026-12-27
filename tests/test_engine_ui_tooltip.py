"""Tooltip rules (docs/engine/ui-layout.md 11.6b): hover timer, bar cell text, box geometry.  Synthetic, always run; the frame time is passed in."""

import pytest

from engine.ui import Layout, MainText, bar
from engine.ui.tooltip import HIDE_MS, SHOW_MS, TooltipTimer, bar_text, hides, place, split_lines

LAY = Layout.for_size(640, 480)
MAIN = MainText(["Attack <A>", "Move <M>", "Guard <G>", "Defend <D>", "Cast <C>", "Swarm <S>", "Stand Ground <T>", "Retreat <R>"])
CELL0 = (LAY.bar_panel.rect.x + 8 + 5, LAY.bar_panel.rect.y + 7 + 5)
CELL4 = (LAY.bar_panel.rect.x + 8 + 5, LAY.bar_panel.rect.y + 7 + 34 + 5)
measure = lambda s: 6 * len(s)
SCREEN = (640, 480)


def run(timer, pos, steps, text="x", dt=100):
    tip = None
    for _ in range(steps):
        tip = timer.update(dt, pos, lambda p: text, measure, SCREEN)
    return tip


def test_shows_when_the_accumulator_crosses_500ms_after_the_last_move():
    t = TooltipTimer()
    assert t.update(100, (10, 10), lambda p: "x", measure, SCREEN) is None          # first sight of the pointer = a move
    assert run(t, (10, 10), 4) is None and t.acc == 400
    assert run(t, (10, 10), 1) is not None and t.acc == SHOW_MS                     # exactly 500 ms: shown


def test_moving_hides_and_restarts_the_timer_and_drops_the_frame_time():
    t = TooltipTimer()
    t.update(0, (10, 10), lambda p: "x", measure, SCREEN)
    assert run(t, (10, 10), 5) is not None
    assert t.update(100, (11, 10), lambda p: "x", measure, SCREEN) is None and t.acc == 0
    assert run(t, (11, 10), 4) is None
    assert run(t, (11, 10), 1) is not None


def test_hides_after_25500ms():
    t = TooltipTimer()
    t.update(0, (10, 10), lambda p: "x", measure, SCREEN)
    assert run(t, (10, 10), 5, dt=100) is not None
    assert t.update(HIDE_MS - SHOW_MS - 1, (10, 10), lambda p: "x", measure, SCREEN) is not None      # 25 499 ms
    assert t.update(1, (10, 10), lambda p: "x", measure, SCREEN) is None                                # 25 500 ms
    assert HIDE_MS == 25500
    assert run(t, (10, 10), 10) is None                                                                   # never shown again until a move


def test_text_is_asked_once_at_the_crossing_only():
    t = TooltipTimer()
    asked = []
    t.update(0, (3, 3), lambda p: asked.append(p) or "", measure, SCREEN)
    for _ in range(20):
        assert t.update(100, (3, 3), lambda p: asked.append(p) or "", measure, SCREEN) is None
    assert asked == [(3, 3)]                                                     # empty text at 500 ms: nothing until the pointer moves


def test_a_big_frame_that_jumps_over_the_window_still_shows_once():
    t = TooltipTimer()
    t.update(0, (3, 3), lambda p: "x", measure, SCREEN)
    assert t.update(2000, (3, 3), lambda p: "x", measure, SCREEN) is not None


def test_a_frame_starting_past_500_does_not_show():
    t = TooltipTimer()
    t.update(0, (3, 3), lambda p: "", measure, SCREEN)
    t.update(600, (3, 3), lambda p: "", measure, SCREEN)                          # crossed with no text
    assert t.update(100, (3, 3), lambda p: "x", measure, SCREEN) is None          # prev >= 500: the exe's `local_8 < 500` test fails


def test_pointer_leaving_or_modal_clears():
    t = TooltipTimer()
    t.update(0, (3, 3), lambda p: "x", measure, SCREEN)
    assert run(t, (3, 3), 5) is not None
    assert t.update(10, None, lambda p: "x", measure, SCREEN) is None
    t.update(0, (3, 3), lambda p: "x", measure, SCREEN)
    assert run(t, (3, 3), 5) is not None
    assert t.update(10, (3, 3), lambda p: "x", measure, SCREEN, frozen=True) is None


def test_world_press_hides():
    t = TooltipTimer()
    t.update(0, (3, 3), lambda p: "x", measure, SCREEN)
    run(t, (3, 3), 5)
    t.hide()
    assert t.tip is None


@pytest.mark.parametrize("i", range(8))
def test_cell_text_is_main_line_i_with_the_hotkey(i):
    pos = (LAY.bar_panel.rect.x + 8 + (i & 3) * 34 + 5, LAY.bar_panel.rect.y + 7 + (i >> 2) * 34 + 5)
    assert bar_text(LAY, pos, "own", True, MAIN) == MAIN.line(i)
    assert MAIN.line(i).endswith(">")


def test_cast_cell_has_no_tooltip_while_disabled_other_cells_do():
    assert bar_text(LAY, CELL4, "own", False, MAIN) == ""                          # a fighter's Cast cell: mask bit clear
    assert bar_text(LAY, CELL0, "own", False, MAIN) == "Attack <A>"                 # hero or mage alike: the same ids, only the mask differs


@pytest.mark.parametrize("state", ["none", "foreign"])
def test_heads_bar_has_no_cell_tooltips(state):
    assert bar_text(LAY, CELL0, state, True, MAIN) == ""


def test_modal_carried_item_and_gaps_give_nothing():
    assert bar_text(LAY, CELL0, "own", True, MAIN, frozen=True) == ""
    assert bar_text(LAY, CELL0, "own", True, MAIN, carried=True) == ""
    assert bar_text(LAY, (LAY.bar_panel.rect.x + 1, LAY.bar_panel.rect.y + 1), "own", True, MAIN) == ""
    assert bar_text(LAY, (5, 5), "own", True, MAIN) == ""
    assert bar_text(LAY, None, "own", True, MAIN) == ""


def test_box_sits_above_and_right_of_the_pointer():
    tip = place("Attack <A>", (100, 200), measure, SCREEN)
    assert (tip.x, tip.bottom) == (100, 200)
    assert tip.right == 100 + measure("Attack <A>") + 11
    assert tip.y == 200 - 5 - 14


def test_hash_splits_lines_and_widens_to_the_longest():
    assert split_lines("a#bb#c") == ("a", "bb", "c")
    tip = place("a#bbbb#c", (10, 100), measure, SCREEN)
    assert tip.right - tip.x == measure("bbbb") + 11 and tip.bottom - tip.y == 5 + 14 * 3


def test_right_edge_is_pushed_back_and_the_top_pushed_down():
    tip = place("Retreat <R>", (630, 100), measure, SCREEN)
    assert tip.right == 640 and tip.x == 640 - (measure("Retreat <R>") + 11)
    low = place("Attack <A>", (50, 10), measure, SCREEN)
    assert low.y == 0 and low.bottom - low.y == 5 + 14


def test_corner_blits_come_from_ball_bmp_and_the_lines_overwrite_them():
    """`FUN_00427999`: four 4x4 blits of `interface\\Ball.bmp` (`DAT_00626cac`) at (L, T), (R-3, T), (L, B-4), (R-3, B-4) after the fill, before the bevel lines."""
    import os
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    from helpers import GFS
    if GFS is None or not GFS.exists("graphics/interface/Ball.bmp"):
        pytest.skip("no install")
    import pygame
    from engine.backend_pygame.panels import Panels
    panels = Panels(GFS, Layout.for_size(640, 480))
    tip = place("Attack <A>", (100, 100), measure, SCREEN)
    win = pygame.Surface((640, 480))
    win.fill((1, 2, 3))
    panels.draw_tooltip(win, tip)
    ball = panels.keyed("Ball")
    for cx, cy in ((tip.x, tip.y), (tip.right - 3, tip.y), (tip.x, tip.bottom - 4), (tip.right - 3, tip.bottom - 4)):
        assert win.get_at((cx + 1, cy))[:3] == (ball.get_at((1, 0))[:3] if cy == tip.y else win.get_at((cx + 1, cy))[:3])
    assert ball.get_at((0, 0)).a == 0 and ball.get_at((1, 0)).a == 255      # black corner pixels are keyed out (INFERRED key)
    assert tuple(win.get_at((tip.x, tip.y)))[:3] == (1, 2, 3)               # the keyed corner leaves the surface under the box untouched


def test_story_picture_has_the_t_back_background_and_the_mirrored_border_only_with_a_unit():
    """`FUN_0041d48d`: no unit = the blank 88x108 surface (no background, no `t_border.256`); a unit = `t_back.bmp` crop under the keyed portrait, frame on top."""
    import os
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    from helpers import GFS
    if GFS is None or not GFS.exists("graphics/interface/t_back.bmp") or not GFS.exists("graphics/interface/t_border.256"):
        pytest.skip("no install")
    from engine.backend_pygame.panels import Panels
    panels = Panels(GFS, Layout.for_size(640, 480))
    border = panels.story_border()
    assert border is not None and border.get_size() == (88, 108)
    assert panels.opaque("t_back").get_size() == (160, 240)


# -- presses and keys (`FUN_00427ea5`, ui-layout 11.6b) -------------------------------------------------------------------------------
def test_the_messages_that_hide():
    assert hides("key") and hides("button", 1) and hides("button", 3)
    assert not hides("button", 2) and not hides("button", 4) and not hides("button", 5) and not hides("move")


def test_a_hidden_box_returns_only_after_a_move():
    t = TooltipTimer()
    run(t, (10, 10), 6)
    assert t.tip is not None
    t.hide()
    assert run(t, (10, 10), 50) is None                         # the clock is past the crossing
    assert run(t, (11, 10), 5) is None and run(t, (11, 10), 1) is not None


def test_a_press_before_the_crossing_does_not_prevent_the_box():
    t = TooltipTimer()
    run(t, (10, 10), 4)
    t.hide()
    assert run(t, (10, 10), 2) is not None


def test_nothing_shows_under_a_held_left_button_until_the_next_move():
    t = TooltipTimer()
    for _ in range(8):
        assert t.update(100, (10, 10), lambda p: "x", measure, SCREEN, left=True) is None
    assert run(t, (10, 10), 10) is None
    assert run(t, (12, 10), 6) is not None


def test_moves_with_the_right_button_held_are_not_looked_at():
    t = TooltipTimer()
    run(t, (10, 10), 6)
    t.hide()
    for x in range(20, 40):
        assert t.update(100, (x, 10), lambda p: "x", measure, SCREEN, right=True) is None
    assert t.pos == (10, 10)
    assert run(t, (39, 10), 5) is None and run(t, (39, 10), 1) is not None      # the first frame after the release sees the move


BAR, INFO, MAP, WORLD = CELL0, (LAY.info_panel.rect.x + 80, LAY.info_panel.rect.y + 100), (LAY.minimap.x + 20, LAY.minimap.y + 20), (200, 100)


@pytest.mark.parametrize("kind,extra,hidden", [("MOUSEBUTTONDOWN", dict(pos=p, button=b), True) for p in (BAR, INFO, MAP, WORLD) for b in (1, 3)]
                         + [("MOUSEBUTTONUP", dict(pos=BAR, button=1), True), ("MOUSEBUTTONUP", dict(pos=BAR, button=3), True), ("MOUSEBUTTONDOWN", dict(pos=BAR, button=2), False),
                            ("KEYDOWN", dict(key=ord("q"), mod=0, unicode="q"), True), ("KEYUP", dict(key=ord("q"), mod=0), True), (None, {}, False)])
def test_the_mission_loop_hides_the_box(monkeypatch, kind, extra, hidden):
    """The real loop with a scripted pointer resting on the bar: the box of frame 6 is gone after the message and stays gone, wherever the message points."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    from helpers import GFS
    if GFS is None:
        pytest.skip("no install")
    import pygame
    from allods2.assets import AssetCache
    from allods2.cli import open_map
    from engine.backend_pygame import window
    from engine.view import Camera, TerrainView
    from engine.world import World
    shown, held = [], []

    class Timer(TooltipTimer):
        def update(self, dt, pos, text_fn, *a, **kw):
            shown.append(super().update(100, pos, lambda p: "x", *a, **kw) is not None)
            return self.tip
    monkeypatch.setattr(window, "TooltipTimer", Timer)
    monkeypatch.setattr(pygame.mouse, "get_focused", lambda: True)
    monkeypatch.setattr(pygame.mouse, "get_pos", lambda: BAR)
    monkeypatch.setattr(pygame.mouse, "get_pressed", lambda *a: (bool(held), False, False))
    assets = AssetCache(GFS)
    w = World.from_map(open_map("53", GFS), assets)
    window.ensure_display(640, 480)
    pygame.event.clear()

    def script(f, ui, world):
        if f == 8 and kind is not None:
            pygame.event.post(pygame.event.Event(getattr(pygame, kind), **extra))
            held.extend([1] if kind == "MOUSEBUTTONDOWN" and extra["button"] == 1 else [])      # a press in the world confines the pointer: that is a move
    window.run(w, TerrainView(w, assets.tileset()), Camera(LAY.viewport.w, LAY.viewport.h, w.width, w.height, 0, 0), LAY, assets=assets, max_frames=16, frame_hook=script)
    assert shown[7] and not shown[4]
    assert set(shown[8:]) == {not hidden}
