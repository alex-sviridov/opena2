"""The options windows (docs/engine/shell.md 5): game options apply on OK only, the sound sliders act live, the values persist in the settings file across restarts
and reach the game's draw options; the in-game menu opens them (no way from the main menu)."""

import os

import pytest

from helpers import GFS, needs_graphics

pygame = pytest.importorskip("pygame")
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

from allods2.common import as_fs  # noqa: E402
from engine.audio import settings as S  # noqa: E402
from engine.shell import Key, Move, Press, Release  # noqa: E402
from engine.shell import options as O  # noqa: E402
from engine.shell.options import NOT_BUILT, OptionsPages, load_texts  # noqa: E402
from shell_scenarios import Recorder  # noqa: E402

pytestmark = needs_graphics
TEXTS = None


def make(page, settings=None, rec=None, size=(640, 480)):
    global TEXTS
    TEXTS = TEXTS or load_texts(as_fs(GFS))
    rec = rec or Recorder()
    return OptionsPages(TEXTS, size, settings or S.Settings(), rec.services, page), rec


def widget(pg, key):
    return next(w for w in pg.widgets() if w.key == key)


def centre(pg, key):
    r = pg.screen_rect(widget(pg, key))
    return r.x + r.w // 2, r.y + r.h // 2


def click(pg, pos):
    pg.event(Move(*pos))
    pg.event(Press(*pos))
    pg.event(Release(*pos))


def drag_to(pg, key, value, release=True):
    """Press on the thumb, move to the x that `0x4da4a1` maps to `value`, release (the slider's only way to a given value)."""
    w = widget(pg, key)
    r = pg.screen_rect(w)
    y = r.y + 8
    pg.event(Press(pg.thumb_left(w) + 8, y))
    x = r.x + 2 + 24 + -(-value * pg.usable(r) // w.maximum)             # the smallest x whose value is `value`
    pg.event(Move(x, y))
    assert pg.value(w) == value
    if release:
        pg.event(Release(x, y))


def test_frames_follow_the_dialog_size_rule_and_are_centred():
    g, _ = make("game")
    s, _ = make("sound")
    assert (g.frame().w, g.frame().h) == (584, 424) and (g.frame().x, g.frame().y) == (28, 28)
    assert (s.frame().w, s.frame().h) == (488, 360) and (s.frame().x, s.frame().y) == (76, 60)
    from engine.shell.options import snap
    assert snap(600, 480) == (584, 424) and snap(540, 420) == (488, 360)       # the exe's constructor sizes (0x4417c3, 0x43cacb)
    big, _ = make("game", size=(1024, 768))
    assert (big.frame().x, big.frame().y) == (220, 172)


def test_game_options_apply_on_ok_only():
    pg, rec = make("game")
    s = pg.settings
    assert s.shadows and s.game_speed == 4
    click(pg, centre(pg, "shadows"))
    click(pg, centre(pg, "show_health"))
    drag_to(pg, "game_speed", 8)
    assert (s.shadows, s.show_health, s.game_speed) == (True, False, 4) and rec.saved == [] and not pg.done      # nothing yet
    click(pg, centre(pg, "ok"))
    assert pg.done and pg.result == "ok"
    assert (s.shadows, s.show_health, s.game_speed) == (False, True, 8)
    assert len(rec.saved) == 1 and rec.saved[0]["game_speed"] == 8


def test_cancel_and_escape_discard_the_game_page():
    pg, rec = make("game")
    click(pg, centre(pg, "smoothing"))
    click(pg, centre(pg, "cancel"))
    assert pg.done and pg.result == "cancel" and pg.settings.smoothing and rec.saved == []
    pg, rec = make("game", pg.settings)
    click(pg, centre(pg, "smoothing"))
    pg.event(Key("escape"))
    assert pg.done and pg.result == "cancel" and pg.settings.smoothing and rec.saved == []


def test_enter_is_the_default_button():
    pg, rec = make("game")
    click(pg, centre(pg, "day_night"))
    pg.event(Key("return"))
    assert pg.result == "ok" and pg.settings.day_night is False
    sd, rec = make("sound")
    sd.event(Key("return"))
    assert sd.result == "return" and len(rec.saved) == 1


def test_animation_off_forces_lighting_off():
    pg, _ = make("game")
    click(pg, centre(pg, "animation"))
    click(pg, centre(pg, "ok"))
    assert (pg.settings.animation, pg.settings.lighting) == (False, False)      # `0x442fb7`


def test_game_speed_slider_range_is_zero_to_eight():
    pg, _ = make("game")
    for v in (0, 8, 4, 2, 7):
        drag_to(pg, "game_speed", v)
        assert pg.draft.game_speed == v
    w = widget(pg, "game_speed")
    pg.event(Press(pg.thumb_left(w) + 8, pg.screen_rect(w).y + 8))              # drag beyond the ends clamps
    pg.event(Move(0, 0))
    assert pg.draft.game_speed == 0
    pg.event(Move(639, 0))
    assert pg.draft.game_speed == 8


def test_slider_geometry_and_clicks_beside_the_thumb_step_by_a_sixteenth():
    pg, _ = make("sound")
    w = widget(pg, "music")
    r = pg.screen_rect(w)
    assert pg.usable(r) == r.w - 52 and pg.step(w) == 6 and pg.step(widget(make("game")[0], "game_speed")) == 1       # `max >> 4`, at least 1
    pg.settings.music = 50
    tl = pg.thumb_left(w)
    assert tl == r.x + 20 + (r.w - 52) * 50 // 100
    pg.event(Press(tl - 10, r.y + 8))                                           # left of the thumb: -6
    assert pg.settings.music == 44 and pg.side == "left"
    pg.event(Release(tl - 10, r.y + 8))
    pg.event(Press(pg.thumb_left(w) + 16 + 3, r.y + 8))                         # right of it: +6
    assert pg.settings.music == 50 and pg.side == "right"
    pg.event(Release(0, 0))
    pg.settings.music = 3
    pg.event(Press(r.x + 1, r.y + 8))                                           # clamps at 0
    assert pg.settings.music == 0
    pg.settings.music = 98
    pg.event(Press(r.right - 2, r.y + 8))
    assert pg.settings.music == 100
    assert pg.slider_value(w, r.x + 26) == 0 and pg.slider_value(w, r.x + 26 + pg.usable(r)) == 100 and pg.slider_value(w, r.x) == 0


def test_slider_drawing_uses_the_confirmed_frames_and_shadows():
    pg, _ = make("sound")
    w = widget(pg, "music")
    r = pg.screen_rect(w)
    sprites = [o for o in pg.scene().ops if hasattr(o, "frame") and r.y <= o.y <= r.y + 8 and r.x <= o.x <= r.right + 5 and o.path.endswith("scrlbars.256")]
    plain = [o.frame for o in sprites if not o.shadow]
    assert plain[0] == 0 and plain[-1] == 10 and set(plain[1:-1]) <= {7, 8} and plain.count(8) == 1       # left end, rail tiles, right end, the thumb last
    assert all(o.shadow == 4 for o in sprites if o.shadow)
    pg.event(Press(r.x + 1, r.y + 8))                                           # the held end region shows its pressed frame
    assert 3 in [o.frame for o in pg.scene().ops if hasattr(o, "frame") and o.path.endswith("scrlbars.256") and not o.shadow]
    pg.event(Release(r.x + 1, r.y + 8))
    pg.event(Press(r.right - 2, r.y + 8))
    assert 11 in [o.frame for o in pg.scene().ops if hasattr(o, "frame") and o.path.endswith("scrlbars.256") and not o.shadow]


def test_sound_sliders_are_live_and_saved_when_the_page_is_left():
    pg, rec = make("sound")
    drag_to(pg, "music", 25, release=False)
    assert pg.settings.music == 25 and rec.applied[-1]["music"] == 25 and rec.saved == []      # live, nothing written yet
    w = widget(pg, "music")
    r = pg.screen_rect(w)
    pg.event(Move(r.x + 2 + 24 + pg.usable(r) // 2, r.y + 8))
    pg.event(Release(r.x + 2 + 24 + pg.usable(r) // 2, r.y + 8))
    assert pg.settings.music == 50 and 100 not in rec.sounds                    # no test sound for the music slider
    drag_to(pg, "sfx", 90)
    assert pg.settings.sfx == 90 and rec.sounds[-1] == 100                      # `0x474`: the SFX test sample on the release
    pg.event(Key("escape"))                                                     # leaving does not revert the sliders (CONFIRMED) and writes the file
    assert pg.done and pg.settings.music == 50 and rec.saved[-1]["music"] == 50 and rec.saved[-1]["sfx"] == 90


def test_play_and_stop_toggle_the_music_and_buttons_click():
    pg, rec = make("sound")
    click(pg, centre(pg, "stop"))
    assert pg.settings.music_enabled is False and rec.playing == [None]
    click(pg, centre(pg, "play"))
    assert pg.settings.music_enabled is True and rec.playing == [None, 0] and rec.music == []
    assert rec.sounds.count(2) == 2                                             # every text-button press makes the dialog click


def list_pos(pg, row):
    f = pg.frame()
    return f.x + O.TRACKS[0] + 20, f.y + O.TRACKS[1] + 2 + row * 19 + 9


def test_the_track_list_selects_a_row_and_play_starts_it():
    pg, rec = make("sound")
    assert [t for t in pg.tracks.rows][-1] == "" and all(pg.tracks.rows[:5]) and pg.tracks.sel == 0        # the titles of tunes.txt; an unknown file has none
    pg.event(Press(*list_pos(pg, 2)))
    assert pg.tracks.sel == 2 and rec.playing == [] and pg.focus == "list"      # selecting does not play
    pg.event(Move(*list_pos(pg, 1)))
    assert pg.tracks.sel == 1                                                   # the held button selects under the pointer
    pg.event(Release(*list_pos(pg, 1)))
    pg.event(Move(*list_pos(pg, 3)))
    assert pg.tracks.sel == 1
    for _ in range(4):
        pg.event(Key("down"))
    assert pg.tracks.sel == 5 and pg.tracks.top > 0
    click(pg, centre(pg, "play"))
    assert rec.playing == [5]


def test_acknowledgements_are_stored_by_the_return_button_only():
    for leave, stored in ((Key("escape"), True), (Key("return"), False)):
        pg, rec = make("sound")
        click(pg, centre(pg, "acknowledgement"))
        assert pg.acknowledgement is False and pg.settings.acknowledgement is True
        pg.event(Move(0, 0))
        pg.event(leave)
        assert pg.done and pg.settings.acknowledgement is stored and rec.saved[-1]["acknowledgement"] is stored


def test_the_sound_page_without_music_disables_its_widgets():
    rec = Recorder()
    rec.playlist = []
    pg, _ = make("sound", rec=rec)
    for key in ("play", "stop", "music"):
        assert pg.at(*centre(pg, key)) is None
        click(pg, centre(pg, key))
    assert rec.playing == [] and rec.applied == [] and pg.at(*centre(pg, "sfx")) is not None


def test_sound_page_keyboard_focus():
    pg, rec = make("sound")
    assert pg.focus == "return"
    seen = []
    for _ in range(8):
        seen.append(pg.focus)
        pg.event(Key("tab"))
    assert seen == ["return", "acknowledgement", "list", "play", "stop", "music", "sfx", "speech"] and pg.focus == "return"
    pg.event(Key("up"))
    assert pg.focus == "play"
    pg.event(Key("return"))
    assert rec.playing == [0] and not pg.done                                   # Enter on the focused button presses it
    pg.event(Key("down"))
    pg.event(Key("right"))
    assert pg.focus == "speech"
    before = pg.settings.speech
    pg.event(Key("left"))
    assert pg.settings.speech == before - pg.step(widget(pg, "speech")) and pg.focus == "speech"


def test_options_persist_across_restarts(tmp_path, monkeypatch):
    monkeypatch.setenv(S.ENV, str(tmp_path / "settings.json"))
    rec = Recorder()
    rec.services.save_settings = lambda s: S.save(s)
    pg, _ = make("game", S.load(), rec)
    click(pg, centre(pg, "lighting"))
    click(pg, centre(pg, "day_night"))
    drag_to(pg, "game_speed", 0)
    click(pg, centre(pg, "ok"))
    sd, _ = make("sound", pg.settings, rec)
    drag_to(sd, "speech", 30)
    sd.event(Key("escape"))
    again = S.load()                                                            # a new process
    assert (again.lighting, again.day_night, again.game_speed, again.speech) == (False, False, 0, 30)
    pg2, _ = make("game", again)
    assert pg2.draft.game_speed == 0 and not pg2.draft.lighting and not pg2.draft.day_night
    sd2, _ = make("sound", again)
    assert sd2.value(widget(sd2, "speech")) == 30


def test_stored_options_reach_the_game():
    from engine.backend_pygame.window import game_options
    from engine.view import DrawOptions
    s = S.Settings(shadows=False, smoothing=False, animation=True, lighting=True, show_health=True, flying_damage=False)
    o = game_options(DrawOptions(), s)
    assert (o.shadows, o.smoothing, o.animate, o.lights, o.health_bars, o.flying_damage) == (False, False, True, True, True, False)
    assert game_options(DrawOptions(), S.Settings(animation=False)).lights is False


def test_checked_and_unchecked_boxes_look_different():
    from engine.backend_pygame import shell as backend
    pg, _ = make("game")
    p = backend.Painter(as_fs(GFS))
    on = backend.scene_screenshot(pg.scene(), (640, 480), p)
    pg.draft.smoothing = False
    off = backend.scene_screenshot(pg.scene(), (640, 480), p)
    r = pg.screen_rect(widget(pg, "smoothing"))
    assert (on[r.y:r.y + 24, r.x:r.x + 28] != off[r.y:r.y + 24, r.x:r.x + 28]).any()
    assert (on[:r.y] == off[:r.y]).all()                                        # nothing else changed


def test_every_widget_of_the_original_is_built():
    pg, _ = make("game")
    keys = {w.key for w in pg.widgets() if w.key}
    assert NOT_BUILT == () and {"game_speed", "shadows", "tips", "message_colours", "autocast_own", "autocast_allies", "autocast_neutral",
                                "formation", "retreat", "autocast_mode", "ok", "cancel"} <= keys
    assert sum(1 for w in pg.widgets() if w.kind == "radio") == 9           # three groups of three


def radio(pg, key, i):
    w = next(w for w in pg.widgets() if w.key == key and w.kind == "radio" and w.maximum == i)
    r = pg.screen_rect(w)
    return r.x + 30, r.y + r.h // 2


def test_party_options_start_at_the_registry_defaults_and_apply_on_ok():
    pg, rec = make("game")
    s = pg.settings
    assert (s.formation, s.retreat, s.autocasting, s.tips) == (1, 0, 0x19, True)       # Auto, Never, AutoCasting 0x19, Tips on
    assert pg.value(widget(pg, "autocast_own")) and not pg.value(widget(pg, "autocast_allies"))
    assert [pg.value(w) for w in pg.widgets() if w.key == "formation" and w.kind == "radio"] == [False, True, False]
    assert [pg.value(w) for w in pg.widgets() if w.key == "autocast_mode" and w.kind == "radio"] == [False, True, False]   # 0x19 has 0x10: Average
    click(pg, radio(pg, "formation", 2))
    click(pg, radio(pg, "retreat", 1))
    click(pg, radio(pg, "autocast_mode", 2))
    click(pg, centre(pg, "autocast_neutral"))
    click(pg, centre(pg, "tips"))
    assert (s.formation, s.retreat, s.autocasting, s.tips) == (1, 0, 0x19, True)         # a draft until OK
    click(pg, centre(pg, "ok"))
    assert (s.formation, s.retreat, s.autocasting, s.tips) == (2, 1, 0x3D, False)         # 8 | 0x30 | own | neutral
    assert rec.saved and rec.saved[-1]["autocasting"] == 0x3D


def test_radio_group_geometry_and_press_semantics():
    from engine.shell.options import RADIOB
    pg, _ = make("game")
    rows = [pg.screen_rect(next(w for w in pg.widgets() if w.key == "retreat" and w.kind == "radio" and w.maximum == i)) for i in range(3)]
    assert [r.h for r in rows] == [24] * 3 and rows[1].y - rows[0].y == 24 and rows[2].bottom - rows[0].y == 72   # `0x4d7e04`: pitch = frame 0 height
    f = pg.frame()
    assert (rows[0].x - f.x, rows[0].y - f.y, rows[0].w) == (0xD0, 0x120, 0xA8)                                     # the group rect (0xd0, 0x120)-(0x178, 0x168)
    r = rows[2]
    pg.event(Press(r.x + r.w - 2, r.y + 20))                      # the whole row hits; a press selects, no release needed (`0x4d806b`)
    assert pg.draft.retreat == 2
    pg.event(Release(r.x + r.w - 2, r.y + 20))
    assert pg.draft.retreat == 2
    on = [o.frame for o in pg.scene().ops if getattr(o, "path", "") == RADIOB and o.x == rows[2].x + 1 and o.y == rows[2].y]
    assert on == [1]


def test_ok_rebuilds_autocasting_with_the_base_bit():
    pg, _ = make("game")
    pg.draft.autocasting = 0x20                                   # only 0x20: the radio reads Maximum (init rule `0x442e8b`), OK stores 8 | 0x30
    click(pg, centre(pg, "ok"))
    assert pg.settings.autocasting == 0x38


def test_party_options_persist_and_are_clamped(tmp_path):
    p = str(tmp_path / "s.json")
    s = S.Settings(formation=2, retreat=1, autocasting=0x2D, tips=False)
    S.save(s, p)
    assert S.load(p) == s
    open(p, "w").write('{"formation": 9, "retreat": -3, "autocasting": 999, "tips": "no"}')
    t = S.load(p)
    assert (t.formation, t.retreat, t.autocasting, t.tips) == (2, 0, 0x3F, True)


# -- tooltips (shell.md 5.1): the box of the shared mouse manager over the options windows ---------------------------------------------------

class Lines:
    """A text table whose line i is `<name>:<i>`, so the tests see which line a widget asks for."""

    def __init__(self, name):
        self.name = name

    def line(self, i):
        return "%s:%x" % (self.name, i)


def tip_page(page, playlist=("a.wav", "b.wav"), pointer=None):
    rec = Recorder()
    rec.playlist = list(playlist)
    return OptionsPages({"dialogs": Lines("d"), "patch": Lines("p")}, (640, 480), S.Settings(), rec.services, page, pointer)


def tips_of(pg):
    return {w.key or w.text: pg.tooltip_text((pg.screen_rect(w).x + 2, pg.screen_rect(w).y + 2)) for w in pg.widgets()}


def test_tooltip_lines_of_the_sound_options():
    t = tips_of(tip_page("sound"))
    assert {k: v for k, v in t.items() if v} == {"return": "d:8", "acknowledgement": "d:a5", "play": "d:d", "stop": "d:f", "music": "d:13", "sfx": "d:14", "speech": "d:15"}
    pg = tip_page("sound")
    f, (x, y, w, h) = pg.frame(), O.TRACKS
    assert pg.tooltip_text((f.x + x, f.y + y)) == pg.tooltip_text((f.x + x + w - 1, f.y + y + h - 1)) == "d:b"
    assert pg.tooltip_text((f.x + x + w + 4, f.y + y + 4)) == ""                      # the list's scroll bar is a widget without a text
    t = tips_of(tip_page("sound", ()))                                                 # an empty playlist: the disabled widgets answer, with another line
    assert t["play"] == t["stop"] == t["music"] == "d:4b" and t["sfx"] == "d:14"


def test_tooltip_lines_of_the_game_options():
    pg = tip_page("game")
    assert {k: v for k, v in tips_of(pg).items() if v} == {"game_speed": "d:33", "formation": "d:3b", "retreat": "d:40", "autocast_mode": "d:ae"}
    assert {pg.tooltip_text((pg.screen_rect(w).x + 2, pg.screen_rect(w).y + 2)) for w in pg.widgets() if w.key == "retreat"} == {"d:40"}   # one widget, three rows
    assert widget(pg, "message_colours").text == "p:57"                                # `0x442227`: patch.txt, not dialogs.txt


def tip_op(pg):
    from engine.shell import Tooltip
    ops = pg.scene().ops
    assert not any(isinstance(o, Tooltip) for o in ops[:-1])
    return ops[-1] if isinstance(ops[-1], Tooltip) else None


def test_tooltip_timing_and_what_hides_it():
    pg = tip_page("sound")
    x, y = centre(pg, "sfx")
    pg.update(1000)                                               # no pointer yet
    pg.event(Move(x, y))
    pg.update(499)
    assert tip_op(pg) is None
    pg.update(1)
    tip = tip_op(pg)
    assert tip.lines == ("d:14",) and (tip.x, tip.bottom) == (x, y) and tip.bottom - tip.y == 19
    pg.event(Move(x + 1, y))
    assert tip_op(pg) is None
    for hide in (Press(x, y), Release(x, y), Key("tab")):         # `FUN_00427ea5`: the box goes, the clock does not restart
        pg.event(Move(x + 1, y))
        pg.event(Move(x, y))
        pg.update(500)
        assert tip_op(pg) is not None
        pg.event(hide)
        assert tip_op(pg) is None
        pg.update(5000)
        assert tip_op(pg) is None
        pg.event(Release(x, y))                                   # a held left button would keep the next box away
    pg.event(Move(x + 1, y))
    pg.update(500)
    pg.update(0x639C)
    assert tip_op(pg) is None


def test_tooltip_starts_from_the_pointer_at_the_opening_and_breaks_lines():
    pos = centre(tip_page("game"), "autocast_mode")
    pg = tip_page("game", pointer=pos)
    pg.d = lambda i: "one#two"
    pg.update(500)
    assert tip_op(pg).lines == ("one", "two")


def test_tooltip_texts_of_the_install():
    pg, _ = make("game")
    lines = pg.tooltip_text(centre(pg, "autocast_mode")).split("#")
    assert len(lines) == 4 and all(lines) and pg.tooltip_text(centre(pg, "ok")) == "" and pg.tooltip_text(centre(pg, "shadows")) == ""
    pg, _ = make("sound")
    assert all(pg.tooltip_text(centre(pg, k)) for k in ("return", "acknowledgement", "play", "stop", "music", "sfx", "speech"))
    assert TEXTS["tip_measure"]("Play") > 0 and TEXTS["tip_measure"].font is not None


def test_the_town_scene_drives_the_tooltip_clock():
    from types import SimpleNamespace
    from engine.shell.town import TownScene
    pg = tip_page("sound")
    pg.event(Move(*centre(pg, "sfx")))
    town = SimpleNamespace(dialog=None, options=pg, state=SimpleNamespace(advance=lambda dt: None), _sounds=lambda: None, tips_update=lambda dt: None)
    TownScene.update(town, 500)
    assert tip_op(pg) is not None


def test_run_options_shows_the_tooltip(monkeypatch):
    from engine.backend_pygame import optionsview
    from engine.shell import Tooltip
    pygame.init()
    screen = pygame.display.set_mode((640, 480))
    pos = centre(tip_page("game"), "game_speed")
    monkeypatch.setattr(pygame.mouse, "get_focused", lambda: True)
    monkeypatch.setattr(pygame.mouse, "get_pos", lambda: pos)
    monkeypatch.setattr(pygame.time, "Clock", lambda: type("C", (), {"tick": lambda self, fps: 100})())
    pygame.event.clear()
    seen, real = [], optionsview.render_scene

    def render(screen, scene, painter, clear):
        seen.append(isinstance(scene.ops[-1], Tooltip))
        real(screen, scene, painter, clear=clear)
        if len(seen) == 6:
            pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""))
    monkeypatch.setattr(optionsview, "render_scene", render)
    result, closed = optionsview.run_options("game", screen, screen.copy(), S.Settings(), Recorder().services, as_fs(GFS))
    assert (result, closed) == ("cancel", False) and seen[:6] == [False] * 4 + [True] * 2
