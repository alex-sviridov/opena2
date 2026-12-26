"""The `#` cheat commands that change the world (engine/sim/cheats.py, `FUN_004f3d68`): every command, the replies, record / replay, `+god` through a save."""

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from allods2.formats import itemdefs as I
from allods2.formats.unitstats import HUMAN, MONSTER, UnitType
from engine import session
from engine.sim import Cheat, gear, spells
from engine.sim.combat import bonus_armour, combat_stats
from engine.world import CheatReply, Item, Player, Unit, UNIT_ID_BASE
from gear_helpers import COMMON, code_of, human_template, table, world_with_hero
from helpers import needs_data

ALL = (0xFFFF,) * 8


def masked_table():
    """The synthetic table with class masks, two qualities and named materials (what the name search and the class test read)."""
    t = table()
    defs = [d if d.kind == I.SPECIAL else replace(d, masks=(0x8001, 0x8000)) for d in t.defs]
    defs.append(replace(t.of_kind(I.ARMOUR)[0], index=9, name="Soft Boots", masks=ALL))
    defs.append(replace(t.of_kind(I.SHIELD)[0], index=9, name="Wooden Small", masks=ALL))
    mats = ["Iron", "Leather", "Wood"] + ["-%d-" % i for i in range(3, 15)] + ["None"]
    return I.ItemTable(defs, [("Common", COMMON), ("Rare", COMMON)], [(m, COMMON) for m in mats], t.stats, t.spells)


class Templates(list):
    def lookup(self, human, server_id):
        return next((t for t in self if (t.kind == HUMAN) == bool(human) and t.server_id == server_id), None)


def monster(name="Squirrel", sid=20):
    f = dict(hp_max=30, mana_max=-1, turn_rate=8, movement_type=1, face=1, speed=10, defence=5, absorption=0, scan_range=5)
    return UnitType(MONSTER, sid, name, sid, 30, f, ("",) * 10, ())


def assets():
    man = replace(human_template(movement_type=1, face=1, hp_max=-1, gender=-1), name="Man_Sword", server_id=7)
    start = replace(human_template(movement_type=1, face=1, hp_max=-1, gender=1), name="Start_Lady", server_id=8)
    ts = Templates([monster(), man, start, replace(human_template(mage=True, movement_type=1, face=1, hp_max=-1, gender=-1), name="Man_Mage", server_id=9)])
    return SimpleNamespace(unit_stats=lambda: ts, unit_set=lambda t: object(), unit_types=dict)


def make(mage=False):
    w, u = world_with_hero(mage)
    w.players[1].name, w.players[1].main_hero = "Ann", u.id
    w.players[2] = Player(2, 1, name="Bob", relations=(1,) + (0,) * 15)
    w.players[3] = Player(3, 2, name="Cid", relations=(2,) + (0,) * 15)
    w.item_table, w.assets = masked_table(), assets()
    for k, owner in ((2, 2), (3, 3), (4, 1)):
        w.add_unit(Unit(UNIT_ID_BASE + k, 30, owner, 5 * k, 5, uid=k, hp=30, hp_max=30, stats=monster()))
    return w, u


def cheat(w, text):
    """The replies of one command, sent through the order system like the UI does."""
    from engine.sim.orders import orders_system
    del w.events[:]
    orders_system(w, [Cheat(1, text)])
    return [(e.sub, e.name) for e in w.events if isinstance(e, CheatReply)]


def test_create_gold_counts_like_the_exe():
    w, _ = make()
    assert cheat(w, "#create 500 gOLD") == [(7, "Ann")] and w.players[1].gold == 500
    assert cheat(w, "#create Gold") == [(7, "Ann")] and w.players[1].gold == 501
    assert cheat(w, "#create 0 Gold") == [(6, "Ann")] and w.players[1].gold == 501          # a count below 1 is no count: the name stays `0 Gold`


def test_create_files_an_item_in_the_pack():
    w, u = make()
    assert cheat(w, "#create 3 Potion Healing") == [(7, "Ann")]
    (it,) = u.pack
    assert (it.code, it.count) == (code_of("Potion Healing"), 3) and it.price > 0 and u.carried == (it.code,)
    assert cheat(w, "#create Sword {body=+2}") == [(7, "Ann")]
    sword = next(i for i in u.pack if i.code & 0xF1F == code_of("Sword"))
    assert sword.code >> 12 == 15 and sword.mods == ((2, 2, 0),)


@pytest.mark.parametrize("name", ["sword", "Nothing", "Rare Iron Sword", "potion healing"])
def test_create_fails_with_reply_6(name):
    """An unknown name (every compare but gold's is case-sensitive) or a quality / material the class mask refuses."""
    w, u = make()
    assert cheat(w, "#create " + name) == [(6, "Ann")] and u.pack == ()


def test_create_of_a_dead_hero_fails():
    w, u = make()
    u.death_seen = True
    assert cheat(w, "#create Gold") == [(6, "Ann")] and w.players[1].gold == 0


def test_find_item_follows_the_exe_text_cut():
    t = masked_table()
    code, _ = t.find_item("Iron Sword")
    assert (code.cls, code.index, code.quality, code.material) == (1, 1, 0, 0)
    assert t.find_item("Leather Boots")[0].index == 9                      # looked up as `Soft Boots`
    assert t.find_item("Wood Small Shield")[0].index == 9                  # ` Shield` cut, `Wooden ` in front
    assert t.find_item("Rare Sword")[0].quality == 1
    assert t.find_item("Sword Iron") is None                               # the word is not in front: the cut garbles the name (exe quirk)
    assert t.find_item("Quest Key")[0].cls == 14


def test_modify_self_god_and_army_god():
    w, u = make()
    other, ally = w.units[UNIT_ID_BASE + 4], w.units[UNIT_ID_BASE + 3]
    assert cheat(w, "#modify self +god") == [(7, "Ann")]
    b = bonus_armour(w, u)
    assert list(b.prot) == [100] * 6 and list(b.res) == [100] * 6 and combat_stats(w, u).block.res[1] >= 100 and not other.fx.any()
    fx = u.fx.dump()
    assert cheat(w, "#modify self +god") == [(7, "Ann")] and u.fx.dump() == fx      # sets, never adds
    assert cheat(w, "#modify army +god") == [(7, "Ann")] and other.fx.prot == [100] * 6 and other.fx.res == [100] * 6 and not ally.fx.any()


def test_god_overwrites_a_negative_bonus():
    w, u = make()
    u.fx.prot, u.combat = [-30] * 6, None
    cheat(w, "#modify self +god")
    assert list(bonus_armour(w, u).prot) == [100] * 6


def test_the_effect_dump_is_unchanged_without_resistances():
    from engine.world import EffectStats
    assert len(EffectStats().dump()) == 6 and not EffectStats().any()
    assert EffectStats(res=[1] * 6).dump()[6:] == [0, 0, [1] * 6] and EffectStats(res=[1] * 6).any()


def test_modify_spells_need_a_book_and_self():
    w, u = make()
    assert cheat(w, "#modify self +spells") == cheat(w, "#modify self +spell 3") == [] and not spells.known_mask(u)
    w, u = make(mage=True)
    u.spellbook = 1 << 1
    assert cheat(w, "#modify self +spell 5") == [(7, "Ann")] and u.spellbook == 1 << 1 | 1 << 5
    assert cheat(w, "#modify self +spell 900") == [(7, "Ann")] and u.spellbook == 1 << 1 | 1 << 5
    assert cheat(w, "#modify army +spells") == [] and u.spellbook == 1 << 1 | 1 << 5
    assert cheat(w, "#modify self +spells") == [(7, "Ann")] and u.spellbook == spells.BOOK_BITS
    assert cheat(w, "#modify self +knowledge") == cheat(w, "#modify all +god") == []


def new_units(w, text):
    had = set(w.units)
    assert cheat(w, text) == []
    return [u for i, u in w.units.items() if i not in had]


def test_summon_monsters_and_humans():
    w, h = make()
    got = new_units(w, "#summon 3 Squirrel")
    assert len(got) == 3 and all((u.owner, u.type_id, u.behaviour, u.human) == (1, 30, 0, False) for u in got)
    assert all(max(abs(u.x - h.x), abs(u.y - h.y)) <= 3 for u in got) and len({(u.x, u.y) for u in got} | {(h.x, h.y)}) == 4
    assert len({u.order_group for u in got}) == 3 and w.players[1].main_hero == h.id
    (m,) = new_units(w, "#summon Man_Sword.f3")
    assert m.human and m.face == 3 and m.stats.gender == 1 and m.hp == m.hp_max > 0 and m.type_id == 3
    assert new_units(w, "#summon Dragon") == [] == new_units(w, "#summon squirrel")


def test_summon_heroes():
    w, _ = make()
    assert [u.type_id for u in new_units(w, "#summon 4 hero Man_Sword")] == [0x21]            # one only
    assert [u.type_id for u in new_units(w, "#summon hero Start_Lady")] == [0x22]
    (m,) = new_units(w, "#summon Hero_Mage.f2")                                              # `Man_` goes in front
    assert (m.type_id, m.face, m.name) == (0x24, 2, "Unknown") and m.mana == m.mana_max > 0
    assert m.equipment == (gear.EMPTY,) * gear.SLOT_COUNT


def test_summon_without_a_hero_does_nothing():
    w, _ = make()
    w.players[1].main_hero = 0
    assert new_units(w, "#summon Squirrel") == []


@pytest.mark.parametrize("text", ["#killall", "#kill all"])
def test_kill_all_takes_the_enemies(text):
    w, u = make()
    assert cheat(w, text) == [(7, "Ann")]
    assert w.units[UNIT_ID_BASE + 2].hp == -50 and w.units[UNIT_ID_BASE + 3].hp == 30 and u.hp > 0


def test_kill_a_player_by_name():
    w, _ = make()
    assert cheat(w, "#kill cheaters") == cheat(w, "#kill bob") == []
    assert cheat(w, "#kill Cid") == [(7, "Cid")]                          # the answer names the victim
    assert w.units[UNIT_ID_BASE + 3].hp == -50 and w.units[UNIT_ID_BASE + 2].hp == 30


def test_pickup_all():
    w, u = make()
    w.add_item(Item(1, 2, 2, gold=40, codes=(code_of("Quest Key"),)))
    w.add_item(Item(2, 40, 40, codes=(code_of("Potion Healing"),)))
    assert cheat(w, "#pickup all") == [(7, "Ann")]
    assert not w.items and w.players[1].gold == 40 and sorted(i.code for i in u.pack) == sorted((code_of("Quest Key"), code_of("Potion Healing")))


@pytest.mark.parametrize("text", ["#", "#create", "#Create Gold", "#kick Bob", "#locate Bob", "#show latency", "#nonsense"])
def test_everything_else_is_silent(text):
    w, _ = make()
    before = json.dumps(w.dump(), sort_keys=True, default=str)
    assert cheat(w, text) == [] and json.dumps(w.dump(), sort_keys=True, default=str) == before


def test_a_cheat_is_recorded_and_replays_the_same():
    cmd = Cheat(1, "#summon 2 Squirrel")
    assert session.decode_command(json.loads(json.dumps(session.encode_command(cmd)))) == cmd
    from engine.sim import Simulation
    hashes = []
    for _ in range(2):
        w, _ = make()
        sim = Simulation(w)
        for text in ("#summon 2 Squirrel", "#modify self +god", "#killall", "#create 2 Potion Healing"):
            sim.step([Cheat(1, text)])
        for _ in range(20):
            sim.step()
        assert UNIT_ID_BASE + 2 not in w.units or w.units[UNIT_ID_BASE + 2].death_seen
        hashes.append(w.dump_hash())
    assert hashes[0] == hashes[1]


@needs_data
def test_god_survives_a_mission_save_through_the_stream():
    from engine import missionsave as M
    from test_engine_missionsave import geared_world, without_blob
    w, a, h = geared_world()
    foe = next(u for u in w.units.values() if not u.human)
    from engine.sim.combat import set_bonus_armour
    for u in (h, foe):
        set_bonus_armour(w, u, [100] * 6, [100] * 6)
    v = M.world_from_save(without_blob(M.world_to_save(w)), a).world
    for u in (h, foe):
        x = v.units[u.id]
        assert list(bonus_armour(v, x).prot) == [100] * 6 and list(bonus_armour(v, x).res) == [100] * 6
        assert combat_stats(v, x).block == combat_stats(w, u).block
