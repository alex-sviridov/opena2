"""The playtest goals and the bot (docs/superpowers/specs/2026-12-27-playtest-automation-design.md 2, step 2): the backward search as data, the bot's orders, its
rules.  Synthetic worlds always run; map 32 won by orders alone needs the install."""

from allods2.formats import scenario as S
from engine import objective as O
from engine import session
from engine.playtest import goals as G
from engine.playtest import runner
from engine.playtest.bot import Bot
from engine.sim import AttackUnit, MoveUnits, triggers as T
from engine.world import DEAD

from helpers import GFS, needs_data
from test_engine_ai import hero, run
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
def test_map_32_is_won_by_orders_alone_without_immortality_over_several_seeds():
    """The bot has no cheat and no refill: a lone level-20 fighter must kill the brigands and then catch the swordsman, who walks to (71, 13) once the brigands are down to two
    (the swarm of the script, a unit that was looking round walks since the Brain mode is one byte, simulation 11.2d): 3 of the first 8 seeds are won, the others end in
    "we are late" (fail cause 5) or in a lost fight, never in a finding."""
    results = [runner.run_one("32", seed, ticks=6000, player="bot") for seed in range(1, 9)]
    assert all(not r.findings and r.outcome in ("won", "lost") for r in results), [(r.seed, r.outcome, r.findings) for r in results]
    assert sum(r.outcome == "won" for r in results) >= 2, [(r.seed, r.outcome, r.tick) for r in results]


@needs_data
def test_the_oracle_and_the_bot_read_the_same_goals_on_map_32():
    w, _ = session.build_game("32", GFS, seed=1, vision=True)
    sim = runner.make_sim(w)
    run(sim, 40)
    t, goals, _ = G.next_goals(w, w.script)
    assert [g.kind for g in goals] == ["kill_unit"] and t.name == "Swordsman alive ?"


@needs_data
def test_compare_exits_1_for_a_run_that_was_won_before_and_is_not_now(tmp_path, capsys):
    from engine.__main__ import main
    base = tmp_path / "base.csv"
    base.write_text("map,seed,mode,result,tick,hero_deaths\n32,3,normal,won,2900,0\n")
    out = str(tmp_path / "out")
    assert main(["playtest", "--maps", "32", "--seeds", "3", "--ticks", "200", "--jobs", "1", "--out", out, "--compare", str(base)]) == 1       # 200 ticks: not won now
    text = capsys.readouterr().out
    assert "won-before / not-now: map 32 seed 3 normal: won at tick 2900, now ticks at tick 200" in text
    assert main(["playtest", "--maps", "32", "--seeds", "3", "--ticks", "6000", "--jobs", "1", "--out", out + "2", "--compare", str(base), "--write-baseline", str(tmp_path / "new.csv")]) == 0
    assert (tmp_path / "new.csv").read_text().splitlines()[0] == "map,seed,mode,result,tick,hero_deaths" and ",normal,won," in (tmp_path / "new.csv").read_text()


MOVE_A = rec(6, 2, (S.K_CONST, 4), (S.K_X, 22), (S.K_Y, 40), (S.K_GROUP, 1))      # instant 6, group command 4 (move): squad 1 walks to (22, 40)
A_AT_POINT = [rec(7, 1, (S.K_UNIT, 2), (S.K_X, 22), (S.K_Y, 40)), const(2, 3), rec(6, 3, (S.K_UNIT, 1), (S.K_UNIT, 3))]      # unit 2 within 3 of (22, 40); hero to unit 3


def test_a_unit_only_the_script_moves_is_fetched_through_the_trigger_that_moves_it():
    """"Orc to Orakul" (map 103): the pair asks for a unit that is not the party's; a group command sends it once the hero stands next to unit 3."""
    sc = script([WIN, MOVE_A], A_AT_POINT, [trig(((1, 2),), [1], ops=(5,)), trig(((3, 2),), [2], ops=(5,))])
    w, sim, h, a, b = setup(sc)
    w.players[1].relations = (18, 0, 0) + (0,) * 13
    assert [t.position for t in G.movers(w.script, [a])] == [1] and G.movers(w.script, [h]) == []
    bot = Bot(1)
    for _ in range(4000):
        sim.step(bot.commands(w))
        if T.result(w):
            break
    assert T.result(w) == "won" and max(abs(a.x - 22), abs(a.y - 40)) <= 3
    assert any("through trigger 1" in text for _, rule, text in bot.log), bot.log[:6]
    assert 1 in G.executed(w.script) or 2 in G.executed(w.script)


A_NEAR_POINT = [rec(7, 1, (S.K_UNIT, 2), (S.K_X, 22), (S.K_Y, 40)), const(2, 3)]      # unit 2 within 3 of (22, 40)


def test_a_foreign_unit_that_nothing_moves_and_that_does_not_follow_is_met_first():
    """"Xara near her tower" (map 63): the unit joins the party only when a hero meets it and the script's talk trigger runs; the party goes to the unit, not to the cell.
    Once it follows a hero of the party (order 0x11 or 8, leader a hero) the party walks on to the cell and the unit comes along."""
    w, sim, h, a, b = setup(script([WIN], A_NEAR_POINT, [trig(((1, 2),), [1], ops=(5,))]))
    run(sim, 8)
    bot = Bot(1)
    goal = G.next_goals(w, w.script)[1][0]
    assert goal.kind == "reach_point"
    plan = bot.plan(w, goal, bot.party(w))
    assert plan == {"cell": (a.x, a.y), "ok": 1}
    a.order, a.leader = 0x11, h.id
    assert bot.plan(w, goal, bot.party(w))["cell"] == (22, 40)


def test_the_time_of_a_fight_that_hurts_its_foe_is_not_a_stall_of_the_walk():
    """The stall clock (`best`) restarts at every decision in which a foe went down to a new low: a party that met a monster every 200 ticks used to explore for ever (maps 100 / 103);
    a fight that hurts nothing (the immortal wall of squirrels, map 71) does not hold it."""
    w, sim, h, a, b = setup(script([WIN], KILL_A, [trig(((1, 2),), [1])]))
    bot = Bot(1)
    bot.best = (5, 0)
    bot.lows[a.id] = a.hp                                          # the foe was seen at this health before
    bot.commands(w)
    assert bot.fighting and not bot.hurt and bot.best == (5, 0)    # in reach, nothing lost: the clock runs
    a.hp -= 3
    bot.commands(w)
    assert bot.hurt and bot.best == (5, w.tick)                    # hurt deeper than ever: the clock restarts


def test_a_foe_that_loses_points_between_two_decisions_is_being_hurt_whatever_it_regenerates():
    """Map 103: the goal ogre heals 15 points per 64 ticks and the stoned mage's fire arrow does 17 now and then, so the ogre never went below its first deep low again: the stall clock and
    the futility clock (`FUTILE`: the foe is left alone) took a fight that wore it down for no progress.  A loss since the last decision counts, the old low or not."""
    w, sim, h, a, b = setup(script([WIN], KILL_A, [trig(((1, 2),), [1])]))
    bot = Bot(1)
    bot.best = (5, 0)
    bot.lows[a.id] = a.hp - 10                                     # an old, deeper low: the foe has regenerated since
    bot.commands(w)
    assert bot.fighting and not bot.hurt and bot.best == (5, 0)    # first sight at this health: nothing lost
    bot.engaged[a.id] = (w.tick - 100, a.hp)
    a.hp -= 3                                                      # above the old low, below the last decision
    bot.commands(w)
    assert bot.hurt and bot.best == (5, w.tick) and bot.engaged[a.id] == (w.tick, a.hp)
    a.hp += 2                                                      # regenerates between two decisions: no loss, no progress
    bot.commands(w)
    assert not bot.hurt


def test_the_walk_to_the_goal_is_timed_afresh_when_an_exploring_walk_is_over():
    """Map 42 (fitted party): the party reached the dragon once (route 4), went exploring, and every later decision on the way back was a stall because the old closest approach can not be beaten
    from far away: it explored for 15,000 ticks.  When the exploring walk is over the record is dropped, the clock runs from where the party stands."""
    w, sim, h, a, b = setup(script([WIN], KILL_A, [trig(((1, 2),), [1])]))
    bot = Bot(1)
    w.tick = 4000
    bot.best, bot.best_cell, bot.best_route, bot.best_near = (2, 3000), (40, 24), 2, 2        # an earlier visit
    bot.explore_to = ((25, 24), 3400)                                                          # the exploring walk of 600 ticks ago (EXPLORE_MAX is 480)
    out = bot.act(w, [h], {h.id: h}, [], {"cell": (40, 24), "ok": 1})
    assert bot.explore_to is None and bot.best[1] == 4000 and bot.best[0] > 2 and bot.best_route == bot.best[0]
    assert out and isinstance(out[0], MoveUnits)                                                # and the walk to the goal goes on


def test_a_unit_that_stands_on_the_sack_of_the_goal_steps_aside_for_the_carrier():
    """Map 103 seed 1: the mage dropped the stone and stayed on its cell, the carrier stood next to it for 4,000 ticks (the cell is held), until the stuck detector."""
    w, sim, h, a, b = setup(script([WIN], KILL_A, [trig(((1, 2),), [1])]))
    mage = hero(w, 4, 40, 24)
    bot = Bot(1)
    party = [h, mage]
    out = bot.act(w, party, {u.id: u for u in party}, [], {"cell": (40, 24), "pickup": (40, 24), "carrier": h})
    assert len(out) == 1 and isinstance(out[0], MoveUnits) and out[0].unit_ids == (mage.id,)
    assert max(abs(out[0].cell[0] - 40), abs(out[0].cell[1] - 24)) in (2, 3) and out[0].cell != (mage.x, mage.y)
    assert bot.act(w, party, {u.id: u for u in party}, [], {"cell": (40, 24), "pickup": (40, 24), "carrier": h}) is not None      # not repeated at once
    assert any("steps off the sack" in t for _, _, t in bot.log)


@needs_data
def test_an_item_the_script_gave_a_hero_has_a_pack_index_for_the_hand_over():
    """Map 103: the stone sits in `carried` of a hero that still has the template's strings (`pack` is empty); the item commands work on the template's loadout, so the bot looks the
    item up in the pack the hero's window shows (`Bot.backpack`), else the hand-over (drop, pick up) never began and the run ended `stuck`."""
    w, _ = session.build_game("103", GFS, seed=1, vision=True)
    hero = next(u for u in w.units.values() if u.owner == 1 and u.stats.name == "Fighter_Hero")
    hero.carried = hero.carried + (0xE57,)
    assert not hero.pack and not hero.equipment
    pack = Bot.backpack(w, hero)
    assert [i for i, it in enumerate(pack) if it.code & 0xFFFF == 0xE57], pack
