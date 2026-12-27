"""The shell's window and loop (docs/engine/shell.md 5): pygame events -> `engine.shell` events, the screen's `Scene` painted with the game's
bitmaps, fonts and cursor, the music / sound services on the audio backend, and the in-game screen's loop handed to `window.run`.

`render_scene(surface, scene, art, ...)` paints one scene (also used headless by the goldens: `screenshot`)."""

import argparse
import logging
import sys

import pygame

from engine.audio import settings as settings_mod
from engine.shell import Services, Shell
from engine.ui import CursorState

from .cursor import CursorSprites, draw_cursor, hide_os_cursor
from .shellkit import KEY_NAMES, Painter, key_event, render_scene, to_shell_event  # noqa: F401
from .window import ensure_display

log = logging.getLogger("allods2.shell")


def screenshot(shell, painter=None, cursor=None, mouse=None):
    """The (h, w, 3) pixels of the shell's current screen, headless: what the window would show (the cursor only when `cursor` sprites and a `mouse` are given)."""
    return scene_screenshot(shell.scene(), shell.size, painter or Painter(shell.fs), cursor, mouse)


def scene_screenshot(scene, size, painter, cursor=None, mouse=None):
    """The (h, w, 3) pixels of `scene` on a black screen of `size` (the options pages use it too)."""
    from .render import surface_rgb
    surf = ensure_display(*size)
    render_scene(surf, scene, painter)
    if scene.cursor and cursor is not None and mouse is not None:
        draw_cursor(surf, cursor, CursorState.DEFAULT, mouse, 0)
    return surface_rgb(surf)


def make_services(a, audio, settings, parser_args=None):
    """The shell's services on the audio device (or none) and the settings file."""
    def sound(path):
        if audio is not None:
            audio.ui(path)

    def loop(path):
        if audio is not None:
            audio.loop(path)

    def stop(path):
        if audio is not None:
            audio.stop(path)

    def speech(path):
        if audio is not None:
            audio.speech(path)

    def music(name):
        if audio is not None:
            audio.set_playlist(name)

    def tracks():
        return audio.tracks() if audio is not None else ()

    def music_track(index):
        if audio is not None:
            audio.music_track(index)

    def apply(s):
        if audio is not None:
            audio.apply_settings(s.override(mute=True if getattr(a, "mute", False) else None))

    def save(s):
        settings_mod.save(s)
        apply(s)
    def pcm(samples, rate=22050):
        if audio is not None and hasattr(audio, "pcm"):
            audio.pcm(samples, rate)

    def pcm_stop():
        if audio is not None and hasattr(audio, "pcm_stop"):
            audio.pcm_stop()

    def pcm_pos():
        return audio.pcm_pos() if audio is not None and hasattr(audio, "pcm_pos") else None

    def focused():
        return pygame.display.get_driver() in ("dummy", "offscreen") or pygame.key.get_focused()        # a headless driver never has the focus
    return Services(sound=sound, stop=stop, loop=loop, speech=speech, music=music, tracks=tracks, music_track=music_track, log=log.info, apply_settings=apply, save_settings=save, pcm=pcm, pcm_stop=pcm_stop, pcm_pos=pcm_pos, focused=focused)


class ShellGame:
    """What the game screen runs: a `PlaySession` with a World, played to its end."""

    def __init__(self, play, audio):
        self.play, self.audio, self.world = play, audio, play.world

    @property
    def load_file(self):
        return self.play.load_file

    @property
    def load_result(self):
        return self.play.load_result

    def run(self):
        play = self.play
        try:
            play.run()
        except KeyboardInterrupt as e:
            play.crash(e)
            return "quit"
        except Exception as e:                      # noqa: BLE001  a crashed mission goes back to the menu; the session files keep the traceback
            play.crash(e)
            return "menu"
        finally:
            play.finish()
            if self.audio is not None:
                self.audio.end_mission()
        if play.exit in (None, "windows"):
            return "quit"
        return play.exit if play.exit in ("victory", "defeat", "load") else "menu"


def run(a, parser, PlaySession, make_audio, audio_settings):
    """`python -m engine`: the shell loop."""
    from allods2.assets import AssetCache
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    from engine.ui import Layout
    try:
        Layout.for_size(*a.size)
    except ValueError as e:
        parser.error(str(e))
    assets = AssetCache(a.install)
    stored = settings_mod.load()
    audio = make_audio(a, assets)
    screen = ensure_display(*a.size)
    pygame.display.set_caption("Allods 2")
    hide_os_cursor()
    services = make_services(a, audio, stored)
    services.video = not getattr(a, "no_video", False)       # m1: the Smacker videos play (cutscenes.md)

    def start_game(params):
        ns = argparse.Namespace(**vars(a))
        camp = params.get("campaign")
        loaded = params.get("loaded")
        ns.file_shell = shell
        if loaded is not None:                              # a resumed mission (`FUN_0048c8a3(1)`, L10e-B): the loaded world, no start, no auto-save
            ns.map, ns.difficulty, ns.seed = loaded.mission, loaded.world.difficulty, loaded.world.seed
            ns.hero_name = a.hero_name
            ns.prebuilt = (loaded.world, loaded.assets)
            ns.resumed = True                               # the session keeps the world as it is (`start.sav`): a replay of a resumed mission starts from it
            ns.loaded_view = (loaded.client_state.view_x, loaded.client_state.view_y)
        elif camp is not None:                                # a campaign mission: the carried party, the campaign's variables (campaign.md)
            ns.map, ns.difficulty, ns.seed = str(params["mission"]), camp.difficulty, camp.seed
            ns.hero_name = camp.roster[0].spec.name if camp.roster and camp.roster[0].spec and camp.roster[0].spec.name else a.hero_name
            ns.campaign_snapshot = camp.snapshot()                  # before the mission starts: the session files can replay it
            ns.prebuilt = camp.start_mission(params["mission"])
        else:
            ns.map, ns.difficulty = params["map"], params["difficulty"]
            ns.hero_name = params.get("name") or a.hero_name
        ns.knowledge = camp.knowledge_view() if camp is not None else None      # the kill counts per unit type outlive the mission (ui-layout 11.1)
        ns.speed, ns.settings = a.speed, stored             # None = the settings file's game speed
        play = PlaySession(ns, parser, assets, audio, in_shell=True)
        play.option_services = services
        log.info("new game: map %s, difficulty %s, hero %s (%s)", ns.map, ns.difficulty, params.get("hero"), ns.hero_name)
        return ShellGame(play.start(), audio)
    services.start_game = start_game
    from engine.saveslots import SaveSlots
    from engine import famehall
    shell = Shell(assets.fs, a.size, stored, services, slots=SaveSlots(settings_mod.saves_path(stored)), hall_file=famehall.path(settings_mod.path()))
    painter, cursors = Painter(assets.fs), CursorSprites(assets.fs)
    clock = pygame.time.Clock()
    shell.start("startup" if a.start == "startup" else "menu")
    while not shell.done:
        dt = clock.tick(60)
        for ev in pygame.event.get():
            if audio is not None and audio.handle_event(ev):
                continue
            if ev.type == pygame.QUIT:
                shell.close_window()
                break
            se = to_shell_event(ev)
            if se is not None:
                shell.handle(se)
        if shell.done:
            break
        shell.update(dt)
        cur = shell.current
        if cur.driven:
            result = cur.run()
            shell.held.clear()                          # the clicks inside went to its own loop, the shell saw no release
            shell.apply(result)
            continue
        mouse = pygame.mouse.get_pos() if pygame.mouse.get_focused() else None
        render_scene(screen, shell.scene(), painter)
        if shell.scene().cursor:
            draw_cursor(screen, cursors, CursorState.DEFAULT, mouse, pygame.time.get_ticks())
        pygame.display.flip()
    shell.shutdown()                                    # `famehall.dat` at exit, settings side (`FUN_004a90c9`)
    if audio is not None:
        audio.close()
    pygame.quit()
    return 0
