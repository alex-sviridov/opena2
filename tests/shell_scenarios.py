"""Shell scenes for the goldens (`golden.json["shell"]`) and the tests: a headless `Shell` driven by scripted events, one screenshot per screen.
Shared by `tools/update_golden.py` and `tests/test_engine_shell*.py`."""

import hashlib

import numpy as np

from allods2.common import as_fs
from engine.shell import Key, Move, Press, Release, Services, Shell



def hash_rgb(rgb):
    return hashlib.sha256(np.ascontiguousarray(rgb).tobytes()).hexdigest()


class Recorder:
    """The services of a headless run: every sound, playlist, log line and saved settings object is kept."""

    def __init__(self):
        self.sounds, self.music, self.lines, self.saved, self.starts, self.applied, self.playing = [], [], [], [], [], [], []
        self.playlist = ["music/b00.wav", "music/b03.wav", "music/b05.wav", "music/b10.wav", "music/b12.wav", "music/unknown.wav"]
        self.services = Services(sound=self.sounds.append, music=self.music.append, log=self.lines.append,
                                 save_settings=lambda s: self.saved.append(vars(s).copy()), apply_settings=lambda s: self.applied.append(vars(s).copy()), start_game=self.start_game,
                                 tracks=lambda: self.playlist, music_track=self.playing.append)

    def start_game(self, params):
        self.starts.append(params)
        return FakeGame()


class FakeGame:
    world = None

    def run(self):
        return "menu"


def make_shell(install, size=(640, 480), settings=None, rec=None):
    rec = rec or Recorder()
    return Shell(as_fs(install), size, settings, rec.services), rec


def button_centre(shell, n):
    """A screen point inside main-menu button `n` (the middle pixel of its hit-mask region)."""
    menu = shell.screens["menu"]
    menu._load()
    ys, xs = np.where(menu.mask == 0x80 + 0x10 * n)
    ox, oy = menu.origin
    return ox + int(np.median(xs)), oy + int(np.median(ys))


def click(shell, pos):
    shell.handle(Move(*pos))
    shell.handle(Press(*pos))
    shell.handle(Release(*pos))


def mask_centre(shell, mask, value):
    ys, xs = np.where(mask == value)
    ox, oy = shell.current.origin
    return ox + int(np.median(xs)), oy + int(np.median(ys))


def to_menu(shell):
    shell.start()
    shell.update(16)
    assert shell.name == "menu"


def shell_golden(install):
    """{name: sha256} of the shell's screens at 640x480 (and the menu at 800x600): every picture the shell shows without a game."""
    from engine.backend_pygame import shell as backend
    out = {}
    sh, rec = make_shell(install)
    art = backend.Painter(sh.fs)
    shot = lambda name: out.__setitem__(name, hash_rgb(backend.screenshot(sh, art)))
    sh.start()
    shot("startup")
    sh.update(16)
    shot("menu")
    sh.handle(Move(*button_centre(sh, 0)))
    shot("menu_hover_new")
    sh.handle(Press(*button_centre(sh, 0)))
    shot("menu_held_new")
    sh.handle(Move(*button_centre(sh, 4)))
    sh.handle(Release(*button_centre(sh, 4)))
    shot("menu_disabled_load")
    sh.handle(Move(*button_centre(sh, 7)))
    shot("menu_hover_exit")
    sh.go("newgame")
    shot("newgame")
    mask = sh.current.mask
    sh.handle(Move(*mask_centre(sh, mask, 100)))
    shot("newgame_hero_hover")
    click(sh, mask_centre(sh, mask, 100))
    click(sh, mask_centre(sh, mask, 60))
    shot("newgame_hero_hard")
    sh.handle(Move(*mask_centre(sh, mask, 180)))
    shot("newgame_ok_hover")
    sh.go("chargen", difficulty=2, hero=0, hero_code=0, name="Aldor")
    shot("chargen")
    for who, i in (("minus", 0), ("plus", 3), ("minus", 1)):
        click(sh, chargen_centre(sh, who, i))
    sh.handle(Move(*chargen_centre(sh, "plus", 2)))
    shot("chargen_changed")
    sh.go("newgame")
    sh.go("chargen", difficulty=2, hero=3, hero_code=0x40, name="Gildarius")
    sh.handle(Move(*chargen_centre(sh, "class", 2)))
    click(sh, chargen_centre(sh, "class", 2))
    shot("chargen_mage_air")
    sh.go("newgame")
    sh.go("menu")
    from engine.audio.settings import Settings
    from engine.shell.options import OptionsPages, load_texts
    texts = load_texts(sh.fs)
    pages = OptionsPages(texts, sh.size, Settings(), rec.services, "game")
    shotp = lambda name: out.__setitem__(name, hash_rgb(backend.scene_screenshot(pages.scene(), sh.size, art)))
    shotp("options_game")
    pages.draft.smoothing, pages.draft.game_speed = False, 7
    pages.event(Move(*opt_centre(pages, "lighting")))
    shotp("options_game_hover")
    pages.event(Move(*opt_centre(pages, "autocast_mode")))
    pages.update(500)
    shotp("options_game_tooltip")
    pages = OptionsPages(texts, sh.size, Settings(), rec.services, "sound")
    shotp("options_sound")
    pages.event(Move(*opt_centre(pages, "play")))
    pages.tracks.sel, pages.tracks.top = 3, 1
    shotp("options_sound_play_hover")
    rec.playlist = []
    pages = OptionsPages(texts, sh.size, Settings(), rec.services, "sound")
    shotp("options_sound_no_music")
    out.update(saveload_golden(install, backend, art))
    sh.go("hall")
    shot("hall")
    sh.handle(Move(0x230 + 22, 0x1A0 + 16))
    shot("hall_ok_hover")
    sh.go("menu")
    sh2, _ = make_shell(install, (800, 600))
    sh2.start()
    sh2.update(16)
    sh2.handle(Move(*button_centre(sh2, 3)))
    out["menu_800_hover_credits"] = hash_rgb(backend.screenshot(sh2, art))
    return out


def chargen_centre(shell, kind, i):
    """A screen point on the character generator's stat button (`plus` / `minus`, row i) or on class column i."""
    from engine.shell import chargen as cg
    ox, oy = shell.current.origin
    if kind == "class":
        return ox + cg.MASK[shell.current.kind][i][1] + 20, oy + cg.MASK[shell.current.kind][i][2] + 12
    x = cg.PLUS_X if kind == "plus" else cg.MINUS_X
    return ox + x + 10, oy + cg.ROW_Y + 32 * i + 10


def opt_centre(pages, key):
    """Centre of the options widget with settings field / action `key` on the page shown."""
    w = next(w for w in pages.widgets() if w.key == key)
    r = pages.screen_rect(w)
    return r.x + r.w // 2, r.y + r.h // 2


def fake_save(path, description, mtime):
    """A file the Save / Load lists accept: the magic, the description offset 8, the 0x100 description bytes (not a loadable save)."""
    import os
    import struct
    with open(path, "wb") as f:
        f.write(struct.pack("<II", 0x26677342, 8) + description.encode("cp1251").ljust(0x100, b"\0"))
    os.utime(path, (mtime, mtime))


def saveload_golden(install, backend, art):
    """The three L10d windows (docs/engine/save-ui.md): Save with a row picked and text typed, Load over the main menu (the auto-save row first), the delete confirmation.  The dates are
    drawn in UTC (the folder's file times are fixed)."""
    import os
    import tempfile
    import time
    from engine.saveslots import SaveSlots
    from engine.shell import saveload as SL
    from engine.shell.scene import Scene
    out = {}
    old = os.environ.get("TZ")
    os.environ["TZ"] = "UTC"
    time.tzset()
    try:
        with tempfile.TemporaryDirectory() as d:
            fake_save(os.path.join(d, "game0000.sav"), "Before the big fight", 1000000000)
            fake_save(os.path.join(d, "game0001.sav"), "Town of Umoir", 1100000000)
            fake_save(os.path.join(d, "game9999.sav"), "Restart last mission", 1200000000)
            sh, _ = make_shell(install)
            sh.slots = SaveSlots(d)
            shot = lambda name, scene: out.__setitem__(name, hash_rgb(backend.scene_screenshot(scene, sh.size, art)))
            save = SL.SaveDialog(sh, sh.slots)
            shot("save_dialog", Scene(save.ops()))
            save.event(Key("down"))
            for ch in " 2":
                save.event(Key(ch, False, ch))
            shot("save_dialog_typed", Scene(save.ops()))
            sh.start("menu")
            sh.go("load")
            shot("load_dialog", sh.scene())
            ld = sh.current.dialog
            ld.start_delete()
            shot("delete_confirm", sh.scene())
    finally:
        if old is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = old
        time.tzset()
    return out


def map_walk(sh, loc=None, limit=300):
    """On the world map: click the flag of `loc` (the pointer at its point; None = just wait: the intro walks by itself), then run 100 ms draws until the shell
    leaves the screen.  Returns the number of draws."""
    cur = sh.current
    assert cur.name == "locations"
    if loc is not None:
        x, y = sh.worldmap().point(loc)
        ox, oy = cur.origin
        for ev in (Move(ox + x, oy + y), Press(ox + x, oy + y), Release(ox + x, oy + y)):
            sh.handle(ev)
    for n in range(limit):
        if sh.name != "locations":
            return n
        sh.update(100)
    raise AssertionError("the walk did not end: %s" % sh.history)


def click_region(sh, region):
    """On the town scene: move to a point of the hit-mask `region` (1 shop, 2 inn, 8 leave; the stand-in rectangles without an install) and press / release there."""
    cur = sh.current
    assert cur.name == "town"
    x, y = cur.point_of(region)
    for ev in (Move(x, y), Press(x, y), Release(x, y)):
        sh.handle(ev)


def visit_town_as_player(sh, hire=(), shop=False):
    """The player after a mission: on the world map walk to the first available town, open the inn, talk to every NPC (reading every page with Enter), hire the mercenaries
    numbered in `hire`, leave through Exit and the scene's leave region.  Returns the person words clicked."""
    from engine.sim import campaign as C
    cur = sh.current
    assert cur.name == "locations"
    town = next(loc for loc in sh.campaign.camp.available if loc[0] == C.TOWN)
    map_walk(sh, town)
    return visit_current_town(sh, hire, shop)


def visit_current_town(sh, hire=(), shop=False):
    """`visit_town_as_player` from the town scene on (also the scene of a loaded game)."""
    assert sh.name == "town"
    click_region(sh, 2)
    inn = sh.current
    assert inn.name == "inn"

    def close_dialogue():
        for _ in range(60):
            if inn.dialogue is None:
                return
            sh.handle(Key("return"))
        raise AssertionError("the dialogue does not end")

    st = inn.state
    clicked = []
    for i in range(st.mercs, st.count):
        click(sh, inn.point_of("figure", i))
        clicked.append(st.persons[i].a)
        close_dialogue()
    for i in range(st.mercs):
        if st.persons[i].a in hire:
            click(sh, inn.point_of("figure", i))
            close_dialogue()
    click(sh, inn.point_of("button", 2))
    assert sh.name == "town"
    if shop:                                                              # open the shop window and close it with ESC (the trade itself: test_engine_shop)
        click_region(sh, 1)
        assert sh.name == "shop"
        sh.handle(Key("escape"))
        assert sh.name == "town" and sh.town_core().mask == 0
    click_region(sh, 8)
    assert sh.name == "locations"
    return clicked
