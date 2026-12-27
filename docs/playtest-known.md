# Known playtest failures

Failures that `python -m engine playtest` finds and that the loop cannot or should not fix. A signature listed here is shown in the batch's table but does not
make the exit code 1. An entry needs a documented quirk of the original or a stated limit of the player, with the link to the spec; it is never added to turn a
batch green. Signatures are the ones `results.json` prints: an exception as `Type at file in function`, a check by its name. Maps: `*` or a comma list.

| signature | maps | reason | spec |
|---|---|---|---|
| `stuck: no goal, kill or new cell for # game minutes` | 41, 42 | The goal is a dragon, a flyer (move class 3); the fresh party is melee walkers (class 1, range 1) with no spell and no bow, and the attack matrix refuses a walker's attack on a flyer (`can_order_attack` is False for every unit, checked at the stuck state). The oracle kills it by an edit. | [combat 2.2](engine/combat.md) |
| `stuck: no goal, kill or new cell for # game minutes` | 81 | The astral elementals (the first group met) have defence 200: the level-20 fighter hits only on a roll of 90 or more (to-hit `skill 84 + roll > 200` never holds, 11 of 201 rolls), its 12-19 damage loses 12 to absorption and the resistances, the foes have 250 HP: the bot's hero deals about nothing in 40,000 ticks (`hits` of the run). | [combat 5.1](engine/combat.md) |
| `stuck: no goal, kill or new cell for # game minutes` | 93, 94, 95, 96 | The puzzle maps are solved by casts (Wall of Fire / Wall of Earth / Poison Clouds on checked cells, one or several casters; the tests solve each with scripted `CastSpell` commands); a fresh run has one fighter with no spell book, so the hero walks into the trap and is teleported back (map 93: `Fire teleport 0 check` fires at every pass from tick 3,782 on). | [effects 6.5](engine/effects.md), [structures 6](engine/structures.md) |

Not listed on purpose: the other maps the bot does not win (71, 75, 83, 90, 102, 110: elite groups of 256-512 HP the fresh party cannot hurt in the tick limit, not examined further; 52: a defeat trigger punishes passing guard 1 before the druid's talk, which the bot does not know; 53: the goal region is reachable only through a Teleport record that a later trigger creates; 72 and 76: puzzle chains that need more than 40,000 ticks; 77, 101 seed 2, 75 seed 1: lost fights); they stay failures (exit code 1) of an `--immortal` batch until the bot can play them or a reason is shown here.
