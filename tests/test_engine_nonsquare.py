"""Maps with width != height, wider and taller (docs/formats/map.md "Width != height"): loader, block layer, planner, vision, triggers, camera,
minimap, frame (synthetic, always run); a campaign map stretched along one axis at run time plays, saves and draws (needs the install)."""

import struct

import numpy as np
import pytest

from allods2 import vision as v
from allods2.common import campaign_maps, read
from allods2.formats import Map
from allods2.formats import scenario as S
from allods2.graphics import terrain as tr
from allods2.minimap import BORDER, minimap_size
from engine import missionsave as M
from engine import native
from engine.sim import MoveUnits, Simulation
from engine.sim import pathfinding as pf
from engine.sim import place
from engine.sim import triggers as T
from engine.ui import MinimapPanel
from engine.ui.layout import Layout
from engine.view import Camera, Minimap, MinimapGeometry
from engine.world import Player, World

from helpers import GFS, needs_data
from test_engine_ai import hero, run
from test_engine_minimap import table
from test_engine_triggers import INC_V70, rec, script, trig
from test_map import alm

SHAPES = [(120, 40), (40, 120)]
shapes = pytest.mark.parametrize("w, h", SHAPES, ids=["wider", "taller"])


def world(w, h):
    wd = World(np.zeros((h, w), np.uint16), np.zeros((h, w), np.int8), "syn", seed=1)
    wd._cost = np.full((h, w), 8, np.uint8)
    wd.players[1] = Player(1, 0, human=True, relations=(18,) + (1,) * 15)
    wd.players[2] = Player(2, 1, relations=(1, 18) + (0,) * 14)
    return wd


# --- loader and grids --------------------------------------------------------------------------------------------------------------

@shapes
def test_the_loader_keeps_rows_and_columns_apart(w, h):
    tiles = [tr.cell_value(2, 0, (x + 3 * y) % 8) for y in range(h) for x in range(w)]
    m = Map.parse(alm(w, h, tiles), "t.alm")
    assert (m.header.width, m.header.height) == (w, h)
    assert m.terrain.shape == m.block.shape == m.heights_i8.shape == (h, w)
    assert m.terrain[h - 1, w - 2] == tiles[(h - 1) * w + w - 2]
    assert m.heights_i8[3, 5] == np.int8((3 * w + 5 + 128) % 256 - 128)
    assert (m.block[8:-8, 8:-8] != 0x1F).all() and (m.block == 0x1F).sum() == w * h - (w - 16) * (h - 16)


# --- planner -----------------------------------------------------------------------------------------------------------------------

@shapes
@pytest.mark.parametrize("use_native", [False, True], ids=["python", "c"])
def test_paths_run_to_the_far_corner_round_a_wall(w, h, use_native, monkeypatch):
    if use_native and native.load_planner() is None:
        pytest.skip("native planner unavailable")
    if not use_native:
        monkeypatch.setattr(native, "planner", lambda: None)
    blocked = np.ones((h, w), bool)
    blocked[8:-8, 8:-8] = False
    if w > h:
        blocked[8:h - 9, 60] = True                                 # a gap only in the last playable row
        gap = (60, h - 9)
    else:
        blocked[60, 8:w - 9] = True
        gap = (w - 9, 60)
    grid = pf.PathGrid.from_arrays(blocked, np.full((h, w), 8, np.uint8))
    goal = (w - 9, 8) if w > h else (8, h - 9)
    r = pf.plan_static(grid, (8, 8), goal, human=True)
    assert r.found and r.end == goal and r.cells[-1] == goal and gap in r.cells
    assert not any(blocked[y, x] for x, y in r.cells)
    steps = [(8, 8)] + r.cells
    assert all(pf.chebyshev(a, b) == 1 for a, b in zip(steps, steps[1:]))


@shapes
def test_a_unit_walks_the_long_axis_and_orders_are_clamped_per_axis(w, h):
    wd = world(w, h)
    u = hero(wd, 1, 10, 10)
    sim = Simulation(wd)
    sim.step([MoveUnits(1, (u.id,), (w - 9, h - 9))])
    run(sim, 3000)
    assert (u.x, u.y) == (w - 9, h - 9)
    assert place.clamp(wd, 200, 200) == (w - 9, h - 9) and place.clamp(wd, 0, 0) == (8, 8)
    assert wd.blocked(w - 8, h - 9) and wd.blocked(w - 9, h - 8) and not wd.blocked(w - 9, h - 9)


# --- vision and the saved fog --------------------------------------------------------------------------------------------------------

@shapes
def test_sight_at_the_far_end_stays_in_the_map(w, h):
    hts = np.zeros((h, w), np.int8)
    mid = set(v.sight_mask(hts, w, h, w // 2, h // 2, 5 << 8))
    far = set(v.sight_mask(hts, w, h, w - 9, h - 9, 5 << 8))
    moved = {(x + w - 9 - w // 2, y + h - 9 - h // 2) for x, y in mid}
    assert far == {(x, y) for x, y in moved if x < w - 7 and y < h - 7} and (w - 9, h - 9) in far


@shapes
def test_fog_runs_round_trip(w, h):
    wd = world(w, h)
    fog = wd.fog = v.new_fog(w, h)
    assert fog.shape == (h, w)
    v.reveal(fog, [(w - 10, h - 12), (9, 9), (w - 1 - 8, 10)])
    first, runs = M.fog_runs(wd)
    assert sum(runs) == w * h
    back = v.new_fog(w, h)
    M.apply_fog_runs(back, first, runs)
    assert ((back & 0x8000) == (fog & 0x8000)).all()


# --- triggers ----------------------------------------------------------------------------------------------------------------------

@shapes
def test_a_box_and_a_circle_at_the_far_corner(w, h):
    x, y = w - 12, h - 12
    checks = [rec(3, 1, (S.K_UNIT, 1), (S.K_X, x), (S.K_Y, y), (S.K_INT, 2)), rec(S.CONSTANT, 2, (S.K_INT, 1)),
              rec(2, 3, (S.K_UNIT, 1), (S.K_X, x - 1), (S.K_Y, y - 1), (S.K_X, x + 1), (S.K_Y, y + 1))]
    wd = world(w, h)
    u = hero(wd, 1, 10, 10)
    wd.players[1].main_hero = u.id
    T.enable(wd, script([INC_V70], checks, [trig(((1, 2), (3, 2)), [2])]), strict=True)
    sim = Simulation(wd, triggers=True)
    run(sim, 40)
    assert wd.script.values[70] == 0
    sim.step([MoveUnits(1, (u.id,), (x, y))])
    run(sim, 3000)
    assert (u.x, u.y) == (x, y) and wd.script.values[70] == 1


# --- camera, minimap, frame ----------------------------------------------------------------------------------------------------------

@shapes
def test_camera_limits_are_per_axis(w, h):
    cam = Camera(640, 480, w, h, 1e9, 1e9, border=256)
    assert (cam.x, cam.y) == (w * 32 - 256 - 640, h * 32 - 256 - 480)
    cam.move_to(-5, -5)
    assert (cam.x, cam.y) == (256, 256)


@shapes
def test_minimap_size_centring_and_clicks(w, h):
    mm = Minimap(world(w, h), table())
    g = MinimapGeometry(w, h)
    pw, ph = minimap_size(w, h)
    assert (pw, ph) == (g.width, g.height) == (w - 16, h - 16)       # the zoom comes from the longer side (104 cells: 1 px per cell)
    cam = Camera(320, 192, w, h, 0, 0)
    assert mm.image(cam).shape == (ph, pw, 3)
    panel = MinimapPanel.from_layout(g, Layout.for_size(1024, 768))
    assert (panel.left, panel.top) == (864 + 72 - pw // 2, 82 - ph // 2)
    c, r = w - 20, h - 16
    px, py = g.cell_to_pixel(c, r)
    assert g.pixel_to_cell(px, py) == (c, r)
    assert panel.press(cam, panel.left + px, panel.top + py)
    assert (cam.x, cam.y) == (c * 32 - 160, r * 32 - 96)
    panel.release()
    miss = (panel.left + 5, panel.top + ph + 2) if w > h else (panel.left + pw + 2, panel.top + 5)
    assert not panel.press(cam, *miss)                               # beyond the short side
    assert mm.base.shape[0] - 1 + BORDER == h - 9


@shapes
def test_the_far_corner_of_a_frame_equals_render_3d(w, h, monkeypatch):
    pytest.importorskip("pygame")
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    from engine.view import TerrainView
    from test_engine_screenshot import reference, shot, synthetic
    _, terrain = synthetic()
    rng = np.random.default_rng(w)
    cells = np.array([[tr.cell_value(int(rng.integers(0, 13)), int(rng.integers(0, 4)), int(rng.integers(0, 8))) for _ in range(w)]
                      for _ in range(h)], np.uint16)
    wd = World(cells, rng.integers(0, 40, (h, w)).astype(np.int8))
    ref, top = reference(wd, terrain, 4)
    for x, y in ((1e6, 1e6), (0, 1e6), (1e6, 0)):
        rgb, cam = shot(TerrainView(wd, terrain), 400, 300, x, y, 4)
        assert (cam.ix, cam.iy) == (min(x, w * 32 - 400), min(y, h * 32 - 300))
        assert np.array_equal(rgb, ref[top + cam.iy:top + cam.iy + 300, cam.ix:cam.ix + 400])


# --- a stretched campaign map (install) ------------------------------------------------------------------------------------------------

def stretch(data, dx, dy):
    """The .alm bytes `data` with `dx` columns / `dy` rows inserted before the far border: copies of the last playable column / row, no objects."""
    head, _, count, _ = struct.unpack_from("<4I", data, 4)
    out, pos = bytearray(data[:head]), head
    for k in range(count):
        hdr = bytearray(data[pos:pos + 20])
        size, sid = struct.unpack_from("<2I", hdr, 8)
        body = data[pos + 20:pos + 20 + size + (16 if k == 0 else 0)]
        pos += 20 + len(body)
        if sid == 0:
            w, h = struct.unpack_from("<2I", body)
            body = struct.pack("<2I", w + dx, h + dy) + body[8:]
        elif sid in (1, 2, 3):
            a = np.frombuffer(body, "<u2" if sid == 1 else np.uint8).reshape(h, w)
            for axis, d in ((1, dx), (0, dy)):
                n = a.shape[axis]
                far = np.take(a, [n - 9] * d, axis) * (sid != 3)
                a = np.concatenate([np.take(a, range(n - 8), axis), far.astype(a.dtype), np.take(a, range(n - 8, n), axis)], axis)
            body = a.tobytes()
            struct.pack_into("<I", hdr, 8, len(body))
        out += hdr + body
    struct.pack_into("<I", out, 8, (w + dx) * (h + dy) * 4 + 72)
    return bytes(out)


@needs_data
@pytest.mark.parametrize("dx, dy", [(40, 0), (0, 40)], ids=["wider", "taller"])
def test_a_stretched_campaign_map_plays_saves_and_draws(dx, dy, tmp_path, monkeypatch):
    from engine.__main__ import main
    from engine.session import build_game
    src = next(p for p in campaign_maps(GFS) if p.lower().endswith("/32.alm"))
    path = tmp_path / "s.alm"
    path.write_bytes(stretch(bytes(read(src, GFS)), dx, dy))
    w, assets = build_game(str(path), seed=3, vision=True)
    assert (w.width, w.height) == (80 + dx, 80 + dy)
    sim = Simulation(w, triggers=True, vision=True)
    own = [u for u in w.units.values() if w.players[u.owner].human]
    start = [(u.x, u.y) for u in own]
    sim.step([MoveUnits(1, tuple(u.id for u in own), (w.width - 12, w.height - 12))])
    run(sim, 300)
    assert own and [(u.x, u.y) for u in own] != start
    data = M.world_to_save(w).pack()
    lm = M.world_from_save(data, assets)
    assert lm.exact and (lm.world.width, lm.world.height) == (w.width, w.height) and (lm.world.fog == w.fog).all()
    assert M.world_to_save(lm.world).pack() == data
    run(sim, 100)
    run(Simulation(lm.world, triggers=True, vision=True), 100)
    assert lm.world.dump_hash() == w.dump_hash()
    pytest.importorskip("pygame")
    from PIL import Image
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    shot, mini = tmp_path / "s.png", tmp_path / "m.png"
    assert main(["screenshot", str(path), str(w.width * 32), str(w.height * 32), str(shot), "--size", "320x200"]) == 0
    assert np.asarray(Image.open(shot).convert("RGB")).any()
    assert main(["minimap", str(path), str(mini)]) == 0
    assert Image.open(mini).size == minimap_size(w.width, w.height)
