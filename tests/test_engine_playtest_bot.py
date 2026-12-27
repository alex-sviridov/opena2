"""The playtest goals and the bot (docs/superpowers/specs/2026-12-27-playtest-automation-design.md 2, step 2): the backward search as data, the bot's orders, its
rules.  Synthetic worlds always run; map 32 won by orders alone needs the install."""

import pytest

from allods2.formats import scenario as S
from engine import objective as O
from engine import session
from engine.playtest import goals as G
from engine.playtest import runner
from engine.playtest.bot import Bot
from engine.sim import AttackUnit, MoveUnits, Simulation, triggers as T
from engine.world import DEAD

from helpers import GFS, needs_data
from test_engine_ai import run
from test_engine_triggers import const, rec, script, setup, trig

WIN = rec(4, 1)                                              # instant 4: Force "Mission Complete" state
KILL_A = [rec(5, 1, (S.K_UNIT, 2)), const(2, 0)]            # check 1: unit 2 alive?; check 2: constant 0
NEAR_A = [rec(6, 1, (S.K_UNIT, 1), (S.K_UNIT, 2)), const(2, 3)]                  # the distance of the hero (uid 1) to unit 2
UNKNOWN = [rec(10, 1, (S.K_PLAYER, 2), (S.K_PLAYER, 1)), const(2, 0)]           # check 10: the relation between two players: no orders for it


def play(sc, ticks, bot=None, **kw):
    w, sim, h, a, b = setup(sc, **kw)
    bot = bot or Bot(1)
    for _ in range(ticks):
        sim.step(bot.commands(w))
        if T.result(w):
            break
    return w, sim, h, a, b, bot


def test_goals_name_the_kind_of_every_unmet_pair_and_nothing_once_it_holds():
    w, sim, h, a, b = setup(script([WIN], KILL_A, [trig(((1, 2),), [1], name="end")]))
    run(sim, 8)                                            # the first script pass is at tick 6
    t, goals, stuck = G.next_goals(w, w.script)
    assert t.name == "end" and [g.kind for g in goals] == ["kill_unit"] and goals[0].pred(0) and not goals[0].pred(1)
    a.hp = -30                                             # killed: removed at the end of its dying time
    run(sim, 160)
    assert a.state == DEAD and G.next_goals(w, w.script)[1] == [] and T.result(w) == "won"


def test_the_search_is_read_only_and_the_oracle_keeps_its_edits():
    w, sim, h, a, b = setup(script([WIN], KILL_A, [trig(((1, 2),), [1])]))
    run(sim, 8)
    before = w.dump_hash()
    G.next_goals(w, w.script)
    assert w.dump_hash() == before
    r = O.run("syn", world=w)                                # the oracle turns the same goal into a world edit
    assert r["result"] == "won" and r["edits"] and "kill unit" in r["edits"][0][3], r


def test_a_goal_unit_to_kill_is_attacked_once_in_sight_and_the_mission_is_won_by_orders():
    w, sim, h, a, b, bot = play(script([WIN], KILL_A, [trig(((1, 2),), [1])]), 3000)
    assert T.result(w) == "won" and a.state == DEAD
    assert any(c.__class__.__name__ in ("AttackUnit", "MoveUnits") for _, c in sim.log), "orders only"


def test_the_bot_only_reads_the_world_and_never_draws_from_its_rng():
    w, sim, h, a, b = setup(script([WIN], KILL_A + NEAR_A[:1], [trig(((1, 2),), [1])]))
    bot = Bot(5)
    run(sim, 8)
    for _ in range(600):
        sim.step()
        before, rng = w.dump_hash(), w.rng.state
        bot.commands(w)
        assert w.dump_hash() == before and w.rng.state == rng
    assert bot.log, "the bot decided something"


def test_a_goal_without_orders_ends_as_stuck_and_names_the_check():
    w, sim, h, a, b, bot = play(script([WIN], UNKNOWN, [trig(((1, 2),), [1])]), 400)
    assert "unknown (check 10" in bot.stuck and T.result(w) is None


def test_the_fight_rule_only_takes_foes_at_war_with_the_player():
    w, sim, h, a, b = setup(script([WIN], KILL_A, [trig(((1, 2),), [1])]))
    friend = w.units[b.id]
    friend.owner = 3                                         # player 3 is at peace with player 1 in this world
    w.players[1].relations = (18, 1, 0) + (0,) * 13
    bot = Bot(1)
    assert [u.id for u in bot.foes(w)] == [a.id]


def test_an_order_is_not_repeated_before_the_group_pass_lets_it_begin():
    """An attack order starts at the next group pass (tick & 15 == 6); a new one every 8 ticks would restart it for ever (map 32, seed 3)."""
    w, sim, h, a, b = setup(script([WIN], KILL_A, [trig(((1, 2),), [1])]))
    bot = Bot(1)
    sent = []
    for _ in range(80):
        cmds = bot.commands(w)
        sent += [c for c in cmds if isinstance(c, (AttackUnit, MoveUnits))]
        sim.step(cmds)
    attacks = [c for c in sent if isinstance(c, AttackUnit)]
    assert attacks and len(attacks) <= 80 // 24 + 1, len(attacks)


@needs_data
@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5, 6])
def test_map_32_is_won_by_orders_alone_without_immortality(seed):
    r = runner.run_one("32", seed, ticks=6000, player="bot")
    assert r.outcome == "won" and not r.findings, (r.outcome, r.tick, r.findings, r.note)


@needs_data
def test_the_oracle_and_the_bot_read_the_same_goals_on_map_32():
    w, _ = session.build_game("32", GFS, seed=1, vision=True)
    sim = runner.make_sim(w)
    run(sim, 40)
    t, goals, _ = G.next_goals(w, w.script)
    assert [g.kind for g in goals] == ["kill_unit"] and t.name == "Swordsman alive ?"
