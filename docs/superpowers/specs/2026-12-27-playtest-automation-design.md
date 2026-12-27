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
