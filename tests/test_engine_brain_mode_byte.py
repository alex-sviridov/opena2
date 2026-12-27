"""The Brain mode is one byte (unit-struct 8): a move order replaces the idle look-around mode 0xb, so a computer unit that was looking round and gets
a move command (a script's group command) walks, and a human walker that meets it does not wait for a unit that never moves.  Synthetic worlds, always run."""

from engine.sim import AttackUnit, MoveUnits, Simulation
from test_engine_ai import hero, run, unit, world


def test_a_move_command_ends_the_look_around_mode_and_the_unit_walks():
    w = world()
    m = unit(w, 2, 20, 24, 2, 1, hp=500)
    m.set_mode(look=True)                                       # Brain mode 0xb: an idle computer unit (Stop(ai=True), FUN_0056afd9)
    sim = Simulation(w)
    sim.step([MoveUnits(2, (m.id,), (30, 24))])
    assert m.mode_go and not m.mode_look                        # FUN_0056d032 writes the mode byte 1 (CONFIRMED asm 0x56d14e)
    run(sim, 160)
    assert (m.x, m.y) == (30, 24)


def test_the_group_pass_restart_of_a_move_replaces_the_look_mode_too():
    w = world()
    m = unit(w, 2, 20, 24, 2, 1, hp=500)
    sim = Simulation(w)
    sim.step([MoveUnits(2, (m.id,), (30, 24))])
    m.set_mode(look=True, go=True)                              # a stale look flag beside the move mode
    run(sim, 16)                                                # the group pass (tick & 15 == 6) writes mode 1 again (FUN_0056c8af)
    assert m.mode_go and not m.mode_look
    run(sim, 160)
    assert (m.x, m.y) == (30, 24)


def test_a_human_walker_is_not_held_by_a_computer_unit_that_was_given_a_move_order_while_looking_round():
    w = world()
    h = hero(w, 1, 20, 24)
    m = unit(w, 2, 24, 24, 2, 1, hp=500)
    m.set_mode(look=True)
    sim = Simulation(w)
    sim.step([MoveUnits(2, (m.id,), (24, 30)), MoveUnits(1, (h.id,), (28, 24))])
    run(sim, 300)
    assert (m.x, m.y) == (24, 30)
    assert (h.x, h.y) == (28, 24)                               # before the fix the hero waited for a "walking" unit that never stepped


# --- every other writer of the mode byte replaces it as a whole ---------------------------------------------------------------------------------
# Table in docs/engine/simulation.md 11.2d: the exe writes `brain+8` at 54 places; each engine place below mirrors one of them.

from engine.sim import combat, gear, spells, structures                    # noqa: E402
from engine.sim import movement as mv                                      # noqa: E402
from spell_helpers import spell_table                                      # noqa: E402

MODES = ("mode_go", "mode_attack", "mode_look", "mode_cast", "mode_cell", "mode_follow", "mode_pick", "mode_loot", "mode_use")


def held(u):
    return [m for m in MODES if getattr(u, m)]


def stale(w, uid=2, x=24):
    """A computer unit that was looking round (mode 0xb) and has a second mode flag set beside it: the state a writer that forgot the look flag left."""
    m = unit(w, uid, x, 24, 2, 1, hp=500)
    m.set_mode(look=True)
    return m


def test_set_mode_is_the_whole_byte():
    w = world()
    m = unit(w, 2, 24, 24, 2, 1)
    for flag in MODES:
        setattr(m, flag, True)
    m.set_mode(pick=True)
    assert held(m) == ["mode_pick"]
    m.set_mode(use=True)
    assert held(m) == ["mode_use"]
    m.set_mode()
    assert held(m) == []


def test_the_attack_order_is_mode_0_and_the_executor_writes_mode_5_over_the_look_around():
    w = world()
    h = hero(w, 1, 20, 24)
    m = stale(w)
    sim = Simulation(w)
    sim.step([AttackUnit(2, (m.id,), h.id)])                    # FUN_0056d1be: order 3, `brain+8 := 0` (0x56d221)
    assert held(m) == []
    run(sim, 20)                                                # the group pass (tick & 15 == 6): FUN_0056acc8 writes mode 5 (0x56ae5c)
    assert held(m) == ["mode_attack"]


def test_the_attack_refresh_replaces_a_stale_go_and_look():
    w = world()
    h = hero(w, 1, 20, 24)
    m = unit(w, 2, 24, 24, 2, 1, hp=500)
    m.order, m.target = mv.ATTACK_ORDER, h.id
    m.set_mode(go=True)
    m.mode_look = True
    combat.refresh_attack(w, m)
    assert held(m) == ["mode_attack"]


def test_stand_and_the_posts_are_mode_0():
    w = world()
    for k, setter in enumerate((mv.set_stand, mv.set_guard, mv.set_still, mv.set_retreat, mv.fail_stop)):
        m = stale(w, 2 + k, 24 + k)
        m.mode_go = m.mode_cell = True
        setter(w, m)
        assert held(m) == [], setter.__name__


def test_the_pickup_refresh_writes_mode_7_on_the_sack_and_mode_1_on_the_way():
    w = world()
    m = unit(w, 2, 24, 24, 2, 1, hp=500)
    m.set_mode(look=True)
    m.pick_cell = (24, 24)
    gear.refresh_pickup(w, m)                                   # FUN_0056c8da: on the cell mode 7 (0x56c91b)
    assert held(m) == ["mode_pick"]
    m.mode_look = True
    m.pick_cell = (30, 24)
    gear.refresh_pickup(w, m)                                   # else FUN_0056c8af: mode 1
    assert held(m) == ["mode_go"]


def test_the_cast_orders_are_mode_0_and_their_refreshes_write_8_and_9():
    w = world()
    w.spell_table = spell_table()
    h = hero(w, 1, 20, 24)
    m = stale(w)
    m.mode_go = True
    spells.set_cast(w, m, h, spells.Wrapper(1))                 # FUN_0056d3e6: mode 0
    assert held(m) == []
    m.mode_look = m.mode_go = True
    spells.refresh_cast(w, m)                                   # FUN_0056c72b: mode 8 (0x56c7b0)
    assert held(m) == ["mode_cast"]
    m.mode_look = True
    spells.set_cell_cast(w, m, (26, 24), spells.Wrapper(1))     # FUN_0056d446: mode 0
    assert held(m) == []
    m.mode_look = m.mode_go = True
    spells.refresh_cell(w, m)                                   # FUN_0056969c: mode 9 (0x5696ac)
    assert held(m) == ["mode_cell"]


def test_the_use_refresh_writes_mode_15():
    w = world()
    m = stale(w)
    m.mode_go = True
    m.use_dest = (25, 24)
    m.use_goal = (25, 24)
    structures.refresh_use(w, m)                                # FUN_0056af23: mode 0xf (0x56af33)
    assert held(m) == ["mode_use"]


def test_the_playtest_check_names_a_unit_that_holds_two_modes():
    from engine.playtest import checks
    w = world()
    m = unit(w, 2, 24, 24, 2, 1)
    assert not [f for f in checks.Checks(w).findings(w) if f[0].startswith("modes")]
    m.mode_go = m.mode_look = True
    assert [f for f in checks.Checks(w).findings(w) if f[0].startswith("modes")]
