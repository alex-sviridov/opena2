# Engine architecture (G1: skeleton, world state, units G3a, interface and selection G3b)

Spec of record: [engine skeleton design](../superpowers/specs/2026-10-16-engine-skeleton-design.md).
Code: `engine/` (the game), `allods2/assets.py` (asset cache). The engine is
a new layer over the reverse-engineered core; it does **not** copy the exe's
structure, but where the exe's behaviour is known (tick period, water
animation clock, draw order, height offsets) the engine reproduces it exactly
and the spec of that behaviour is linked. Facts are marked CONFIRMED /
INFERRED; engine choices that are not from the exe are marked DECISION.

## 1. Layers

Dependencies point down only (a layer imports layers with a smaller number).

| # | Package | Role | May import |
|---|---|---|---|
| 1-2 | `a2res/`, `allods2/` (incl. `allods2/assets.py`) | archives, formats, decoders, asset cache | stdlib, numpy, Pillow; never pygame, never `engine` |
| 3 | `engine/world.py`, `engine/rng.py` | `World`: cells, heights, tick counter, entity tables, spatial index, block layer, the game's `Rng` (`World.rng`, seeded per game), `fight_log` | layers 1-2 |
| 4 | `engine/sim/` | `Simulation.step` (+ command log), systems list (orders, selection, movement + the creature tick with the swing), `Command` / `SelectUnits` / `MoveUnits` / `AttackUnit` / `Stop` / `SetFormation` / `FollowPath` / `MoveTo` (debug), combat (`combat.py`, `combatstats.py`), `CommandQueue`, tick clock ([simulation](simulation.md), [combat](combat.md)) | 1-3 |
| 5 | `engine/ui/` | `Layout`, `choose_cursor` / `choose_minimap_cursor`, `SelectionInput` (-> `SelectUnits`), `OrderInput` (-> `MoveUnits`, `AttackUnit`, `Stop`, `SetFormation`; pending mode, right button, minimap orders), `MessageLine` / `drain_no_way`, `ScrollInput`, `MinimapPanel`; J1: `GameUi` (panel mode, `ModalStack`, message sources, key / mouse routing), `widgets` (widget table), `info` (panel readers), `bar` (command cells), `modal` (dialogs), `messages` (`PickupWatch`) | 1-4, `engine.view` (camera, `pick`) |
| 6 | `engine/view/` | `Camera`, coordinates, visible range, per-cell compositing, draw list, floating damage numbers (`damage.py`) | 1-3 |
| 5b | `engine/shell/` | L0: the shell state machine (`GRAPH`, `Shell`, `Services`) and its screens (startup, main menu, options, new game, load, game) as UI-layer objects with a drawing description; pure, never imports pygame, world, sim or view | 1-2, `engine/ui`, `engine/audio` |
| 7 | `engine/backend_pygame/` | window, surface cache, blitting, events, main loop, screenshot, `interface.py` (panels, `make_game_ui`), `panels.py` (portrait, info texts, bar overlays, dialogs), `cursor.py`, `text.py` (`draw_text`, `draw_text_exact`) | everything; the only layer that imports pygame |

Rules (enforced by `tests/test_engine_boundaries.py`, an AST scan):

1. `allods2` and `a2res` never import `pygame` or `engine`.
2. `engine.world` and `engine.sim` never import `pygame`, `engine.view`,
   `engine.ui` or `engine.backend_pygame`.
3. `engine.view` and `engine.ui` never import `pygame` or
   `engine.backend_pygame` (DECISION: they are pure numpy/Python, so they
   test headless). `engine.view` does not import `engine.ui` or `engine.sim`.
4. Input reaches the simulation only as `Command` objects through the queue.
   UI-only state (camera, scrolling) never touches the world.
5. The view reads the world and never writes it.
6. Entities cross layers as integer ids, never as object references.

## 2. Assets

`allods2.assets.AssetCache(fs=None)`: loaded once, returned shared.
`tileset()` -> `graphics.terrain.TerrainSet`; `sprite(path)` -> `SpriteFile`;
`map(spec)` is not part of it (maps are loaded by the CLI via
`allods2.cli.open_map`). No pygame: pixel data stays numpy. Conversion to
surfaces happens only in the backend (`SurfaceCache`).

## 3. Coordinate systems

| Name | Unit | Origin | Notes |
|---|---|---|---|
| cell | cells `(col, row)` | map top-left | `0..w-1`, `0..h-1` |
| vertex | `(col, row)`, one more than cells each way | map top-left | heights `H[row][col]` signed byte |
| world px | pixels | map top-left at height 0 | `x = 32*col`, `y = 32*row - H` (CONFIRMED `FUN_004065b1`, [terrain](../formats/terrain.md#vertex-table-fun_004065b1)); 1 height unit = 1 px |
| screen px | pixels | viewport top-left | `screen = world - camera` |

- A cell is the quad of its four vertices; its pixel columns are
  `32*col .. 32*col+31`; the quad edges follow `terrain.edge_offsets`.
- `cell -> world`: the cell origin is vertex `(col, row)`; the cell centre is the
  exact middle of column 16 (`top(16)`, `bot(16)`). `world -> cell`: column is
  `x // 32`; the row is found by searching the rows whose height padding can
  reach `y` and keeping the **last** (lowest) row whose column span contains `y`,
  because later rows overwrite earlier ones when drawn
  ([terrain: draw order](../formats/terrain.md#draw-order-fun_00404e0e)).
  Points outside every drawn cell give `None`.
- Camera: top-left in world px (float internally, floor for drawing),
  clamped so the viewport stays inside `x in [0, 32*w - vw]`,
  `y in [0, 32*h - vh]` (DECISION: the flat grid extent; relief that pokes above
  `y = 0` or below `32*h` is not scrollable into; when the viewport is larger than
  the map the camera is 0 and the rest is black).
- `render_3d` image pixel `(X, Y)` is world `(X, Y - top)` with `top = max(0,
  -min vertex y)`; the engine's screenshot at camera `(x, y)` equals
  `render_3d[top + y : top + y + vh, x : x + vw]` (tested).

## 4. Time

- Tick = fixed step, `period = 1000 // rate` ms with `rate` from speed 0..8 =
  8, 10, 12, 14, 16, 20, 24, 28, 32 ticks/s (CONFIRMED,
  [animation §3.1](../formats/animation.md#31-the-game-tick)); default speed 4 =
  16 ticks/s = 62 ms. The speed is a parameter.
- The tick scheduler is the exe's (CONFIRMED `FUN_00488aa1`, [ui-layout 11.4](ui-layout.md#114-in-game-menu-pause-freeze)):
  `engine.sim.TickClock`, 16-tick blocks re-based at count 0, **no catch-up cap** (a stall runs `17 - count`
  ticks, at most 16, back to back); a closed dialog zeroes the counter only (one tick at resume).
- Animation clock = `world.tick` (view clock `+0xa88` is +1 per tick). Water
  cells use `8 + ((set + (x+1)*y + (tick >> 2)) & 3)` (CONFIRMED,
  [terrain](../formats/terrain.md#cell-value)).

## 5. Main loop

```
ticks = TickClock(period_ms)
while running:
    dt = clock.tick()                     # ms since last frame
    events = backend.poll()               # window/keys/mouse -> abstract input; ui.key / ui.mouse_down first (J1: ESC menu, Pause, TAB, dialogs, bar, info buttons)
    ui.update(dt, input_state, camera)    # scroll -> camera (UI state); minimap press/drag
    for cmd in ui.commands(): queue.put(cmd)   # SelectionInput -> SelectUnits; OrderInput -> MoveUnits / Stop / SetFormation
    drain_no_way(world, ...)              # World.events NoWay -> the message line "No way" (3000 ms)
    if ui.frozen: was_frozen = True       # J1: a dialog is open (menu, End Quest, pause, story, result): no step, no scroll
    else:
        if was_frozen: ticks.resume(); was_frozen = False   # one tick at resume
        for _ in range(ticks.advance(now_ms)):              # fixed-step simulation
            sim.step(queue.drain())       # world.tick += 1, systems run
    ui.poll(now)                          # J1: script messages -> story windows, mission result dialogs, pickup lines (reads the world only)
    terrain = view.build_terrain_items(terrain_view, camera, world.tick)
    items = view.build_draw_list(world, camera, world.tick, assets, options, debug, selection)
    backend.draw(terrain, items, camera)  # black window, viewport, strips and panels, info panel
    backend.draw_cursor(choose_cursor(...))   # last, at mouse - hotspot; the OS cursor is hidden
```

The camera moves in whole cells per tick period (section 8), the simulation with ticks.
`Simulation(world)` installs the order, selection and movement systems by default (in that order: `orders_system` runs
the group pass at `world.tick & 15 == 6` and then the order commands, [simulation §8](simulation.md#8-orders-h3)); every command it receives is appended
to `Simulation.log` as `(tick, command)` (rejected ones too: the log is the input), and
`replay(sim, log, ticks)` feeds it back (same `dump_hash` and selection, tested).

**Orders from the UI (H3 stage B, [ui-layout §6, §8](ui-layout.md))**: a left click with a non-empty selection is
dispatched by `OrderInput.release` on the cursor chosen at the release (`choose_cursor`, modifiers read from pygame
by the backend: `window.modifiers`); the target cell is `window.click_target` (`(mx >> 5) + camera cell`,
`Projection.hover_cell` row; the entity under the pointer is returned as well: the attack cursor over a unit id sends `AttackUnit`). `window.run` queues the commands, they apply on the next tick, and it returns the
`Simulation` (its `log` shows what the UI sent). `World.events` is drained by the UI each frame (`NoWay` only); `World.fight_log`
(`Damage` / `Died`, I1) is drained by `window.feed_fight_log` into the floating damage numbers (the original's "Flying damage" option, default on, Ctrl+L)
and, with `--debug combat`, console lines. The RNG seed is part of the session: `engine run` prints it (`--seed N` fixes it).

**Commands and selection (G3b, spec
[interface and selection](../superpowers/specs/2026-10-17-interface-selection-design.md))**:
Orders (H3): `MoveUnits(player_id, unit_ids, cell)` (exe cmd 0x16), `AttackUnit(player_id, unit_ids, target_id)` (cmd 0x19, I1), `Stop(player_id, unit_ids)` (cmd 0x18) and
`SetFormation(player_id, mode)` (cmd 0x46), intake rules and groups in [simulation §8](simulation.md#8-orders-h3).
`SelectUnits(player_id, unit_ids, toggle)`. Set: accepted when every id is owned by the player or
exactly one unit of another owner (info only), else rejected and the selection kept; empty clears.
Toggle: own ids only, and only while the selection is not foreign. Unknown or removed ids are dropped.
`Player.selection` is a tuple in command order; `World.remove_unit` purges it; `World.dump()` adds a
`selection` entry to a player only when non-empty (old goldens stay valid). The exe keeps selection as a
flag on each client object, not a list (CONFIRMED, [ui-layout §8](ui-layout.md)); the engine's per-player
tuple is the DECISION that makes it a replayable command. Picking, cursors, layout and the marker:
[ui-layout](ui-layout.md), [rendering §14](rendering.md#14-interface-cursor-picking-marker-g3b). The draw list
(sprites of map objects and structures, shadows, debug overlays) is described in
[rendering.md](rendering.md).

## 6. Terrain drawing

Objects, structures, shadows and the draw order over the terrain: [rendering.md](rendering.md).

Per visible cell, numpy compositing reuses the core functions
(`terrain.tile_columns`, `shade_table`, `vertex_y`, `light_rows` indirectly
through `tile_columns`, `terrain_light`), so every pixel equals
`render_3d` for the same area by construction. A cell becomes an RGBA array
(alpha 255 where the game's blit writes, 0 elsewhere) placed at its first
written row; the backend turns it into a surface once (`SurfaceCache`, LRU,
key `(col, row, water phase)`). Static cells are cached once, water cells once
per animation phase (4). Cells are drawn row by row, top to bottom. Light is
the map's terrain light at the fixed default daylight, as `map render
--relief` (the game's default, "ShowTimeFlow" off; the day/night cycle is `TerrainView.time_flow`, [lighting §1a](../mechanics/lighting.md#1a-when-the-exe-recomputes-light-confirmed)). The dirt flag is cleared as
on load (`Map.runtime_terrain`).

Measured (map 10, 80x80, 1024x768 viewport, 896 cells, SDL dummy driver):
uncached composite + blit 740 ms per frame (about 0.8 ms per cell: too slow, so
the cache is mandatory); cold cached frame 730 ms (once); warm frame 2 ms
(build list 1 ms, blits 1-2 ms); scroll by one cell column or row 27 ms
(about 30 new cells). Water cells composite once per phase, so a full-water
view hitches once per phase on its first cycle (open: pre-warm, or a flat-cell
fast path in `composite`).

## 7. Visible range

`visible_cells(camera)` returns cell ranges `x0 <= col < x1`, `y0 <= row < y1`.
Columns: those intersecting `[cam.x, cam.x + vw)`. Rows: padded by the map's
min/max height, because a cell can draw anywhere in
`[32*row - Hmax, 32*(row+1) - Hmin]`. Pure over-estimate, never misses a pixel.

## 8. CLI

`python -m engine [shell] [--size WxH] [--speed N] [--start menu] [audio flags]` (no subcommand) starts the shell: logos (placeholders), main menu, new game, options, quit ([shell.md](shell.md));
`python -m engine play MAP` still jumps straight into a map (debug, J4 session files).

`python -m engine playtest [--maps 32,50] [--seeds N] [--monkey] [--immortal] [--ticks N] [--jobs N] [--timeout S] [--out DIR] [--compare [FILE]]` plays the campaign maps without a person
(`engine/playtest/`, no pygame; [design](../superpowers/specs/2026-12-27-playtest-automation-design.md)): a *player* is any object with `commands(world) -> list`
(`monkey.Monkey`: random valid commands; `bot.Bot`: the goals of the script turned into orders); `runner.run_one` builds the map as `play` does (fog, AI, script), steps it, runs `checks.Checks` every 16 ticks
(bounds of HP / mana / gold / cells, `World.check_consistency`, one owner per item object, the ERROR lines of the `engine` logger, stuck = 3 game minutes
without a kill, a new explored cell or a goal) and every 4096 ticks forks the world through save / load and plays both 64 ticks (`checks.Fork`: equal hashes);
the outcome is won / lost / stuck / crash / broken / hang / ticks. `run_many` runs one process per run with a time limit. A crashed, broken, stuck or hung run keeps
its session (`engine/session.py`): `session.json` with the commands and a hash mark every 1024 ticks, `final.json`, `engine.log`, and for a mission resumed from a
save also `start.sav` (the live world at the session start, RNG and tick included; `replay` starts from it and the commands keep their absolute ticks);
`replay --verify` names the interval of the first mark that differs. `--immortal` is recorded in the session (`immortal_system` is appended on replay: a pool of `IMMORTAL_HP` for the party and the units a defeat trigger watches).
The bot (`engine/playtest/bot.py`, rules in its docstring) reads the same backward search as the objective run (`goals.next_goals`: `Goal(kind, pair, check, pred)` per unmet pair; the oracle's `satisfy` turns it into a world edit, the bot into orders), sees foes through `vision.cell_in_sight`, never writes to the world and never draws from `World.rng` (tested by `dump_hash` and the RNG state before / after `commands`); the baseline `docs/playtest-baseline.csv` and `playtest --compare` keep what it won.
A mark costs one `World.dump_hash` (3-17 ms on the campaign maps), so only headless runs take them; `play` writes the final hash alone.

`python -m engine run MAP [--x PX --y PX] [--speed 0..8] [--size 640x480|800x600|1024x768] [--install DIR]`
(always the original interface, default 640x480) and `python -m engine screenshot MAP X Y DEST.png [--tick N]
[--size WxH] [--interface [--select UID,...]] [--install DIR]` (SDL dummy driver, no window; `--interface`
renders the full window, default 640x480, otherwise only the viewport as before). `python -m engine world-info MAP [--strict]` and
`world-dump MAP DEST.json` need no pygame (section 9). `X`, `Y` = camera top-left in
world pixels. `run` defaults to the playable area corner `(8*32, 8*32)`
(the outer 8 cells are the unplayable border, [map](../formats/map.md)).
Controls: arrow keys, and the mouse on the screen border (x == 0, y == 0, x >= W-2, y >= H-2; panels do not
matter), scroll **one whole cell per tick period** (62 ms at the default speed), clamped to the 8-cell border
(CONFIRMED, [ui-layout §5](ui-layout.md)); left click / drag selects or orders, Shift toggles, right click cancels the pending mode or clears
(CONFIRMED, ui-layout §8), right drag scrolls, M/A/D/S/T, Ctrl+F, Ctrl+H health bars, F1-F3 debug (off by default), Esc opens the menu (J1; a window close quits), Pause freezes, Tab switches the info panel. The camera is built from the layout's viewport.

## 9. World state

Spec: [world state design](../superpowers/specs/2026-10-16-world-state-design.md);
code `engine/world.py`; map facts in [map.md parts 3-4](../formats/map.md).

- **Tables**: `World.objects` (id -> `engine.world.MapObject`, kinds `object`,
  `structure`, `bridge`), `units` (`Unit`), `items` (`Item`, ground piles), `players` (`Player`),
  all filled by `from_map` in record order (dict order = file order). The engine
  `MapObject` is not `allods2.formats.objects.MapObject` (the parsed section 3 record).
- **Ids**: structures `0x6000 + uid` (CONFIRMED: map.md part 4), section 3 cells
  `0x10000 + n` (row-major index; DECISION, the exe has no id for a layer cell),
  **units `0x6000 + uid`** (CONFIRMED: the client view `+4`, same space as structures; uids never collide with
  structure uids in the 46 maps, a collision is a `ValueError`; trigger references name the uid, [triggers §2.1](triggers.md#21-look-up-tables-confirmed-0x5627ac-0x562a58)), ground piles
  `0x30000 + index of their first section 8 group` (ours), players the 1-based section 5 record number (the
  value `Unit.owner` holds).
  A duplicate id is a `ValueError`.
- **Spatial index** `_cells[(x, y)] -> set(ids)` over the BuildingPresent cells
  (an object: its cell); empty sets are deleted.
- **Units and items in the index** (G3a): `units_at`, `items_at`, `entities_at` (per-cell id sets, separate dicts
  `_ucells`, `_icells`; `add_unit/remove_unit/move_unit`, `add_item/remove_item`). **Units never touch the
  static block layer** (DECISION, as the exe: the static layer comes from terrain and objects only,
  `FUN_00554626`; the live layer's unit stamps, `FUN_0055be86`, are dynamic blocking = phase H).
- **Block layer** (`World.block`, read-only (h, w) uint8), per cell in this order:
  terrain base from the raw tile (dirt 0x2000, Mountain, water -> 1, `passability.terrain_base`);
  a section 3 object -> 5; the 8-cell border -> 0x1F (`FUN_00554626`, `FUN_00553b30`);
  then the structure that *holds* the cell: solid bit `|= 5`, free `&= 0xFA`
  (`FUN_00550a96`). A structure holds a cell by registering (`FUN_005599df`): present cells
  in row-major order, the first already-held cell ends the registration (first wins,
  CONFIRMED, map.md part 4). Heights never enter (CONFIRMED).
- **Local recompute**: `add_object`, `remove_object`, `move_object` redo the registration of the
  group of overlapping structures touching the old and new footprint cells and refresh only
  those cells; `rebuild_block()` is the from-scratch reference (tested equal after every step
  and for every campaign map). A failed add (duplicate id, anchor outside the map) changes nothing.
- **Units** (`Unit`, fields named after the exe's Creature, [unit-struct §2](unit-struct.md)): `id, type_id, owner,
  x, y` (cell) `+ sub_x, sub_y` (1/256, 128 = centre), `facing` (mover angle byte, 0 up, clockwise, draw direction
  `>> 4`), `action` (`"idle"`), `action_start_tick`, `hp, hp_max, uid, server_id, human, behaviour, move_type, face,
  squad, group, known`. HP: file override else data.bin `healthMax`; a human with `hp == max_hp` resets to the default
  (`0x562013`); difficulty scaling is off by default (mode 2) and implemented for modes 1 / 3 via `from_map(difficulty=)` ([ai §10.1](ai.md#101-difficulty-tweak-fun_00561bf9-0x561e20-0x561f0b-confirmed)). **Facing**: the file has none; `from_map(facing=None)` gives each unit
  `0x40 + rand(128)` like the creature constructor (CONFIRMED), the random draw replaced by a hash of the uid
  (DECISION: deterministic); `facing=int` fixes the angle (E5 uses `0x80`). Players: `Player(id, colour, name,
  flags, money, relations, human)`, human = record 1.
- **Ground piles** (`Item`): section 8 groups no unit's `group` links to; groups on one cell merge (gold added,
  items stacked, CONFIRMED `FUN_0052ab07`), so 19 groups are 17 piles in the install.
- **Unknown or odd units**: unknown types (no units.reg sprite file or no data.bin record) stay with `known=False`
  and are listed in `report.unknown_units` (none in the install); an owner that is not a player is a `ValueError`.
  `report.units_on_blocked` counts units whose cell the static layer blocks for their movement type: **9** in the 46
  maps. The exe server never creates them (`FUN_00510089` called with radius 0 at map load tries only the file cell
  and deletes the unit on failure, CONFIRMED); the client copy `FUN_004a449c` uses the file position, so they stay
  as inert phantoms (INFERRED). The engine keeps and draws them. Four units start at HP 0 (file `hp` 0, max default): a
  walker stays at HP 0 as a corpse for good, a flyer or ghost dies on tick 1 (CONFIRMED `0x50f1b9`-`0x50f24b`,
  `0x50fecb`); no behaviour yet, they idle.
- **Simulation** (G3a, H1, H3): `Simulation.step` runs the systems (orders, selection, then [movement](simulation.md)) and
  advances `world.tick`; units stay in `idle` with `action_start_tick = 0` until ordered, so animation time (`world.tick - action_start_tick`) comes from the simulation and
  never from the render clock (tested at 30 and 60 fps render rates).
- **`World.from_map(map, assets, facing=None)`**: structures in record order, then section 3 cells of the loaded
  window, then players, units, piles; unknown types go to `world.report.unknown` (entity kept, `known=False`). `dump_json()` /
  `dump_hash()` are the deterministic form used by `world-dump` and `tests/golden.json`
  (regenerate with `tools/update_golden.py`).
- `AssetCache.databin()` and `objects_reg()` supply the stats and the object ids (no pygame).

Open: see [open-questions](../open-questions.md#rendering-and-engine).

## Open questions

- Scroll: answered in G3b (whole cell per tick, border rule, 8-cell clamp; ui-layout §5). The view's exact
  "centre on unit" call is not wired (`(unit.x >> 8) - W/2`, no height term, CONFIRMED earlier).
- Renderer speed (`tools/bench_render.py`, map 32 with fog, hero start, headless; ms per frame, draw list + `draw_frame`):

  | case | 640x480 before | after | 1024x768 before | after |
  |---|---|---|---|---|
  | still | 13.5 | 7.4 | 31.0 | 15.2 |
  | densest view (5 / 9 units) | 19.7 | 8.2 | 53.5 | 26.5 |
  | scrolling (3 px right, 2 px up per frame), mean | 26.6 | 14.1 | 57.7 | 25.8 |
  | scrolling, worst frame | 58 | 23 | 99 | 46 |

  What changed (all pixel-identical, parity tests in `tests/test_lighting.py` and `tests/test_engine_composite.py`): the fog pass is
  planned (`lighting.fog_plan` / `apply_fog_plan_rgb`: black quads become one AND mask, flat half rectangles go through byte tables,
  only the gradient pixels are gathered; the plan was 20 ms per scrolled frame, now ~4 ms); `TerrainView.composite` builds the 32
  columns of a cell as 2-D arrays (0.79 -> 0.23 ms per cell, `composite_reference` is the old form); `SurfaceCache.prewarm` builds the
  ring of cells around the view for 4 ms after each frame (the play loop), so a scroll no longer builds a row inside a frame; shadows
  use one byte table; `_objects` caches the per-frame sizes and anchors. Draw list: 2.4 ms still, ~6 ms in the densest 1024 view
  (about 300 map objects in the window); the rest of the dense frame is ~470 shadow blends and ~1100 blits. Remaining frame time at 1024x768
  was above 30 fps only in the densest views (35 ms): `SparseMask.indices` now remembers the flat framebuffer indices per screen position (24 positions
  per sprite entry), so a still camera pays the index arithmetic of the ~470 shadow blends and ~100 half overlays once (dense 1024x768: 34.8 -> 26.5 ms mean, worst frame about 34 ms; scrolling
  gains nothing, ~25.8 ms). The dynamic light map (lights.py) adds nothing measurable on this map (no lit structure in view).
  Round 3 (still pixel-identical; `test_cached_frame_equals_uncached`, goldens): `SurfaceCache.layer` caches the whole terrain layer
  of a frame (~900 cells = 900 blits + lookups) as one surface keyed by the items' cell / phase / light / screen x, `cy` and the pixel
  format, so a still camera does one blit (a scroll misses and pays one extra 1024x768 copy; a surface of another pixel format is 2x slower
  to fill, hence `like=` the frame); `_objects` memoises each object's `DrawItem`s on the world (key: entity, frame, camera, light row,
  shadow angle, options; at most 4096 entries), so a still camera rebuilds nothing. Measured, same machine, A/B interleaved, ms
  (list + draw, 1024x768): still 14.1-15.5 -> 11.0-11.6; densest (9 units, ~500 shadows, ~250 objects) 25.9-26.1 -> 19.3-20.3
  (list 6.0 -> 2.4); scrolling unchanged (25.2-26.3 -> 26.2-27.7: every object misses the memo, +0.5 ms of list).
  Shadow batching was tried and dropped: the two shadows of an object overlap each other (the pixel is darkened twice, in order), so a run
  has to be split or merged into a combined mask with a per-pixel table (`pair mask`, built and measured); the blends cost ~10 us for the
  mean 570 covered pixels, i.e. per pixel not per call, and the merged form was 3-6 ms slower per dense frame (2-D table gather).
  A word-arithmetic shade (`(v & 0xFF00FF) * m >> 4`) is equal but slower below ~1000 pixels than the byte table. Remaining dense
  frame: ~500 shadow blends (~7 ms), ~250 sprite blits, ~250 half overlays, fog pass.
  Round 4, the static-scene cache (`engine/backend_pygame/scene.py`, `SceneMemo` on `Caches`; pixel-identical, `tests/test_engine_scene.py`):
  the pre-fog image of a frame (terrain, then the draw list in order) is kept after each frame. The next frame is that image shifted by the camera
  step, with only the **dirty rectangles** redrawn: the strips that scrolled in plus the box (old place and new place) of every terrain cell and
  draw item that is not in both frames. Items are identified by their content with the position in world pixels (`ix + sx`) and `depth`, so a
  moved camera still matches; terrain cells by (col, row, phase, lit). A dirty rectangle is rebuilt from black: every cell and item whose box
  touches it is drawn in list order, output clipped (blits through the surface clip, shadow / half / alpha through a clip mask). Why that is
  exact: outside the rectangles the same items cover each pixel in the same order (the sort key `depth` is part of the identity, so matched items
  keep their relative order) over the same terrain, and an item that is animated, lit by a changed light (`light_row`, terrain `lit`), moved,
  new or gone is by definition unmatched, so its old and new boxes (shadows: the sheared box, `shadow_offsets`) are redrawn along with everything
  overlapping them; a dynamic sprite over a static one is therefore redrawn on top in the right order. Full redraw instead (and the memo is rebuilt)
  when: debug overlays are in the list, the terrain version / frame size / sprite cache / bar cap changed, the camera moved by a frame or more,
  more than 48 rectangles or 45 % of the frame are dirty. A frame identical to the last (same camera pixel, nothing dirty, same fog bits) reuses
  the fogged output copy and costs one blit. Everything is skipped with `Caches(scene=False)` (the reference the tests compare against).
  The fog pass (`fog_plan` + apply) still runs on every scrolled or changed frame; the plan (~6.7 ms at 1024x768) is now shared by all vertical
  offsets of one origin cell (round 5 below; a transposed running sum was measured slower and dropped). `tools/bench_render.py` gained the "live" rows
  (world running: units walk, objects and water animate, the hero walking) and `--no-scene`. Measured, same machine, ms (list + draw, mean;
  before = `--no-scene`):

  | case | 640x480 before | after | 1024x768 before | after |
  |---|---|---|---|---|
  | still | 5.5 | 2.0 | 12.3 | 4.0 |
  | densest view | 6.1 | 2.2 | 20.7 | 5.8 |
  | scrolling | 13.8 | 10.6 | 27.2 | 21-22 |
  | still, world running | 6.4 | 6.1 | 11.9 | 11.5 |
  | scrolling, world running | 16.1 | 14.8 | 29.8 | 27.5 |

  The live rows gain little because a large animated structure sprite (about 200x130 px) near the hero is dirty on most ticks and its
  rectangle merges with the neighbours; scrolling is now bounded by the fog plan (6.7 ms) and the draw list (3.4 ms). A camera-independent
  object memo was not done (it needs the items shifted per frame, as slow as building them). Next, if needed: a fog plan reusable across
  vertical offsets (needs the exe's per-quad cull test proved invariant) or re-fogging only the dirty rectangles.
- Round 5, fog plan shared across vertical offsets (`render.draw_fog_pass(.., phase)`, `tests/test_engine_scene.py::test_shared_fog_plan_...`): the
  quads' screen y are `world y - iy`, so within one origin cell (`iy >> 5`) the plan of offset `p = iy & 31` is the plan of offset 0 shifted by
  `p` rows. A pixel's blend rows depend only on the quads covering it and their draw order (the layers only keep that order, black absorbs),
  not on the clip or the layer numbering, so one plan is built for the canonical frame (`vy + p`, 32 rows taller, whole quads kept) and applied
  to a padded copy of the frame (copy in at row `p`, apply, copy back, ~0.7 ms). The key is (fog levels, `vy + p`, cols, rows, size): it misses
  only when the fog bits or the origin cell change (and once more for the `rows` a size changes at p = 0). Pixel-identical to the plan of the
  exact offset (tested on map 32 fog/relief at three sizes, every offset of two origin cells, hit and miss). Measured (same machine, mean ms
  list + draw, 30 frames; before = round 4): 1024x768 scrolling 20.5 -> 17.5, scrolling with the world running 22.6 -> 20.0; 640x480 scrolling
  12.0 -> 9.8, live 13.2 -> 11.5; still rows unchanged (the plan was already reused). Re-fogging only the dirty rectangles was **not** done:
  the fog quads sit at `x = 32 c` on the screen (`fog_runs`, no `ix`), so the fogged output of a horizontal scroll is not the shifted previous
  output and only a pure vertical scroll could reuse it; the apply (quantise 1.9 ms + layers ~1.3 ms at 1024x768) stays whole-frame.
  Round 5, the real play loop and the C blends (`engine/native/blend.c`, loaded like the planner, `ALLODS2_NATIVE=0` forces numpy; parity
  `tests/test_blend_native.py`): the benchmarks above time `draw_frame` only; `window.run` headless (map 32, 1024x768, hero start, clock
  unthrottled) showed a still camera paying a **full redraw on every tick frame that moves most animated objects** (about 30 % of the frames):
  on those frames 1000+ of ~1250 items change their animation frame, the unmerged dirty boxes cover ~98 % of the screen (~75 % even when
  cut to the pixels that differ between the old and new frame of each item), so no dirty-rectangle logic can win and the full redraw itself
  has to be cheap. Shadow bytes through a memoised byte-index array + `take` (18 -> 12 us per shadow), then the shadow and half-overlay
  blends in C (4-5 us per call, nearly all ctypes argument overhead; the clipped patch path gains most). Real loop, ms per frame
  (mean / frames over 33 ms): scrolling 29.7 / 264 of 539 -> 18.3 / 37; still 15.1 / 92 -> 9.7 / 4.
  Also in the play loop: `gc.freeze()` after the load (a gen-2 pass over the loaded world paused one frame ~30 ms; raising the GC thresholds
  instead gave fewer but longer pauses, 14-25 ms, and was dropped), and `TerrainView.phase_grid` + `TerrainItem` as a `NamedTuple` (terrain items
  1.25 -> 0.32 ms per frame). Fight on map 73 (bench_fight setup injected into the real loop, 1024x768): still 11.6 ms mean / 0 frames over 33 ms,
  scrolling 17.8 / 6 of 739; numpy blends instead of C: 13.4 and 13 frames over 33 ms (still). What remains is the ~25 ms full redraw of a tick
  frame (about 1200 items through `draw_items`: per-item `SpriteCache.get` key, a blit or a C call each) and the per-frame Python of
  `SceneMemo.compose` / `_dirty` (~1.5 ms); the next step would be one C call per frame over a packed item list.
- Removing a structure (CONFIRMED, REA): the unregister `FUN_0055995a` (per cell: record lookup, structure slot `+0x54038 := 0`, `FUN_00550a53`
  rebuild, `FUN_00550966` restore when no other record content remains) runs over **every present cell without an owner test**, driven by
  `FUN_00559aaf`, whose only caller is the structure base destructor `FUN_005200bd` (guarded by the path finder global `0x670e48`; reached only
  through the deleting-destructor vtable slots). A neighbour's cell in the footprint is freed and never re-registered; the engine's
  `World.remove_object` re-registers (equals a rebuild). **No structure object is deleted during a mission (CONFIRMED)**, so the quirk has no visible effect
  and is not modelled. The building list is `[server+0x7c]` (class ctor `0x52bf45`, append `0x52c1be`); its only remove-and-delete is `0x53cd40` (the deleting
  destructor through vtable slot 1, flag 1: `0x543630` / `0x543660` of the vtables `0x5d12a8` / `0x5d12e8`), called only by the delete-all loop `0x53ca60`.
  That loop has two callers: `FUN_004f03e9` (`0x4f042c`), called only by the end-of-mission routine `FUN_004ebd5f` (`0x4ec056`), and `FUN_004f02a0`
  (`0x4f0397`), called by the server teardown `FUN_004ec3be` (`0x4ec4ca`, with the path finder global already 0) and the exit destructor `0x4f0246`.
  The per-tick loop `0x52c17c` only calls the tick slot (`+0x14`), and every other user of the list looks up or reads.
