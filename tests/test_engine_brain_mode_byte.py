"""The Brain mode is one byte (unit-struct 8): a move order replaces the idle look-around mode 0xb, so a computer unit that was looking round and gets
a move command (a script's group command) walks, and a human walker that meets it does not wait for a unit that never moves.  Synthetic worlds, always run."""

from engine.sim import MoveUnits, Simulation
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
