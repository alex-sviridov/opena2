"""Automated playtests (docs/superpowers/specs/2026-12-27-playtest-automation-design.md): play a campaign map by commands alone and look for what breaks.

`checks` = invariants and stuck detection, `monkey` = seeded random valid commands, `runner` = one run, many runs in processes, the table.  A player is any
object with `commands(world) -> list` (the monkey now, the bot later).  No pygame here."""

TICKS_PER_SECOND = 16           # game speed 4, the default (docs/engine/simulation.md 1)


def immortal_system(world, commands):
    """`--immortal` (the oracle's refill, engine/objective.py): every living unit of the human player is at full HP after every step.  A system of the run, so
    the session records the option (`immortal`) and `replay` appends the same system."""
    for u in world.units.values():
        if u.owner == 1 and u.hp > 0:
            u.hp = u.hp_max
