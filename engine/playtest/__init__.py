"""Automated playtests (docs/superpowers/specs/2026-12-27-playtest-automation-design.md): play a campaign map by commands alone and look for what breaks.

`checks` = invariants and stuck detection, `monkey` = seeded random valid commands, `runner` = one run, many runs in processes, the table.  A player is any
object with `commands(world) -> list` (the monkey now, the bot later).  No pygame here."""

TICKS_PER_SECOND = 16           # game speed 4, the default (docs/engine/simulation.md 1)


IMMORTAL_HP = 20000             # the pool of an immortal unit (a signed 16-bit word holds it): the party of a late map dies to one volley of a whole squad's casts, more than its own maximum


def immortal_system(world, commands):
    """`--immortal` (the oracle's refill, engine/objective.py): every living unit of the human player, and the units a defeat trigger watches (an escort or a group the player is
    meant to keep alive, `goals.watched`), is at full HP after every step, with a pool of `IMMORTAL_HP` (a volley of one step may exceed the maximum of a fresh
    party, and a unit killed in the step cannot be refilled).  A system of the run, so the session records the option (`immortal`) and `replay` appends the same one."""
    world.hp_floor = IMMORTAL_HP                                    # a recompute (level-up, equipment) keeps the pool (`gear.recompute`)
    script = world.script
    if script is not None and not hasattr(script, "_guarded"):
        from engine.playtest import goals
        script._guarded, script._guard_players = goals.watched(script)    # not part of `Script.dump`: only a cache of this run
    players = script._guard_players if script is not None else ()
    for u in world.units.values():
        if (u.owner == 1 or u.owner in players) and u.hp > 0:
            if u.hp_max < IMMORTAL_HP:
                u.hp_max = IMMORTAL_HP
            u.hp = u.hp_max
    for u in script._guarded if script is not None else ():
        if u.owner != 1 and u.owner not in players and u.hp > 0:
            if u.hp_max < IMMORTAL_HP:
                u.hp_max = IMMORTAL_HP
            u.hp = u.hp_max
