"""L10e-B: mission saves, `World` <-> `game%d.sav` with the loaded flag 1 (engine/missionsave.py; docs/engine/save.md, docs/formats/saves.md 7).

Invariants (game files, skipped without the install): save -> load -> N ticks == N ticks without a save (world-dump hash and the full engine state), mid-fight with
spells, effects, carriers, corpses, piles and fog; save -> load -> save is byte-identical; a mission-start save restarts the mission; the objective oracle still wins
after a mid-mission reload; a save without the engine extension (the original's) loads through the stream.  The codec tests are synthetic and always run."""

import json
import zlib
from collections import Counter

import numpy as np
import pytest

from allods2.formats import saves as S
from allods2.formats import serverblocks as B
from allods2.formats import serverstream as SS
from engine import missionsave as M
from engine import world as W
from engine.rng import Rng

from helpers import GFS, needs_data


# --- the generic state codec (always) -----------------------------------------------------------------------------------------------------------

def roundtrip(obj, unit_type=None):
    d = json.loads(json.dumps(M.Encoder().enc(obj)))
    return M.Decoder(unit_type).dec(d)


def test_codec_keeps_tuples_dicts_sets_bytes_arrays():
    v = {"a": (1, 2, (3,)), (4, 5): [None, True, "x"], "s": {3, 1}, "b": bytearray(b"\x00\xff"), "c": Counter({("k", 1): 2}),
         "n": np.arange(6, dtype=np.uint16).reshape(2, 3)}
    back = roundtrip(v)
    assert back["a"] == (1, 2, (3,)) and back[(4, 5)] == [None, True, "x"] and back["s"] == {1, 3}
    assert back["b"] == bytearray(b"\x00\xff") and isinstance(back["b"], bytearray) and back["c"] == Counter({("k", 1): 2})
    assert back["n"].dtype == np.uint16 and (back["n"] == v["n"]).all()


def test_codec_shares_dataclass_objects_and_keeps_frozen_ones():
    u = W.Unit(1, 2, 1, 5, 6)
    u.effects = [W.Effect(3, 1, 2, 4, 5, caster=9)]
    back = roundtrip({"units": {1: u}, "again": [u, u], "rng": Rng(77)})
    assert back["again"][0] is back["again"][1] is back["units"][1]
    assert back["units"][1].effects[0] == u.effects[0] and back["rng"].state == 77
    assert back["units"][1].mover.turn_rate == u.mover.turn_rate and back["units"][1].fx == u.fx


def test_codec_refuses_what_it_cannot_save():
    with pytest.raises(TypeError):
        M.Encoder().enc(object())


def test_the_rng_state_rides_in_the_tail_of_the_debug_block():
    """DECISION (saves.md 7): the stream has no RNG word (6.11); the engine's LCG state is the last 8 bytes of the 400-byte debug block."""
    s = SS.ServerStream(loaded=1, mission=SS.Mission())
    import struct
    dbg = bytearray(SS.DEBUG_SIZE)
    struct.pack_into("<II", dbg, SS.DEBUG_SIZE - 8, M.RNG_MAGIC, 0xDEADBEEF)
    s.debug = bytes(dbg)
    back = SS.ServerStream.parse(s.pack())
    assert struct.unpack_from("<II", back.debug, SS.DEBUG_SIZE - 8) == (M.RNG_MAGIC, 0xDEADBEEF) and back.debug[:SS.DEBUG_SIZE - 8] == bytes(SS.DEBUG_SIZE - 8)


def test_fog_runs_round_trip():
    class F:
        pass
    w = F()
    w.fog = np.zeros((4, 5), np.uint16)
    w.fog[1, 2:4] = 0x8000
    w.fog[3, :] = 0xC000
    first, runs = M.fog_runs(w)
    assert first == 0 and sum(runs) == 20
    out = np.zeros((4, 5), np.uint16)
    M.apply_fog_runs(out, first, runs)
    assert ((out >> 15) == (w.fog >> 15)).all()


def test_client_state_carries_the_engine_blob_through_the_reg_tree():
    st = S.ClientState(in_battle=1, engine=bytes(range(256)) * 7 + b"abc")
    tail = S.ClientTail.new("d", st)
    back = S.parse_tail(S.pack_tail(tail), 0)
    assert back.state.engine == st.engine and back.state.in_battle == 1
    assert S.ClientState().engine == b"" and S.ClientTail.new("d").state.engine == b""


# --- scenarios on the install ---------------------------------------------------------------------------------------------------------------------

def fight(name="73", seed=3):
    """The party of map `name` dropped next to the nearest hostile unit, the mage with every spell: a schedule of casts and attacks."""
    from engine import objective as O
    from engine.session import build_game
    from engine.sim import AttackUnit, CastSpell
    w, a = build_game(name, seed=seed, vision=True)
    heroes = [u for u in w.units.values() if w.players[u.owner].human]
    mage = next((u for u in heroes if u.mana_max > 0), heroes[0])
    mage.spellbook = sum(1 << n for n in range(1, 30))
    mage.mana = mage.mana_max = 900
    foes = [u for u in w.units.values() if u.owner != 1 and O.at_war(w, 1, u.owner) and u.hp > 0]
    foe = min(foes, key=lambda f: (f.x - mage.x) ** 2 + (f.y - mage.y) ** 2)
    for i, h in enumerate(heroes):
        O._adjacent(w, h, foe.x, foe.y, radius=3 + i)
        h.hp = h.hp_max = max(h.hp_max, 400)
    free = next((mage.x + dx, mage.y + dy) for dx in (1, -1, 2, -2) for dy in (0, 1, -1) if not w.blocked(mage.x + dx, mage.y + dy) and not w.units_at(mage.x + dx, mage.y + dy))
    near = sorted(foes, key=lambda f: (f.x - mage.x) ** 2 + (f.y - mage.y) ** 2)[:6]
    sch = {1: [AttackUnit(1, (h.id,), near[0].id) for h in heroes if h is not mage],
           2: [CastSpell(1, (mage.id,), 25, cell=free)], 60: [CastSpell(1, (mage.id,), 27, cell=(mage.x, mage.y))],
           90: [CastSpell(1, (mage.id,), 6, cell=(near[0].x, near[0].y))], 130: [CastSpell(1, (mage.id,), 2, cell=(near[1].x, near[1].y))],
           170: [CastSpell(1, (mage.id,), 3, cell=(near[2].x, near[2].y))], 200: [CastSpell(1, (mage.id,), 1, target_id=near[3].id)],
           240: [CastSpell(1, (mage.id,), 20, target_id=heroes[0].id)]}
    return w, a, sch


def make_sim(w):
    from engine.sim import Simulation
    return Simulation(w, triggers=True, vision=True)


def run(sim, sch, n):
    for _ in range(n):
        sim.step(sch.get(sim.world.tick, ()))


def state_json(w):
    return json.dumps(M.capture(w), sort_keys=True, separators=(",", ":"))


def reload(w, a, **kw):
    data = M.world_to_save(w, **kw).pack()
    return M.world_from_save(data, a), data


@needs_data
@pytest.mark.parametrize("save_at", [0, 37, 100, 171, 250, 420])
def test_resume_equals_no_save_in_a_fight(save_at):
    """Map 73, the mage casts Shield / Summon / Poison Cloud / Fire Ball / Wall of Fire / Fire Arrow / Bless while the party fights: carriers, cell effects, effect lists,
    corpses and piles exist by the later save ticks."""
    w, a, sch = fight()
    sim = make_sim(w)
    run(sim, sch, save_at)
    lm, data = reload(w, a)
    w2 = lm.world
    assert lm.exact and w2.dump_hash() == w.dump_hash() and state_json(w2) == state_json(w)
    sim2 = make_sim(w2)
    for _ in range(200):
        cmds = sch.get(w.tick, ())
        sim.step(cmds)
        sim2.step(cmds)
    assert w2.dump_hash() == w.dump_hash()
    assert state_json(w2) == state_json(w)                         # every engine field, not only the dump


@needs_data
def test_the_fight_exercises_what_the_task_names():
    w, a, sch = fight()
    sim = make_sim(w)
    seen = set()
    for _ in range(420):
        sim.step(sch.get(w.tick, ()))
        seen |= {n for n, ok in (("carrier", w.carriers), ("cell_fx", w.cell_fx), ("effect", any(u.effects for u in w.units.values())), ("corpse", w.corpses),
                                 ("pile", w.items), ("fog", w.fog is not None), ("summon", any(u.master for u in w.units.values())),
                                 ("cell_trap", w.cell_effects)) if ok}
    assert seen >= {"carrier", "cell_fx", "effect", "corpse", "pile", "fog", "summon"}


@needs_data
def test_save_load_save_is_byte_identical():
    w, a, sch = fight()
    sim = make_sim(w)
    run(sim, sch, 150)
    lm, data = reload(w, a)
    assert M.world_to_save(lm.world).pack() == data


@needs_data
@pytest.mark.parametrize("name,ticks", [("86", 200), ("32", 300), ("40", 160), ("63", 100), ("10", 220)])
def test_resume_on_several_maps(name, ticks):
    from engine.session import build_game
    w, a = build_game(name, seed=2, vision=True)
    sim = make_sim(w)
    run(sim, {}, ticks)
    lm, data = reload(w, a)
    sim2 = make_sim(lm.world)
    run(sim, {}, 250)
    run(sim2, {}, 250)
    assert lm.world.dump_hash() == w.dump_hash() and state_json(lm.world) == state_json(w)
    assert M.world_to_save(lm.world).pack() == M.world_to_save(w).pack()


@needs_data
def test_every_campaign_map_resumes_exactly():
    """46 maps: 70 ticks, save, load, 40 more ticks: the dump hash and the re-save agree (the squads the script keeps awake, the build report, the party ...)."""
    import os
    from allods2.cli import campaign_maps
    from engine.session import build_game
    for p in campaign_maps(GFS):
        name = os.path.basename(p).rsplit(".", 1)[0]
        w, a = build_game(name, seed=1, vision=True)
        sim = make_sim(w)
        run(sim, {}, 70)
        lm, _ = reload(w, a)
        sim2 = make_sim(lm.world)
        run(sim, {}, 40)
        run(sim2, {}, 40)
        assert lm.world.dump_hash() == w.dump_hash(), name
        assert M.world_to_save(lm.world).pack() == M.world_to_save(w).pack(), name


@needs_data
def test_a_load_lists_a_unit_phased_in_twice_once():
    """`World.extra_entries` is not saved: the exe rebuilds the creature list from the players' units (`0x4ecb43`)."""
    from engine.missionsave import SCRIPT_STATE, STATE
    assert "extra_entries" not in STATE + SCRIPT_STATE
    w, a, _ = fight()
    w.extra_entries = [next(iter(w.units))]
    lm, _ = reload(w, a)
    assert lm.exact and lm.world.extra_entries == [] and list(lm.world.units) == list(w.units)


def test_the_selection_the_view_and_the_fog_bits_come_back():
    w, a, sch = fight()
    sim = make_sim(w)
    run(sim, sch, 60)
    hero = w.players[1].main_hero
    w.players[1].selection = (hero,)
    st = S.ClientState(view_x=1234, view_y=567, groups={1: [hero]}, spellbook_open=1)
    lm, data = reload(w, a, client_state=st)
    assert lm.client_state.view_x == 1234 and lm.client_state.groups == {1: [hero]} and lm.client_state.in_battle == 1
    assert lm.world.players[1].selection == (hero,)
    save = S.parse_save(data)
    first, runs = M.fog_runs(w)
    assert save.tail.state.fog_first_state == first and save.tail.state.fog_data == runs and sum(runs) == w.width * w.height
    assert (lm.world.fog == w.fog).all()


@needs_data
def test_a_mission_start_save_restarts_the_mission():
    """`game9999`: the state at the mission entry; loading it gives the world a fresh start gives (tick 0, the party at the drop cell)."""
    from engine.session import build_game
    w, a = build_game("86", seed=5, vision=True)
    data = M.world_to_save(w).pack()
    sim = make_sim(w)
    run(sim, {}, 120)                                               # the player plays on, then loads the restart save
    lm = M.world_from_save(data, a)
    fresh, _ = build_game("86", seed=5, vision=True)
    assert lm.world.tick == 0 and lm.world.dump_hash() == fresh.dump_hash()
    sim2, simf = make_sim(lm.world), make_sim(fresh)
    run(sim2, {}, 200)
    run(simf, {}, 200)
    assert lm.world.dump_hash() == fresh.dump_hash()


@needs_data
@pytest.mark.parametrize("name", ["86", "30", "93", "42", "10", "32"])
def test_the_objective_oracle_wins_after_a_mid_mission_reload(name):
    from engine import objective as O
    from engine.session import build_game
    w, a = build_game(name, seed=1)
    sim = make_sim(w)
    run(sim, {}, 96)
    lm, _ = reload(w, a)
    r = O.run(name, GFS, world=lm.world)
    assert r["result"] == "won", (r["result"], r["edits"], r["stuck"])


# --- the stream (the exe's view) --------------------------------------------------------------------------------------------------------------------

@needs_data
def test_the_stream_holds_players_groups_units_structures_piles_and_script():
    w, a, sch = fight()
    sim = make_sim(w)
    run(sim, sch, 250)
    save = M.world_to_save(w, description="x")
    st = SS.ServerStream.parse(save.stream)
    assert st.loaded == 1 and st.tick == w.tick and st.block == (w.tick + 1) >> 4
    assert {p.w04 for p in st.players} == set(w.players) and st.d20 == max(w.players) + 1
    assert all(p.b10 == bytes(8) and (p.d08 == 1 or not w.players[p.w04].human) for p in st.players)
    n = len(w.units) + len(w.corpses) + (len(w.script.phased) if w.script else 0)
    assert len(st.units) == n == len(st.container)
    assert len(st.mission.buildings) == sum(1 for o in w.objects.values() if o.kind != "object")
    assert len(st.mission.sacks) == len(w.items) and len(st.mission.effects) == len(w.carriers)
    assert st.mission.script.variables == tuple(w.script.values) and st.mission.script.fired_flags == tuple(w.script.fired)
    hero = next(u for p in st.players if p.human for u in p.units if u.hum is not None)
    mine = w.units[0x6000 + hero.base.d08]
    assert (hero.base.pos["cell_x"], hero.base.pos["cell_y"]) == (mine.x, mine.y) and hero.words[8] == mine.hp & 0xFFFF
    import struct
    assert struct.unpack_from("<II", st.debug, SS.DEBUG_SIZE - 8) == (M.RNG_MAGIC, w.rng.state)
    assert SS.ServerStream.parse(st.pack()).pack() == st.pack()


@needs_data
def test_a_save_without_the_extension_loads_through_the_stream():
    """The original's saves carry no engine blob: the world is rebuilt from the stream (units, orders, items, effects, groups, script values, fog), derived state
    (cell slots, effect masks, the compiled script) rebuilt; what the exe never stores (RNG, the script's pass counters, animation starts) takes its constructor value."""
    w, a, sch = fight()
    sim = make_sim(w)
    run(sim, sch, 150)
    save = M.world_to_save(w)
    state = save.tail.state
    state.engine = b""
    plain = S.SaveGame(save.stream, save.tail.with_state(state)).pack()
    lm = M.world_from_save(plain, a)
    w2 = lm.world
    assert not lm.exact and w2.tick == w.tick
    assert set(w2.units) == set(w.units) and set(w2.corpses) == set(w.corpses)
    for i, u in w.units.items():
        v = w2.units[i]
        assert (v.x, v.y, v.sub_x, v.sub_y, v.facing, v.hp, v.hp_max, v.mana, v.owner, v.order, v.state, v.brain_order) == \
               (u.x, u.y, u.sub_x, u.sub_y, u.facing, u.hp, u.hp_max, u.mana, u.owner, u.order, u.state, u.brain_order)
        assert [(e.id, e.kind, e.value, e.ticks) for e in v.effects] == [(e.id, e.kind, e.value, e.ticks) for e in u.effects]
        assert v.effect_mask == u.effect_mask and v.skills == u.skills and v.carried == u.carried and v.target == u.target
    assert w2.script.values == w.script.values and bytes(w2.script.fired) == bytes(w.script.fired)
    assert sorted((i.x, i.y, i.gold, i.codes) for i in w2.items.values()) == sorted((i.x, i.y, i.gold, i.codes) for i in w.items.values())
    assert [o.hp for o in w2.objects.values()] == [o.hp for o in w.objects.values()]
    assert w2.check_consistency() == []
    sim2 = make_sim(w2)
    run(sim2, sch, 150)                                              # it plays on
    assert w2.tick == w.tick + 150


@needs_data
def test_a_stream_only_load_still_reaches_the_objective():
    from engine import objective as O
    from engine.session import build_game
    w, a = build_game("86", seed=1)
    run(make_sim(w), {}, 96)
    save = M.world_to_save(w)
    state = save.tail.state
    state.engine = b""
    lm = M.world_from_save(S.SaveGame(save.stream, save.tail.with_state(state)).pack(), a)
    assert O.run("86", GFS, world=lm.world)["result"] == "won"


# --- the effective words and the bonus accumulators (saves.md 6.12) ----------------------------------------------------------------------------------

def geared_world():
    """A mission world whose first hero wears its loadout with attribute, skill, speed and protection modifiers and runs under Haste."""
    from dataclasses import replace
    from engine.sim import gear
    w, a, _ = fight()
    h = next(u for u in w.units.values() if w.players[u.owner].human and u.human)
    assert gear.ensure_loadout(w, h)
    slots = gear.slots_of(h)
    k = min(slots)
    slots[k] = replace(slots[k], mods=slots[k].mods + ((2, 7, 0), (3, 4, 0)))
    gear._store(h, slots)
    gear.recompute(w, h)
    return w, a, h


def stream_unit(st, u):
    return next(x for p in st.players for x in p.units if 0x6000 + x.base.d08 == u.id)


def without_blob(save):
    state = save.tail.state
    state.engine = b""
    return S.SaveGame(save.stream, save.tail.with_state(state)).pack()


@needs_data
def test_a_human_is_stored_with_effective_words_and_its_bonuses_apart():
    import struct
    from allods2.formats import progression as prog
    from allods2.formats import serverblocks as B
    from engine import savegame
    from engine.sim import combatstats, follow, movement
    from engine.sim.combat import combat_stats
    w, a, h = geared_world()
    st = combat_stats(w, h)
    base = tuple(prog.attributes(h.stats))
    assert st.attrs != base                                                     # the modifiers do change an attribute
    x = stream_unit(SS.ServerStream.parse(M.world_to_save(w).stream), h)
    assert tuple(x.words[0:4]) == st.attrs and struct.unpack_from("<4b", x.blk_d4) == tuple(e - b for e, b in zip(st.attrs, base))
    assert struct.unpack_from("<6h", x.blk_a6, 2) == savegame.effective_skills(h.skills, st.skill_bonus)
    assert struct.unpack_from("<6h", x.blk_114, 2) == tuple(h.skills)
    assert (x.words[6], x.words[7]) == (st.load, st.capacity)             # `FUN_0050f065` divides by the capacity
    assert x.words[4] == movement.unit_speed(h) and x.w_a0 == follow.mana_reserve(h) == 95 * h.mana_max // 100
    assert x.w_a4 & 0xFFFF == combatstats.human_sight_word(h, st)
    more = B.BLK_BE.decode(x.blk_d4[B.BLK_D4_ARMOUR:])
    assert (more["defence"], more["absorb"]) == (st.block_bonus.defence, st.block_bonus.absorb)
    d4 = B.BLK_D4.decode(x.blk_d4)
    assert (d4["tohit_bonus"], d4["dmg_min_bonus"], d4["dmg_max_bonus"]) == st.attack_bonus[:3]


@needs_data
def test_equipment_and_haste_count_once_after_a_load_through_the_stream():
    from allods2.formats import progression as prog
    from engine.sim import effects as FX, movement
    from engine.sim.combat import combat_stats
    w, a, h = geared_world()
    e = W.Effect(900, 6, 1, 5, 500)
    h.effects.append(e)
    FX._switch(w, h, e, 1)
    before = combat_stats(w, h)
    v = M.world_from_save(without_blob(M.world_to_save(w)), a).world.units[h.id]
    after = combat_stats(w, v) if v.combat is None else v.combat
    assert tuple(prog.attributes(v.stats)) == tuple(prog.attributes(h.stats)) and v.skills == h.skills
    assert (after.attrs, after.record, after.block) == (before.attrs, before.record, before.block)
    assert movement.unit_speed(v) == movement.unit_speed(h) and v.fx.speed == h.fx.speed


@needs_data
def test_the_player_words_of_a_mission_save():
    w, a, _ = fight()
    for p in SS.ServerStream.parse(M.world_to_save(w).stream).players:
        human = w.players[p.w04].human
        assert (p.w30, p.b41, p.d_a50, p.d_a5c) == (1 << (p.w04 & 15) if human else 0, int(human), 0, 95)


@needs_data
def test_the_party_options_of_every_player_survive_a_stream_only_load():
    w, a, _ = fight()
    for i, p in enumerate(w.players.values()):
        p.formation, p.autocast = i % 3, 8 + i
    save = M.world_to_save(w)
    for p in SS.ServerStream.parse(save.stream).players:
        i = list(w.players).index(p.w04)
        assert p.stats_block == bytes(0x1F) + bytes([(0, 2, 1)[i % 3], 8 + i]) + bytes(3)
    v = M.world_from_save(without_blob(save), a).world
    assert [(p.formation, p.autocast) for p in v.players.values()] == [(p.formation, p.autocast) for p in w.players.values()]


@needs_data
def test_the_cell_slots_hold_the_pointer_keys_of_their_carriers():
    """The exe looks every slot of a cell record up in the pointer map (`FUN_005596ff`): the value is the carrier's key, not its number (saves.md 6.12)."""
    w, a, _ = fight()
    w.carriers.append(W.Carrier(900, "area", 0, 0, 3, 1, centre=(10, 10), radius=2, mode=1, life=50, stamped=True))
    w.set_cell_fx(10, 10, 0, 900)
    w.set_cell_fx(11, 10, 2, 901)                               # a slot whose carrier is gone: written empty
    save = M.world_to_save(w)
    mission = SS.ServerStream.parse(save.stream).mission
    carrier = next(e for e in mission.effects if e.kind == "AreaEffect" and e.tail["h50"] == 50)
    recs = {k: B.CELL_RECORD.decode(raw) for k, raw in mission.map.records}
    rec, gone = recs[10 << 8 | 10], recs[10 << 8 | 11]
    assert carrier.base.w0c == 3 and carrier.base.ptr != 900
    assert (rec["slot0"], rec["slots_used"]) == (carrier.base.ptr, 1)
    assert (gone["slot2"], gone["slots_used"]) == (0, 0)
    assert M.world_from_save(save, a).world.cell_fx == w.cell_fx
    v = M.world_from_save(without_blob(save), a).world
    assert v.cell_fx == {(10, 10): [v.carriers[0].uid] + [None] * 5}        # the slot without a carrier stays empty: nothing would ever clear it


@needs_data
def test_carriers_come_back_from_the_stream():
    """Walls, clouds, fields and missiles are written as the exe's own classes and rebuilt without the extension; only the caster is lost, as in the exe
    (`+0x3c` is not serialised), and the level is any one with the same attack record (saves.md 6.12)."""
    from engine.sim import effects as FX, spells as sp
    w, a, _ = fight()
    mage = next(u for u in w.units.values() if u.mana_max == 900)
    foe = next(u for u in w.units.values() if u.owner != 1 and u.hp > 0)
    x, y = mage.x, mage.y
    for n, t, cell in ((3, None, (x + 6, y)), (6, None, (x, y + 7)), (7, None, (x - 7, y)), (9, None, (x + 7, y + 7)), (2, None, (x - 9, y - 9)), (17, None, (x, y - 6)), (20, foe, None)):
        FX.release(w, mage, w.spell_table.get(n), 40, t=t, cell=cell)
    w.carriers.append(W.Carrier(w.next_carrier_id(), "missile", mage.id, foe.id, 1, 40, 20, w.tick, True, (x * 256 + 128, y * 256 + 128), 20, (foe.x * 256 + 128, foe.y * 256 + 128)))
    for n in range(10):
        saved = M.world_to_save(w)
        assert {e.kind for e in SS.ServerStream.parse(saved.stream).mission.effects} <= {"PointEffect", "AreaEffect", "SpellTransport"}
        v = M.world_from_save(without_blob(saved), a).world
        assert len(v.carriers) == len(w.carriers)
        for c, d in zip(w.carriers, v.carriers):
            assert (d.kind, d.spell, d.ticks_left, d.hostile, d.aim, d.centre, d.radius, d.mode, d.life, d.stamped, d.direction, d.step) == \
                   (c.kind, c.spell, c.ticks_left, c.hostile, c.aim, c.centre, c.radius, c.mode, c.life, c.stamped, c.direction, c.step)
            assert d.caster is None and d.target == (c.target if c.centre is None else None)
            assert (d.effect.dump()[:5] if d.effect else None) == (c.effect.dump()[:5] if c.effect else None)
            if c.effect is None:
                s = w.spell_table.get(c.spell)
                assert sp.spell_record(s, d.level) == sp.spell_record(s, c.level)
            if c.kind == "field":
                assert d.born == c.born
        order = {c.uid: k for k, c in enumerate(w.carriers)}
        back = {c.uid: k for k, c in enumerate(v.carriers)}
        assert {c: [order.get(i) for i in s] for c, s in w.cell_fx.items()} == {c: [back.get(i) for i in s] for c, s in v.cell_fx.items()}
        assert (v.cost == w.cost).all() and v._fx_saved == w._fx_saved
        sp.carrier_system(w, [])
        w.tick += 1
    assert v.cell_fx and any(c.kind == "missile" for c in v.carriers)
    sim = make_sim(v)
    run(sim, {}, 400)                                            # they burn out and clear their slots
    assert not v.carriers and not v.cell_fx


@needs_data
def test_units_on_their_template_equipment_are_stored_with_its_items():
    from engine.sim import combatstats, gear
    w, a, _ = fight()
    before = state_json(w)
    st = SS.ServerStream.parse(M.world_to_save(w).stream)
    assert state_json(w) == before                                              # the writer does not touch the running world
    humans = [u for u in w.units.values() if u.human and not u.equipment]
    armed = [u for u in w.units.values() if not u.human and gear.template_loadout(w, u)[0]]
    assert humans and armed
    for u in humans + armed:
        x = stream_unit(st, u)
        equipped, _ = combatstats.template_gear(u.stats, w.item_table)
        want = {s: combatstats.item_code(r) for s, r in equipped.items()}
        assert [i.code if i else None for i in (x.weapon, x.second)] == [want.get(1), want.get(2)]
        assert x.words[5] == sum(r.stats.weight for r in equipped.values())     # `FUN_0050f065` ran at every equip, a monster's too
        if u.human:
            assert {k + 1: i.code for k, i in enumerate(x.hum.slots) if i} == want


@needs_data
def test_a_dead_unit_keeps_only_a_weapon_nobody_can_use():
    from engine.sim import gear
    w, a, _ = fight()
    human = next(u for u in w.units.values() if u.human and not w.players[u.owner].human)
    human.state = W.DEAD
    assert M._loadout(w, human) == ({}, [])
    natural = real = 0
    for u in w.units.values():
        weapon = None if u.human else gear.template_loadout(w, u)[0].get(gear.SLOT_WEAPON)
        if weapon is None:
            continue
        u.state = W.DEAD
        usable = gear.resolve(w.item_table, weapon).defn.fields.get("suitable_for", 0) != 0
        assert M._loadout(w, u) == ({} if usable else {gear.SLOT_WEAPON: weapon}, [])
        real, natural = real + usable, natural + (not usable)
    assert real


@needs_data
def test_an_undressed_hero_stays_undressed_after_a_load_through_the_stream():
    from engine.sim import gear
    w, a, h = geared_world()
    gear._store(h, {})
    h.pack = ()
    gear.sync_carried(h)
    gear.recompute(w, h)
    v = M.world_from_save(without_blob(M.world_to_save(w)), a).world.units[h.id]
    assert len(v.equipment) == gear.SLOT_COUNT and not gear.slots_of(v) and not v.pack


@needs_data
def test_a_unit_gone_for_good_that_the_script_names_still_counts_as_dead_after_a_reload():
    """A creature removed from every list (no corpse left) stays what the script's checks hold: a dead unit (check 6 reads 0xff, check 5 reads 0).  The compile of
    a load resolves units from the lists only, so the reloaded script lost them (playtest, map 20: the fork's check values differed 64 ticks after the save)."""
    from engine import objective as O
    from engine.session import build_game
    w, a = build_game("20", seed=3, vision=True)
    sc = w.script
    named = [x for c in sc.checks if c.type in (5, 6) for x in (c.unit, getattr(c, "second", None)) if x is not None and x.owner != 1]
    assert named, "map 20 has no such check"
    victim = named[0]
    victim.hp, victim.state = -10001, W.DEAD
    w.remove_unit(victim.id)
    w.corpses.pop(victim.id, None)
    assert victim.id not in w.units and victim.id not in w.corpses
    sim = make_sim(w)
    run(sim, {}, 40)
    lm, _ = reload(w, a)
    sim2 = make_sim(lm.world)
    run(sim, {}, 80)
    run(sim2, {}, 80)
    assert lm.world.script.values == w.script.values and lm.world.dump_hash() == w.dump_hash()
