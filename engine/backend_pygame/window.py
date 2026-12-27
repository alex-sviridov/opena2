"""Window and the main loop: the original interface around the map, selection, cursors."""

import dataclasses
import gc
import warnings

import pygame

from allods2.common import as_fs

from engine.sim import DEFAULT_SPEED, CommandQueue, SetAutoCast, SetFormation, SetRetreatMode, Simulation, TickClock, tick_period_ms
from engine.sim import ai as ai_mod
from engine.sim import spells as spell_mod
from engine.ui import (CursorInput, CursorState, DebugFlags, Layout, MainText, MinimapPanel, OrderInput, ScrollInput,
                       SelectionInput, bar, choose_cursor, choose_minimap_cursor, drain_no_way, level_up_messages, target_cell)
from engine.ui.book import button_text as book_button_text, draw_views
from engine.ui.pack import KIND_SLOT, button_text as pack_button_text, doll_tip
from engine.ui.info import SPELL_NAMES, is_hero, is_hostile, panel_tip
from engine.ui.selection import band_lines, drag_nonempty
from engine.ui.widgets import info_button_rect
from engine.ui.spellbook import auto_slot_mask, scroll_index, selection_item_mask, selection_slot_mask
from engine.ui.tooltip import TooltipTimer, bar_text, hides as tooltip_hides
from engine.ui.orders import FORMATION_MS, FORMATION_TEXT, HEALTH_TEXT, castable_spell, minimap_move_cell
from engine.view import DrawOptions, Projection, build_draw_list, build_terrain_items
from engine.view.damage import FloatingDamage, unit_anchor
from engine.world import Damage, Died, LevelUp, Loot, Removed
from engine.view import fog as fog_view
from engine.view.pick import pick_at

from .cursor import CursorSprites, draw_cursor, hide_os_cursor
from .interface import Interface, InterfaceArt, info_picture_fn, make_game_ui, message_line, selection_state
from .render import Caches, player_ramp
from .text import measure as text_measure
from .sprites import SpriteCache
from .surfaces import SurfaceCache

DEBUG_KEYS = {pygame.K_F1: "passability", pygame.K_F2: "markers", pygame.K_F3: "depth"}
DEBUG_SHIFT_KEYS = {pygame.K_F4: "paths", pygame.K_F5: "ai"}       # F4-F12 are the exe's spell shortcuts (research 1.4): the overlays moved to Shift+F4 / Shift+F5
FKEY_NUMBERS = {getattr(pygame, "K_F%d" % n): n for n in range(4, 13)}
SMOOTHING_TEXT = 0x6A                                                # main.txt 0x6a + state: "Smoothing is Off" / "On" (Ctrl+O, DAT_00622768)
OPTION_KEYS = {pygame.K_w: "w", pygame.K_n: "n", pygame.K_c: "c", pygame.K_u: "u"}     # Ctrl+W retreat, N day/night, C colours, U auto-cast (messages.OptionToggles)
FLYING_TEXT = 0x66                                                   # main.txt 0x66 + state: "Flying damage is Off" / "On"
ORDER_KEYS = {pygame.K_m: "m", pygame.K_a: "a", pygame.K_d: "d", pygame.K_s: "s", pygame.K_t: "t", pygame.K_g: "g", pygame.K_r: "r", pygame.K_l: "l", pygame.K_c: "c", pygame.K_p: "p"}
BOOK_KEYS = {pygame.K_b, pygame.K_q, pygame.K_SPACE, pygame.K_i, pygame.K_BACKQUOTE}     # message 0x40f (B, Q) / 0x40e (I, backquote) / both (Space): the spell book and the backpack (`0x40cd29`, `0x40ccb6`, `0x40cd6e`)
CHAT_KEYS = {pygame.K_BACKSPACE: "backspace", pygame.K_UP: "up"}       # the edit line's extra keys (engine.ui.chat)
EDIT_KEYS = {pygame.K_BACKSPACE: "backspace", pygame.K_DELETE: "delete", pygame.K_LEFT: "left", pygame.K_RIGHT: "right", pygame.K_HOME: "home", pygame.K_END: "end"}     # the field of the amount dialog
NAMED_KEYS = {pygame.K_ESCAPE: "escape", pygame.K_PAUSE: "pause", pygame.K_TAB: "tab", pygame.K_RETURN: "return", pygame.K_KP_ENTER: "return"}
KEYS = {pygame.K_LEFT: "left", pygame.K_RIGHT: "right", pygame.K_UP: "up", pygame.K_DOWN: "down"}
PLAYER_ID = 1       # single player: the human is record 1 (map.md part 5)


class TapQueue(CommandQueue):
    """The command queue that also remembers what was put since the audio last looked (`tap`; None = nobody listens): the order / select voices of
    docs/engine/audio.md 2.3 follow the commands the player issues."""

    tap = None

    def put(self, cmd):
        super().put(cmd)
        if self.tap is not None:
            self.tap.append(cmd)


def ensure_display(w, h):
    """pygame display of size (w, h); created once (needed for convert_alpha)."""
    if not pygame.get_init():
        pygame.init()
    s = pygame.display.get_surface()
    if s is None or s.get_size() != (w, h):
        s = pygame.display.set_mode((w, h))
    return s


def confine_pointer(rect):
    """`ClipCursor`: the OS pointer of the display window stays inside `rect` (None: free).  The loop clamps the positions too, so a pygame without `mouse_rect` loses
    only the stop of the real pointer."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)         # the only way to the window of `display.set_mode`
            win = pygame.Window.from_display_module()
        win.mouse_rect = None if rect is None else (rect.x, rect.y, rect.w, rect.h)
    except (AttributeError, pygame.error):
        pass


def hostile_to(world, viewer):
    """`entity -> bool`: the viewer is at war with the owner of the unit or structure (bit 0 of the viewer's own word, `FUN_0041e830` at `0x4183cc`, CONFIRMED)."""
    def fn(e):
        o = world.units.get(e) or world.objects.get(e)
        return o is not None and is_hostile(world, viewer, o)
    return fn


def modifiers():
    """(ctrl, alt, shift) from the keyboard state (globals 0x6227d8 / 0x6227e0 / 0x6227dc)."""
    m = pygame.key.get_mods()
    return bool(m & pygame.KMOD_CTRL), bool(m & pygame.KMOD_ALT), bool(m & pygame.KMOD_SHIFT)


def hover_flags(world, entity, assets=None):
    """(is_structure, usable) of a hovered entity: units and flyers are 1 / 2 in `FUN_004180c6`; a structure is 0x20, plus 0x800 when its
    structures.reg record has `Usable` (`+0x8c`; needs `assets`, else not usable).  Unit ids win a collision (none on the shipped maps)."""
    if entity is None or entity in world.units:
        return False, False
    ent = world.objects.get(entity)
    if ent is None or ent.kind == "object":
        return False, False
    aset = assets.structure_set(ent.type_id) if assets is not None and ent.kind == "structure" else None
    return True, bool(aset is not None and aset.rec.get("Usable"))


def cursor_input(world, camera, layout, picks, mouse, player_id=PLAYER_ID, projection=None, pending=0,
                 mods=(False, False, False), drag_from=None, assets=None, book_slot=-1):
    """The `CursorInput` of this frame (docs/engine/ui-layout.md section 6).  `picks`: `DrawList.hover_picks` (units and structures); the item
    flag 0x40 and the fogged flag 0x400 come from the four tiles of the cell under the pointer (`FUN_004180c6`)."""
    in_view = mouse is not None and layout.viewport.contains(*mouse)
    hover = pick_at(picks, *mouse) if in_view else None
    sel = world.players[player_id].selection
    item_cell = fogged = False
    if in_view:
        cell = (projection or Projection(world.heights)).hover_cell(camera.ix + mouse[0], camera.iy + mouse[1])
        if cell is not None:
            seen = fog_view.cell_visible(world, *cell)
            item_cell = seen and bool(world.items_at(*cell))
            fogged = not seen
    structure, usable = hover_flags(world, hover, assets)
    return CursorInput(mouse, layout.screen.w, layout.screen.h, in_view, hover is not None and not structure,
                       hover is not None and hostile_to(world, player_id)(hover), item_cell,
                       selection_state(world, player_id), len(sel),
                       len(sel) == 1 and world.units[sel[0]].human,
                       hover_structure=structure, hover_enterable=usable, hover_fogged=fogged,
                       hover_is_selected=hover is not None and len(sel) == 1 and hover == sel[0],
                       ctrl=mods[0], alt=mods[1], shift=mods[2], pending=pending, book_slot=book_slot,
                       dragging=drag_nonempty(drag_from, mouse))


def click_target(world, camera, layout, picks, pos, projection):
    """(cell, hover) for a click at `pos` (R 1.7): column `(mx >> 5) + camera cell`, relief-aware row of
    `Projection.hover_cell`; None when the pointer is outside the view or no row matches.  No fog or
    passability test.  `hover` is the entity id under the pointer or None (an attack order needs the id)."""
    if not layout.viewport.contains(*pos):
        return None, None
    cell = projection.hover_cell(camera.ix + pos[0], camera.iy + pos[1])
    cell = None if cell is None else (target_cell(pos[0], camera.ix >> 5, cell[1]))
    return cell, pick_at(picks, *pos)


def feed_fight_log(world, floats, assets, player_id, options, debug, now_ms):
    """Drain `world.fight_log`: floating numbers for blows that took HP (message 0x73 with the option on), console lines for
    `--debug combat`."""
    log, world.fight_log[:] = list(world.fight_log), []
    for e in log:
        if isinstance(e, Damage):
            if debug.combat:
                print("tick %d: %#x -> %#x %s roll %+d damage %d hp %d" % (e.tick, e.attacker, e.target, "hit " if e.hit else "miss",
                                                                          e.roll, e.amount, e.hp))
            v = world.find_unit(e.target)
            if e.amount > 0 and options.flying_damage and v is not None:
                aset = assets.unit_set(v.type_id)
                p = world.players.get(v.owner)
                floats.add(v.id, e.amount, p.colour if p else 0, v.owner != player_id, aset.t.TileSize if aset else 1, now_ms, e.tick)
        elif isinstance(e, Died) and debug.combat:
            print("tick %d: %#x died (killed by %#x)" % (e.tick, e.unit, e.by))
        elif debug.combat and isinstance(e, Removed):
            print("tick %d: %#x removed" % (e.tick, e.unit))
        elif debug.combat and isinstance(e, LevelUp):
            print("tick %d: %#x skill %d -> %d" % (e.tick, e.unit, e.school, e.skill))
        elif debug.combat and isinstance(e, Loot):
            print("tick %d: %#x dropped gold %d, %d items at (%d, %d)" % (e.tick, e.unit, e.gold, len(e.codes), e.x, e.y))


def floating_entries(world, floats, camera, assets, fs, now_ms):
    """[(text, ramp, x, y)] of the live numbers, in view pixels."""
    out = []
    for n in floats.visible(now_ms):
        u = world.find_unit(n.unit)
        if u is not None and not fog_view.unit_visible(world, u):       # `FUN_0045c6cd`: the number is kept (until 1000 ms) but not drawn while unit `+0x7c` != 0
            continue
        anchor = unit_anchor(world, camera, assets, u) if u is not None else None
        if anchor is not None:
            out.append((str(n.value), player_ramp(n.colour, fs), anchor[0] + n.x, anchor[1] + n.y))
    return out


def minimap_order_target(projection, camera, layout, panel, pos):
    """Cell of a minimap move order (R 1.6, CONFIRMED `FUN_00418bc3`): the minimap column, but the row is the main
    view's relief row finder applied to the mouse position over the right panel, plus the camera's top cell."""
    cell_x = panel.order_cell(*pos)[0]
    vp = layout.viewport
    row = projection.exe_row(camera.ix >> 5, camera.iy >> 5, vp.w >> 5, vp.h >> 5, *pos)
    return minimap_move_cell(cell_x, vp.h // 32 + 4 if row is None else row, camera.iy >> 5)


def ai_overlay(world, debug, selection):
    """{unit id: `ai.overlay`} for the selected monsters while the `ai` debug flag is on (Shift+F5), else None."""
    if not debug.ai or not world.ai_on:
        return None
    return {uid: ai_mod.overlay(world, world.units[uid]) for uid in selection if uid in world.units}


def spells_txt_lines(fs):
    """The lines of main/text/spells.txt (`FUN_00474733`: `Name (Type)#Description` per slot), None without the file."""
    try:
        return MainText.load(as_fs(fs), "main/text/spells.txt").lines
    except (OSError, KeyError, FileNotFoundError):
        return None


def hover_text(ui, ordering, world, selection, sel_state, cast_enabled, pos, spell_lines, hover=None, spell_names=None):
    """The tooltip text under `pos`: the open spell book's slot, the info panel's buttons, doll item or statistics row (`hover` = the object under the mouse,
    `spell_names` = `main/text/spell.txt`), else the command bar's cell."""
    if ui.frozen:
        return ui.modal_tip(pos)
    if ui.pack.carried is not None:
        return ""                                       # `FUN_004ae232`, `FUN_004a3f0b`, `FUN_004ad61c`: no tooltip while an item is carried
    if ui.pack.contains(pos):
        return ui.pack.tooltip_text(pos, world, ui.main)
    if ui.book.contains(pos):
        return ui.book.tooltip_text(pos, world, selection, ordering.mask_fn() if sel_state == "own" else 0, spell_lines, ui.main.lines)
    if info_button_rect(ui.layout, "book").contains(*pos):
        return book_button_text(ui.book.open, ui.main)
    if info_button_rect(ui.layout, "pack").contains(*pos):
        return pack_button_text(ui.pack.open, ui.main)
    if info_button_rect(ui.layout, "mode").contains(*pos) and not ui.layout.text_in_extra:
        return ui.main.line(0xC if ui.shown_mode == "text" else 0xD)       # `FUN_004ae232`: main 0xc "Switch to Picture" in the text mode, 0xd "Switch to Stats"
    if info_button_rect(ui.layout, "menu").contains(*pos):
        return ui.main.line(0xE)
    slot = ui.doll_slot_at(pos)
    if slot >= 0:
        return doll_tip(world, ui, slot)
    row = panel_tip(ui, world, hover, pos, spell_names) if spell_names is not None else ""
    if row:
        return row
    return bar_text(ui.layout, pos, sel_state, cast_enabled, ui.main)


def key_name(ev):
    """The `engine.ui` key name of a KEYDOWN event: 'escape', 'pause', 'tab', 'return', or the lower-case letter."""
    return NAMED_KEYS.get(ev.key) or KEYS.get(ev.key) in ("up", "down") and KEYS[ev.key] or (chr(ev.key) if 32 <= ev.key < 127 else "")


def game_options(opts, s):
    """`DrawOptions` with the stored game options (docs/engine/shell.md 5): shadows, smoothing, object animations, lighting (animation off forces it off,
    `0x442fb7`), health bars and flying damage numbers."""
    return dataclasses.replace(opts, shadows=s.shadows, smoothing=s.smoothing, animate=s.animation, lights=s.lighting and s.animation,
                               health_bars=s.show_health, flying_damage=s.flying_damage)


def adopt_options(s, ui, ordering):
    """The stored options whose live copy the Ctrl keys flip (formation, retreat, auto-cast, day / night, message colours) into the game's state."""
    t = ui.toggles
    ordering.formation, t.retreat, t.autocast, t.day_night, t.colours = s.formation, s.retreat, s.autocasting, s.day_night, int(s.message_colours)
    ui.messages.alternative = bool(t.colours)
    ui.tips_on = s.tips


def store_options(s, options, ui, ordering):
    """The reverse: what the Ctrl keys and the check box of a tips window changed goes back to the settings.  In the exe both are one variable (the registry writer `0x441372` takes the globals
    `0x622768` / `0x622770` / `0x622818` / `0x62277c` and the client fields `+0xab0`-`+0xabc` the keys write, CONFIRMED), so the options window shows
    the keys' state and the exit saves it.  True when something changed."""
    t = ui.toggles
    new = dict(formation=ordering.formation, retreat=t.retreat, autocasting=t.autocast, day_night=bool(t.day_night), message_colours=bool(t.colours), tips=ui.tips_on,
               smoothing=options.smoothing, show_health=options.health_bars, flying_damage=options.flying_damage)
    changed = any(getattr(s, k) != v for k, v in new.items())
    s.__dict__.update(new)
    return changed


def party_option_commands(player_id, s, formation, retreat, autocast, always=False):
    """The party options as messages `0x46` sub 1 / 2 / 3 (`FUN_0041a4ef`, `0x41a617`, `0x41a5b9`, in the exe's order). The game start sends all three
    unconditionally (`FUN_0048c8a3` `0x48cb3e`-`0x48cb7a`, CONFIRMED: `always=True`; the retreat message also rewrites the wimpy / withdraw HP of monsters the
    player already owns); after Game Options OK only the values that differ from what the game has now go out (an equal value sends nothing)."""
    out = []
    if always or s.retreat != retreat:
        out.append(SetRetreatMode(player_id, s.retreat))
    if always or s.formation != formation:
        out.append(SetFormation(player_id, s.formation))
    if always or s.autocasting != autocast:
        out.append(SetAutoCast(player_id, s.autocasting))
    return out


def run(world, terrain_view, camera, layout=None, speed=DEFAULT_SPEED, title="Allods 2", max_frames=None,
        assets=None, options=None, debug=None, minimap=None, player_id=PLAYER_ID, commands=(), ai=True,
        trace=False, hero_name="Hero", mission_id=None, frame_hook=None, sim_hook=None, audio=None, music_zones=(), in_shell=False,
        settings=None, option_services=None, file_shell=None, knowledge=None):
    """Accumulator main loop: fixed-step sim, variable-rate drawing.  Returns the `Simulation` when the window
    closes (or after `max_frames`, for tests).  `layout`: `Layout` of the window size (the camera is built from
    `layout.viewport`).  `ai`: the monsters think (docs/engine/ai.md; `--no-ai` of the CLI).  F1-F3 and Shift+F4/F5 toggle the debug overlays, F4-F12 are the spell shortcuts, Ctrl+H the health bars, Ctrl+F cycles the formation.
    Left mouse: click / drag selects, a click with a selection orders by the cursor (move, attack over ground),
    Shift toggles; M / A / D / S arm a pending mode, T stands ground, R retreats; right click cancels the mode or deselects,
    right drag scrolls; the minimap orders a walk (own units selected) or moves the camera; "No way" shows (with --trace) in
    the message line.  Commands go through the queue and apply on the next tick.  `commands` are queued before
    the first tick (the debug-move order).

    The interface is `engine.ui.GameUi` (docs/engine/ui-layout.md 11): ESC opens the menu (End Quest -> Exit leaves), the Pause key a notice
    window, TAB toggles the info panel's picture / text mode; while any dialog is open the loop skips `sim.step`, closes the tick block at resume (`TickClock.resume`: one tick, no burst), freezes the edge scroll and the world input, and keeps drawing.  Closing the window quits at once.  `trace`: the "No way" line (the
    exe's `-trace`), `hero_name`: the name of the player's heroes, `mission_id`: the `mission<id>.txt` of the story windows.
    `knowledge`: the campaign's `ui.knowledge.Knowledge` (None = an empty one).
    `frame_hook(frame, ui, world)` runs at the start of every frame (a test hook); `sim_hook(sim)` gets the `Simulation` once built
    (the session recorder of `play`).  `audio`: a `backend_pygame.audio.Audio` (None = silent run; docs/engine/audio.md): the loop drains `World.sound_events`
    with the real camera and fog, feeds the issued commands to its Director, plays the UI sounds `GameUi` queues, starts the mission playlist (`music_zones` =
    `Map.music()` zones) and stops the music on victory.  `in_shell`: the loop was started by the shell (docs/engine/shell.md): the display and the
    audio device stay open for the next screen (no `pygame.quit()`, no `audio.close()`); the reason the loop ended is `sim.ui.quit`
    (`menu`, `windows`, `victory`, `defeat`, `load` with `ui.load_file`; None = the window was closed).  `settings`: the stored `Settings` the in-game options windows edit (None = the file);
    `option_services`: their `Services` (None = `optionsview.default_services(audio)`).  The menu's Game / Sound Options entries open them (`ui.options_request`).
    `file_shell`: the shell (a slot folder and a mission codec): the menu's Save / Load entries are enabled and open the shell's windows over the frozen frame
    (`ui.file_request`, `fileview.run_file_dialog`), and the info panel starts in the shell's mode (`Shell.panel`); a chosen Load ends the loop with `ui.quit == "load"` and `ui.load_file` (L10e-B)."""
    options, debug = options or DrawOptions(), debug or DebugFlags()
    layout = layout or Layout.for_size(camera.view_w + 160, camera.view_h)
    screen = ensure_display(*layout.size)
    pygame.display.set_caption(title)
    hide_os_cursor()
    fs = assets.fs
    art = InterfaceArt(fs)
    iface = Interface(layout, art)
    cursors = CursorSprites(fs)
    info_picture = info_picture_fn(assets)
    ui = make_game_ui(assets, layout, world, player_id, mission_id, trace, hero_name, knowledge=knowledge,
                      panel=file_shell.panel if file_shell is not None else None)
    ui.doll_mask = lambda u: iface.panels.doll_mask(world, u)
    texts, messages = ui.main, ui.messages
    panel = MinimapPanel.from_layout(minimap.geometry, layout) if minimap else None
    sim, queue, scroll = (Simulation(world, ai=ai, triggers=world.script is not None, vision=world.fog is not None, keep_sound_events=audio is not None),
                          TapQueue(), ScrollInput())
    queue.tap = [] if audio is not None else None
    sim.ui = ui
    if sim_hook is not None:
        sim_hook(sim)
    for cmd in commands:
        queue.put(cmd)
    player = world.players[player_id]
    if settings is not None:                                # the party options of the Game Options (the client sends them at the game's start, ai.md 12.8)
        for cmd in party_option_commands(player_id, settings, player.formation, 0, player.autocast, always=True):
            queue.put(cmd)
    items = build_draw_list(world, camera, world.tick, assets, options, debug, player.selection, ai_info=ai_overlay(world, debug, player.selection))
    selecting = SelectionInput(player_id, layout.screen.w, lambda: items.hover_picks,
                               lambda e: world.units[e].owner if e in world.units else None,
                               lambda: player.selection, hostile_to(world, player_id))
    ordering = OrderInput(player_id, layout.screen.w, lambda: player.selection,
                          lambda: selection_state(world, player_id), player.formation, lambda: castable_spell(world, player_id),
                          lambda: selection_slot_mask(world, player.selection) if selection_state(world, player_id) == "own" else 0,
                          lambda: selection_item_mask(world, player.selection) if selection_state(world, player_id) == "own" else 0,
                          lambda uid: uid in world.units and is_hero(world.units[uid]))
    ordering.book = ui.book
    ordering.unit_fn = lambda e: e in world.units
    ordering.scroll_fn = lambda uid, spell: scroll_index(world.units.get(uid), spell)
    if settings is not None:
        adopt_options(settings, ui, ordering)
    caches = Caches(SurfaceCache(terrain_view), SpriteCache(assets))
    ticks = TickClock(tick_period_ms(speed), pygame.time.get_ticks())
    was_frozen = False
    clock = pygame.time.Clock()
    projection = Projection(world.heights)
    held, frames = set(), 0
    right_in_view = False
    floats = FloatingDamage()
    tips = TooltipTimer()
    text_measure_font2 = lambda t: text_measure(t, 2)       # tooltips use font2 (`FUN_00427999`)
    spell_lines = spells_txt_lines(assets.fs)
    spell_names = MainText.load(as_fs(assets.fs), SPELL_NAMES)      # names only: the "Spells: " row's tooltip

    def minimap_left(pos):
        """Left press or drag over the minimap (R 1.6): an order inside the image with own units selected."""
        if panel.contains(*pos):
            what, cmd = ordering.minimap_left(minimap_order_target(projection, camera, layout, panel, pos))
            if what == "order":
                if cmd is not None:
                    queue.put(cmd)
                return
        panel.center_camera(camera, *pos)

    def world_release(pos):
        """The left release of a world press (`0x40c5d1`) at `pos`, already inside the clip of the capture; the picks are those of the last frame."""
        mods = modifiers()

        def dispatch():
            picks = items.hover_picks
            if ui.book.contains(pos) or ui.pack.contains(pos) or ui.pack.carried is not None:
                cursor = CursorState.DEFAULT                    # the overrides of the chooser (`0x40bb2b`, `0x40bb6d`, `0x40bb96`): no order over a bar
            else:
                cursor = choose_cursor(cursor_input(world, camera, layout, picks, pos, player_id, projection, ordering.pending, mods, assets=assets,
                                                    book_slot=ordering.open_book_slot()), state)
            return (cursor, *click_target(world, camera, layout, picks, pos, projection))

        for c in ordering.world_release(selecting, pos, mods[2], dispatch):
            queue.put(c)

    def capture_release():
        if selecting.corner is not None:
            world_release(pointer if pointer is not None else selecting.corner)

    ui.capture_release = capture_release
    if audio is not None:
        audio.start_mission(music_zones, camera)
    gc.collect()
    gc.freeze()                         # the loaded world and art stay out of the collector's scans: a gen-2 pass over them paused a frame ~30 ms
    running = True
    pending_options, pending_file, backdrop = None, None, None
    if file_shell is not None and file_shell.slots is not None:
        ui.files = (True, file_shell.slots.any_saves())
    confined = None                             # the rect the OS pointer is held in (`ClipCursor`), None = free
    pointer = None                              # the pointer at the last mouse event (`mgr+0x10`), where a bar toggle releases a held press
    state = CursorState.DEFAULT                 # the cursor of the previous frame (a pending mode without a cursor keeps it)
    while running:
        if frame_hook is not None:
            frame_hook(frames, ui, world)
        dt = clock.tick(60)
        for ev in pygame.event.get():
            if audio is not None and audio.handle_event(ev):
                continue                                        # the music track ended: the next one started
            if ev.type in (pygame.MOUSEMOTION, pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP):
                if selecting.corner is not None and not ui.frozen:
                    ev.pos = selecting.confine(ev.pos)          # `ClipCursor` (`FUN_0048acbc`): no message comes from outside the rect of the press
                    if ui.book.contains(ev.pos) and (ev.type == pygame.MOUSEMOTION or ev.button == 1 and ev.type == pygame.MOUSEBUTTONUP):
                        selecting.corner = None                 # over the book that `C` opened during the drag: its move ends the capture, nothing is selected (`0x4c77a9`)
                        ui.book.left_held = ev.type == pygame.MOUSEMOTION and bool(ev.buttons[0])       # and is a press on the slot under it (`0x4c77df`)
                pointer = ev.pos
            if (ev.type in (pygame.KEYDOWN, pygame.KEYUP) and tooltip_hides("key")
                    or ev.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP) and tooltip_hides("button", ev.button)):
                tips.hide()                                     # `FUN_00427ea5`: anywhere (world, bar, panels, book, pack, dialogs), ui-layout 11.6b
            if ev.type == pygame.QUIT:
                running = False
            elif ev.type == pygame.KEYUP and ev.key in KEYS:
                held.discard(KEYS[ev.key])                      # always: a key released inside a dialog must not stay down
            elif ev.type == pygame.KEYDOWN and ui.chat.open and not ui.frozen:
                ui.chat_key(CHAT_KEYS.get(ev.key) or NAMED_KEYS.get(ev.key) or "", ev.unicode, pygame.time.get_ticks())     # every key goes to the line (ui-layout 11.5)
            elif ev.type == pygame.KEYDOWN and ui.frozen and ui.modals.top.kind == "gold":
                ui.key(NAMED_KEYS.get(ev.key) or EDIT_KEYS.get(ev.key) or "", ev.unicode, bool(ev.mod & pygame.KMOD_SHIFT))
            elif ev.type == pygame.KEYDOWN and (ui.frozen or ev.key in NAMED_KEYS) and ui.key(key_name(ev)):
                pass                                            # ESC / Pause / TAB / a dialog's keys (ui-layout 11.4)
            elif ui.frozen:
                if ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                    selecting.corner = None
                    ui.mouse_down(ev.pos)
                elif ev.type == pygame.MOUSEBUTTONUP and ev.button == 1:
                    selecting.corner = None
                    ui.mouse_up(ev.pos)
                elif ev.type == pygame.MOUSEMOTION:
                    ui.modal_move(ev.pos, bool(ev.buttons[0]))  # every other event is dropped: mode != 1 (no cursor, hotkeys, right drag)
            elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_h and ev.mod & pygame.KMOD_CTRL:
                options = dataclasses.replace(options, health_bars=not options.health_bars)     # FUN_0041f0e0 + text 0x64/0x65
                messages.show(texts.line(HEALTH_TEXT + int(options.health_bars)), pygame.time.get_ticks(), FORMATION_MS)
            elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_l and ev.mod & pygame.KMOD_CTRL:
                options = dataclasses.replace(options, flying_damage=not options.flying_damage)     # FUN_0041f120 + text 0x66/0x67
                messages.show(texts.line(FLYING_TEXT + int(options.flying_damage)), pygame.time.get_ticks(), FORMATION_MS)
            elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_o and ev.mod & pygame.KMOD_CTRL:
                options = dataclasses.replace(options, smoothing=not options.smoothing)         # DAT_00622768 + text 0x6a/0x6b
                messages.show(texts.line(SMOOTHING_TEXT + int(options.smoothing)), pygame.time.get_ticks(), FORMATION_MS)
            elif ev.type == pygame.KEYDOWN and ev.key in OPTION_KEYS and ev.mod & pygame.KMOD_CTRL:
                if ui.option_key(OPTION_KEYS[ev.key], pygame.time.get_ticks()) and ev.key == pygame.K_w:
                    queue.put(SetRetreatMode(player_id, ui.toggles.retreat))       # FUN_0041a4ef: message 0x46 sub 1
                elif ev.key == pygame.K_n:
                    terrain_view.set_time_flow(ui.toggles.day_night, world.tick)   # FUN_0041d3b9(1): the light is recomputed at once
                elif ev.key == pygame.K_u:
                    queue.put(SetAutoCast(player_id, ui.toggles.autocast))         # FUN_0041a5b9: message 0x46 sub 3
            elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_f and ev.mod & pygame.KMOD_CTRL:
                cmd, mode = ordering.key("f", ctrl=True)
                queue.put(cmd)
                messages.show(texts.line(FORMATION_TEXT + mode), pygame.time.get_ticks(), FORMATION_MS)
            elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_a and ev.mod & pygame.KMOD_CTRL:
                mp = pygame.mouse.get_pos() if pygame.mouse.get_focused() else None
                for cmd in ordering.auto_cast(lambda uid, n: uid in world.units and (spell_mod.known_mask(world.units[uid]) >> n) & 1,
                                              ui.book.slot_at(mp) if mp is not None else -1):      # Ctrl+A: FUN_004c74b1 -> message 0x46 sub 4
                    queue.put(cmd)
            elif ev.type == pygame.KEYDOWN and ev.key in DEBUG_SHIFT_KEYS and ev.mod & pygame.KMOD_SHIFT:
                debug.toggle(DEBUG_SHIFT_KEYS[ev.key])
            elif ev.type == pygame.KEYDOWN and ev.key in FKEY_NUMBERS:
                mp = pygame.mouse.get_pos() if pygame.mouse.get_focused() else None
                n, ctrl, shift = FKEY_NUMBERS[ev.key], bool(ev.mod & pygame.KMOD_CTRL), bool(ev.mod & pygame.KMOD_SHIFT)
                ui.sync_pack()
                if ctrl and not shift and mp is not None and ui.pack.bind_key(n, mp, world):
                    ordering.hotkeys[n - 4] = None                  # Ctrl+F<n> over a pack cell: the item takes the key (table entry type 2, `FUN_004a3cef`)
                elif not ctrl and ui.pack.item_keys[n - 4] is not None:
                    for c in ui.pack.use_key(n, world, player_id, ordering):
                        queue.put(c)                                # F<n> with an item bound: one piece is put to the hero
                else:
                    ordering.fkey(n, ctrl=ctrl, shift=shift, hover_slot=ui.book.slot_at(mp) if mp is not None else -1)
                    if ordering.hotkeys[n - 4] is not None:
                        ui.pack.item_keys[n - 4] = None
            elif ev.type == pygame.KEYDOWN and ev.key in DEBUG_KEYS:
                debug.toggle(DEBUG_KEYS[ev.key])
            elif ev.type in (pygame.KEYDOWN, pygame.KEYUP) and ev.key in KEYS:
                (held.add if ev.type == pygame.KEYDOWN else held.discard)(KEYS[ev.key])
            elif ev.type == pygame.KEYDOWN and ev.key in BOOK_KEYS and not ev.mod & pygame.KMOD_CTRL:
                ui.key(key_name(ev))
            elif ev.type == pygame.KEYDOWN and ev.key in ORDER_KEYS and not ev.mod & pygame.KMOD_CTRL:
                cmd, _ = ordering.key(ORDER_KEYS[ev.key])
                if cmd is not None:
                    queue.put(cmd)
            elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                if ui.tips_press(ev.pos):
                    pass                                        # Close or the check box of a dialogue's tips window
                elif panel and panel.contains(*ev.pos):
                    panel.dragging = True
                    minimap_left(ev.pos)
                else:
                    taken, cmd = ui.mouse_down(ev.pos, ordering, bool(ordering.slot_mask()), getattr(ev, "clicks", 1))
                    for c in (cmd if isinstance(cmd, tuple) else (cmd,)):
                        if c is not None:
                            queue.put(c)
                    if not taken and layout.viewport.contains(*ev.pos):
                        selecting.press(*ev.pos, layout.capture_clip(ui.pack.open, ui.book.open))
            elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 3:
                if panel and panel.contains(*ev.pos):
                    panel.right_dragging = True                 # minimap right press: always a camera jump
                    panel.center_camera(camera, *ev.pos)
                elif ui.book_right_down(ev.pos, ordering):
                    right_in_view = False                       # the spell book took it: the slot is deselected, the view never sees the release
                else:
                    right_in_view = layout.viewport.contains(*ev.pos)
                    ordering.right_press()
            elif ev.type == pygame.MOUSEMOTION and ev.buttons[0] and selecting.corner is None and layout.bar_panel.rect.contains(*ev.pos):
                cmd = ui.bar_press(ev.pos, ordering, bool(ordering.slot_mask()))        # `FUN_004adb35`: a move with the left button held is a press
                if cmd is not None:
                    queue.put(cmd)
            elif ev.type == pygame.MOUSEMOTION and ev.buttons[0] and selecting.corner is None and ui.pack.carried is None and ui.pack_mouse_move(ev.pos, True, bool(pygame.key.get_mods() & pygame.KMOD_SHIFT)):
                pass                                            # a cell / a doll layer picked up (`0x4a3a1d`, `0x4af120`)
            elif ev.type == pygame.MOUSEMOTION and (ev.buttons[0] and selecting.corner is None or ev.buttons[2]) and ui.book.contains(ev.pos):
                ui.book_mouse_move(ev.pos, ev.buttons[0] and selecting.corner is None, ev.buttons[2], ordering)         # `0x4c77a2`
            elif ev.type == pygame.MOUSEMOTION and panel and ev.buttons[0] and panel.dragging:
                minimap_left(ev.pos)
            elif ev.type == pygame.MOUSEMOTION and panel and ev.buttons[2] and panel.right_dragging:
                panel.center_camera(camera, *ev.pos)
            elif ev.type == pygame.MOUSEMOTION and ev.buttons[2] and right_in_view:
                cx, cy = ordering.right_move(*ev.rel)
                if cx or cy:
                    camera.move_by(cx * 32, cy * 32)
            elif ev.type == pygame.MOUSEBUTTONUP and ev.button == 3:
                ui.book.right_up()
                if panel and panel.right_dragging:
                    panel.right_dragging = False
                elif right_in_view or layout.bar_panel.rect.contains(*ev.pos) or layout.info_panel.rect.contains(*ev.pos):
                    cmd = ordering.right_release()               # 0x40c53a, also posted by the bar and info panels
                    if cmd is not None:
                        queue.put(cmd)
                right_in_view = False
            elif ev.type == pygame.MOUSEBUTTONUP and ev.button == 1 and ui.tips_release(ev.pos):
                pass
            elif ev.type == pygame.MOUSEBUTTONUP and ev.button == 1:
                ui.book.left_up()
                handled, cmds = ui.item_release(ev.pos, ordering) if panel is None or not panel.dragging else (False, ())
                for c in cmds:
                    queue.put(c)
                if not handled and selecting.corner is None and not (panel and panel.dragging) and ui.info_release(ev.pos):
                    pass                                        # an info panel button acts on the release (`FUN_004aebc8`)
                elif handled and selecting.corner is None:
                    pass                                        # an item was put down: no press began in the map, so no selection / order dispatch (`FUN_0040c5d1`)
                elif panel and panel.dragging:
                    panel.release()
                else:
                    world_release(ev.pos)                       # nothing when a bar toggle already released the press (`0x40c5d1` tests `mgr+0x9c`)
        for c in ui.take_commands():
            queue.put(c)
        if ui.gold_dialog is not None:
            ui.gold_dialog.edit.update(dt)
        if ui.quit:
            running = False
        mouse = pygame.mouse.get_pos() if pygame.mouse.get_focused() else None
        if not ui.frozen:
            mouse = selecting.confine(mouse)
        steps = 0
        if ui.frozen:
            selecting.corner = None                 # a dialog closes the capture without a release (`FUN_0048b33b`, `FUN_0048b1f9`: `FUN_00427501`)
            was_frozen = True                       # a dialog is open: no server step, no scroll
        else:
            scroll.update(camera, dt, held, mouse, layout.size, captured=selecting.corner is not None)     # no edge scroll while the capture `mgr+0x9c` is open
            if was_frozen:
                ticks.resume()                      # `FUN_004891d8` zeroes the block counter, not the base (ui-layout 11.4)
                was_frozen = False
            for _ in range(ticks.advance(pygame.time.get_ticks())):
                sim.step(queue.drain())
                terrain_view.set_clock(world.tick)      # FUN_0041d3b9 cadence: every 320 ticks, option on only
                steps += 1
        clip = selecting.clip if selecting.corner is not None else None
        if clip != confined:
            confine_pointer(clip)                   # set by the press, given back with every end of the capture (`FUN_0048ad61`)
            confined = clip
        now = pygame.time.get_ticks()
        ui.knowledge.feed(world, player_id)            # before feed_fight_log drains the Killed entries
        level_up_messages(world, player_id, messages, now, texts, lambda h: h.name or hero_name)
        feed_fight_log(world, floats, assets, player_id, options, debug, now)
        floats.advance(steps)
        floats.prune(now)
        drain_no_way(world, player_id, messages, now, texts, trace)
        ui.poll(now)
        ui.after_step()
        if audio is not None:
            heard, queue.tap = queue.tap, []
            audio.frame(now, world, camera, heard, ui.take_sounds())
        ui.sync_pack()
        ordering.update()
        hover = (pick_at(items.hover_picks, *mouse) if mouse is not None and not ui.frozen and layout.viewport.contains(*mouse) and not ui.book.contains(mouse)
                 else None)
        items = build_draw_list(world, camera, world.tick, assets, options, debug, player.selection, hover,
                                ai_info=ai_overlay(world, debug, player.selection),
                                hidden={ui.pack.carried.unit: ui.pack.carried.index + 1} if ui.pack.carried is not None and ui.pack.carried.kind == KIND_SLOT else None)
        lines = [(t, player_ramp(c[1], fs) if isinstance(c, tuple) else c) for t, c in messages.entries(now)]      # ("player", colour row) = `0x61fac8 + 32 * row`
        numbers = floating_entries(world, floats, camera, assets, fs, now) if options.flying_damage else ()
        sel_state = selection_state(world, player_id)
        cast_enabled = bool(ordering.slot_mask()) if sel_state == "own" else False
        book_views = draw_views(ui.book, ordering, world, player.selection, sel_state == "own") if ui.book.open else None
        pack_view = ui.pack.views(world, mouse) if ui.pack.open else None
        buttons = pygame.mouse.get_pressed()
        tip = tips.update(dt, mouse, lambda p: hover_text(ui, ordering, world, player.selection, sel_state, cast_enabled, p, spell_lines, hover, spell_names), text_measure_font2, layout.size, ui.frozen and ui.modals.top.kind != "gold",
                          left=bool(buttons[0]), right=bool(buttons[2]))
        iface.draw(screen, caches, build_terrain_items(terrain_view, camera, world.tick, items.lights), items, camera,
                   world, player_id, minimap, panel, None, lines or None, numbers, hover, ui,
                   bar.cells(sel_state, cast_enabled, ordering.pending, ui.bar.highlight(ordering.pending)), mouse, info_picture, tip, book_views, pack_view)
        if ui.file_request:                                 # the Save / Load entry: same rule as the options windows
            pending_file, ui.file_request = ui.file_request, None
            backdrop = screen.copy()
        if ui.options_request:                              # the menu closed itself: this frame, without it, stays under the options window
            pending_options, ui.options_request = ui.options_request, None
            backdrop = screen.copy()
        if ui.frozen:
            state = CursorState.DEFAULT
        elif ui.book.contains(mouse) or ui.pack.contains(mouse):
            state = CursorState.DEFAULT                 # an open dialog window (ids 2 / 3) under the pointer: the default cursor (ui-layout 6)
        elif panel and mouse is not None and panel.contains(*mouse):
            state = choose_minimap_cursor(True, selection_state(world, player_id), ordering.pending)
        else:
            state = choose_cursor(cursor_input(world, camera, layout, items.hover_picks, mouse, player_id, projection,
                                               ordering.pending, modifiers(), selecting.corner, assets=assets, book_slot=ordering.open_book_slot()), state)
        if selecting.corner is not None and mouse is not None:
            for x, y, w, h in band_lines(selecting.corner, mouse):
                screen.fill((255, 255, 255), (x, y, w, h))      # the white rubber band of the capture (`FUN_0042754f`)
        if ui.pack.carried is not None and not ui.frozen:
            iface.panels.draw_carried(screen, ui.pack.carried.item, mouse)       # the carried item replaces the pointer (`FUN_0048ad7b`)
        else:
            draw_cursor(screen, cursors, state, mouse, now)
        pygame.display.flip()
        if pending_file is not None:
            kind, pending_file = pending_file, None
            from .fileview import run_file_dialog
            file_shell.view = (int(camera.x), int(camera.y))
            res, closed = run_file_dialog(kind, screen, backdrop, file_shell, audio=audio)
            if closed:
                running = False
            elif res is not None and res[0] == "load":
                ui.load_file, ui.load_result, ui.quit, running = res[1], res[2], "load", False
            ui.files = (True, file_shell.slots.any_saves())
            was_frozen = True
            held.clear()
        if pending_options is not None:
            page, pending_options = pending_options, None
            from engine.audio import settings as settings_mod
            from .optionsview import default_services, run_options
            settings = settings if settings is not None else settings_mod.load()
            store_options(settings, options, ui, ordering)      # the window shows what the Ctrl keys changed
            services = option_services or default_services(audio)
            before = dataclasses.replace(settings)
            result, closed = run_options(page, screen, backdrop, settings, services, fs, audio=audio)
            if closed:
                running = False
            if result == "ok":                              # Game Options applied (`0x442e8b`): draw options, day / night, the speed re-bases the tick clock
                options = game_options(options, settings)
                for cmd in party_option_commands(player_id, settings, ordering.formation, ui.toggles.retreat, ui.toggles.autocast):
                    queue.put(cmd)
                adopt_options(settings, ui, ordering)
                terrain_view.set_time_flow(settings.day_night, world.tick)
                if settings.game_speed != before.game_speed:
                    ticks = TickClock(tick_period_ms(settings.game_speed), pygame.time.get_ticks())
            was_frozen = True                               # the window was a dialog: the block counter restarts at the close (11.4)
            held.clear()
        caches.terrain.prewarm(camera, world.tick)         # the cells just outside the view, so a scroll does not build a row at once
        frames += 1
        if max_frames is not None and frames >= max_frames:
            break
    if confined is not None:
        confine_pointer(None)
    gc.unfreeze()
    sim.options_changed = settings is not None and store_options(settings, options, ui, ordering)
    if audio is not None:
        if ui.quit == "victory":
            audio.stop_music()                                  # `0x48da92`: victory tears the mission down, the music stops hard
        if not in_shell:
            audio.close()
    if not in_shell:
        pygame.quit()
    return sim
