# Automated playtests: design

Status: approved in a reduced scope (2026-12-27); step 1 of section 5 built (sessions, runner, checks, monkey; README "Automated playtests"), the loop of section 6 built, step 2 built (`goals.py`, `bot.py`, the baseline `docs/playtest-baseline.csv` and `playtest --compare`; results in section 7). Out of scope by the user's decision: comparison with the original game, runs through the window,
towns, input recording, a bug-mark key.

## 1. Purpose

Find what breaks when a map is really played, without a player. Today `engine/objective.py` makes the win conditions true by world edits (kill,
teleport, give item, HP refilled), so "won, tick 32" says the script can end, not that orders can get there.

Success: one command plays the campaign maps by orders alone and prints a table (won / lost / stuck / crash / broken); every failure leaves a
session that `python -m engine replay` reproduces.

## 2. Structure

`engine/playtest/`, no pygame:

- `goals.py`: the backward search of `objective._plan`, returning goals (kill group / unit, reach point, bring unit, carry item, take sack, set switch).
  `objective.py` turns a goal into an edit and keeps its results; the bot turns the same goal into orders.
- `bot.py`: goal + world -> commands. Never edits the world. Its dice are its own, seeded by the run, never `World.rng`.
- `monkey.py`: seeded random valid commands of every class but `Cheat`.
- `checks.py`: invariants and stuck detection.
- `runner.py`: one run; many runs in processes with a time limit; the table.

**Bot rules**, first match wins, every 8 ticks: heal or retreat when HP is low; fight foes in sight that are at war with the party; pick up near
loot when it is quiet; go to the goal together; explore when the goal cannot be reached. DECISION: the goal comes from the script (a player reads
the briefing), foes are seen only through the fog. `--immortal` gives the party (and the units a defeat trigger watches) a pool of `IMMORTAL_HP` = 20,000 HP refilled after every step (`World.hp_floor` keeps a level-up from shrinking it): it separates a lost fight from an impossible mission.

**Checks**: no exception or ERROR log line; HP, mana, gold and coordinates in bounds; occupancy agrees with positions; every item has one owner;
save, load and continue gives the hash of the uninterrupted run; stuck = no goal, kill or new cell for 3 game minutes. A check comes from the specs in
`docs/engine/`; when it fires on a documented quirk of the original, the check gets the exception, not the engine.

## 3. Sessions

A mission resumed from a save records only map and seed, so its replay builds a fresh mission. The session gets the start save and `replay` starts
from it. Hash marks every 1024 ticks let `replay --verify` name the interval where the runs part. Old sessions still replay.

## 4. Command

    python -m engine playtest [--maps 32,50] [--seeds N] [--monkey] [--immortal] [--ticks N] [--jobs N] [--out DIR]

Output in `out/playtest/<time>/` (gitignored): the table, a csv, a session per failure. Equal failures (exception place, or check name) are one line
with a count. The normal test suite gets synthetic tests per module and map 32 with the bot; the long runs stay out of it.

## 5. Order

1. Sessions, runner, checks, monkey; fix the engine bugs it finds.
2. Goals and the bot: map 32, then all maps; sort the misses into bot weakness and engine bug, fix the latter.

Late maps run with a fresh party are too hard for it: there `--immortal` is the measure.

## 6. The loop (unattended, test -> fix -> test)

The runner is built to be run by a fixer without a person: `playtest` ... -> read the failures -> failing synthetic test -> fix -> `playtest --rerun DIR` -> commit -> next signature.

1. No prompt, no window, no display or audio device (SDL dummy drivers set). One process per run with a hard timeout: a run that hangs, is killed or dies natively is one
   failed row (`hang`, `worker died`), never a hung batch.
2. Exit code: 0 = no failure, 1 = failures that are not on the known list, 2 = the runner itself could not run (a bad `--rerun` directory, an exception outside a run).
   Failures are `crash`, `broken`, `hang`; `stuck` is a failure only for a player that has a goal (the bot): the monkey wanders, so its stuck says nothing (DECISION).
3. `results.json` beside `table.txt`, rewritten atomically after every finished run: the batch settings, per run map / seed / player / result / tick / signature / session path /
   `replay_command` / `replay_verify` / detail (traceback line or check text), and the failures grouped by signature.
4. Signatures are stable across unrelated edits: `ExceptionType at file in function` (no line numbers), or the check name with ids, numbers and cells replaced by `#`
   (`consistency: unit #: step (#, #) -> (#, #) is not one cell`), `fork: save, load and continue differ`, `hang: over the time limit`, `worker died`.
5. `playtest --rerun DIR` runs only DIR's failures again with the same map, seed, player and settings (output in `DIR/rerun-<time>/`) and prints per signature `fixed`,
   `still` or `new`; it runs the PLAYER again (after a fix the recorded commands may lead elsewhere) and also replays the recorded sessions (`replay --verify`), both reported.
6. For a failure `replay_command` is one printed line, `python -m engine replay SESSION --until TICK` (32 ticks before the first finding), which stops there and prints
   tick, result and hash for a fixer who wants to look at the state.
7. `docs/playtest-known.md`: failures the loop cannot or should not fix (signature, maps, reason, spec link). They are shown, not counted. An entry needs a documented
   quirk of the original or a stated limit of the player, never a wish for a green batch.

## 7. Step 2 as built (2026-12-27)

`goals.py` holds the backward search of the objective run as data (`next_goals` -> `Goal(kind, pair, check, pred)`; kinds kill_group / kill_player / kill_unit / take_sack / unit_hp / reach_* /
bring_unit / carry_item / switch); the oracle's results on all 46 maps are unchanged (result, tick, edits compared before / after). `bot.py` turns a goal into orders (rules in its docstring);
`playtest` without `--monkey` plays it. What the bot reads: the script (goals, `keep_alive` groups, the triggers that give an item), the fog for foes (`vision.cell_in_sight`), the attack matrix
(`combat.can_order_attack`); a goal target's position is a hint of the briefing and never an attack decision (DECISION). It never writes to the world and never draws from `World.rng` (tested).

Findings, sorted:

- Engine: none to fix. `consistency: step ... is not one cell` (maps 91, 103) is the exe's own behaviour after a Teleport: the stale hop list (simulation 11.2c, CONFIRMED `FUN_00555c7e`); the check
  excepts it. `--immortal` needed an engine hook: `World.hp_floor` (a level-up recompute shrank the pool to the real maximum and a hit of the same step killed the mage, maps 74, 84, 91).
- Documented quirks the bot had to learn: a body at HP 0..-9 still counts for the script and is hit until it is removed (combat 12.1; map 43 "Necros alive", map 32 swordsman); a ground unit
  cannot be ordered to attack a flyer (combat 2.2; a mage selects its spell with `SetAutoSpell` first, map 84); a unit behind a wall that no path reaches is left standing two cells away (map 32 seed 3).
- Bot weaknesses fixed by a general rule: an attack order restarted every 8 ticks never begins (it starts at the next group pass); a futile fight (no HP lost in 192 ticks) is left; items are
  followed to the trigger that gives them, handed from hero to hero by drop and pick-up (map 72), found by exploring towards unexplored stretches (map 63); a hurt unit the script wants healthy is
  healed (map 101); two units that must meet are visited one after the other (map 30); a defeat trigger's groups and players are guarded under `--immortal` (maps 31, 71).
- Unwon, with the reason: `docs/playtest-known.md` (41, 42, 81, 93-96) and its last paragraph (the rest).

Numbers (`docs/playtest-baseline.csv`, 2 seeds, 40,000 ticks): `--immortal` 55 of 92 runs won (24 maps both seeds, 7 more once); normal 6 of 92 (maps 10, 32, 85: the fresh party dies at the first
squad on every other map; map 32 is won in 7 of 8 seeds, the test asserts it). `playtest --compare` exits 1 for a run won before and not now.

The chase of a fleeing target (simulation, open question 2): in the bot's fights a follower trails 2-3 cells and catches the target as soon as it stops (map 32 seed 11); no chaser that never caught.

