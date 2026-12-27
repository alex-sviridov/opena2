# allods2

An open reimplementation of **Allods 2 / Rage of Mages II: Necromancer** (Nival, 2000), single player, written in Python.
It reads the game's own data files, works out how the original behaves, and re-creates that behaviour in a new engine.
The project is a prototype: one campaign map is playable from start to finish ([docs/prototype.md](docs/prototype.md)).

## You need your own copy of the game

This repository contains **no original game files**: no archives, sprites, sounds, maps, texts or tables, and no data
extracted from them. It also contains **no decompiled code**: the behaviour is documented in our own words (with the
addresses of the routines it was checked against) and implemented from those notes. Without a legal copy of the game the
engine has nothing to load. It is developed against the GOG release (`allods2.exe` 1.01, ten `.res` archives).

## Setup

```sh
python3 -m venv .venv
.venv/bin/pip install -e '.[engine,dev]'
```

Put the GOG install at `samples/allods2_en_gog/` or point `ALLODS2_INSTALL` at it. The archives stay as they are:
`a2res` maps them and every loader reads through it, so nothing is unpacked.

## Play

```sh
.venv/bin/python -m engine play 32            # campaign map 32, with the hero of the map
.venv/bin/python -m engine replay ~/.allods2/sessions/<session> --verify
```

`play` records the session (seed, your commands, final world hash, a log with any crash traceback) in
`~/.allods2/sessions/`; `replay` runs it again without a window and checks that the world ends in the same state.
A mission resumed from a save keeps the world it started from (`start.sav`), so its session replays too.
Controls and what is built: [docs/prototype.md](docs/prototype.md).

## Automated playtests

```sh
.venv/bin/python -m engine playtest --immortal --seeds 2 --ticks 30000               # the bot, all campaign maps, the party cannot die
.venv/bin/python -m engine playtest --maps 32 --seeds 6                               # the bot on map 32, as a player (it can lose)
.venv/bin/python -m engine playtest --monkey --immortal --seeds 4 --ticks 30000     # the monkey, all campaign maps
.venv/bin/python -m engine playtest --immortal --seeds 2 --ticks 30000 --compare      # ... and what the baseline has won must be won now
.venv/bin/python -m engine playtest --party fit --immortal --seeds 2 --ticks 40000   # every map starts with the party a player would bring
.venv/bin/python -m engine.playtest.party                                            # what that party is, per mission (skills, HP, damage, defence, gold, spells, the foes' numbers)
```

Plays the maps by commands alone (fog, AI and script on, as `play`). Without `--monkey` the **bot** plays: it reads the goal from the script (the backward search the
objective run uses, `engine/playtest/goals.py`), sees foes only through the fog and gives orders only (heal, fight, loot, go to the goal together, explore); a goal kind
it has no orders for ends the run as `stuck` and names the check. `--monkey` sends seeded random valid commands of every class but the cheat commands. `--immortal`
gives the party (and the units a defeat trigger watches) a pool of 20,000 HP refilled every step: it separates a lost fight from an impossible mission. Runs go in `--jobs`
processes with a `--timeout`.
Output in `out/playtest/<time>/`: `table.txt` (won / lost / stuck / crash / broken per map, equal failures as one line with a count), `results.csv` and a session
per failure (`sessions/<map>-<seed>/`), which `python -m engine replay DIR --verify` reproduces and names the first differing interval of when it does not.
Unattended: no prompt, no window; a hung or dead run is one failed row. Exit code 0 = no failure, 1 = failures (not on [docs/playtest-known.md](docs/playtest-known.md)),
2 = the runner could not run. A `lost` or `stuck` run of the bot is a measurement; only crash / broken / hang, and `stuck` under `--immortal`, are failures.
`results.json` (per run: result, signature, session, the one-line `replay ... --until TICK`; failures grouped by signature) is written after every run.
`playtest --rerun DIR` plays DIR's failures again with the same player and says per signature fixed / still / new.
`--party fit` starts map N with the party of a player who came through the maps before it (a fresh party loses a late map in a minute and tells nothing about the map): the campaign chained in unlock
order, the joined heroes and hired mercenaries, XP and gold as an **upper bound** (every hostile unit of the finished maps pays its experience and its expected loot gold; the oracle fights nothing),
gear and spells bought in the open towns from the stock their shops generate by one rule (two passes, the dearest slot winner, a fighter's weapon by damage) through the shop window's own model; the fitted heroes stay at about 160 HP (attributes never grow, [progression 3.1](docs/data/progression.md)) and any hero's death ends a mission, which is why `fit` normal wins 7 of 92 ([design 9](docs/superpowers/specs/2026-12-27-playtest-automation-design.md#9-the-fitted-party-step-4));
the baseline's modes are `normal`, `immortal`, `fit`, `fit-immortal`; a session keeps the world as `start.sav` and replays without the party code.
[docs/playtest-baseline.csv](docs/playtest-baseline.csv) (map, seed, mode, result, tick, hero deaths: numbers only) is what the bot reached; `--compare [FILE]` prints
every run that was won before and is not now (`won-before / not-now`) and exits 1 for it, `--write-baseline [FILE]` updates the rows of the batch.
[Design](docs/superpowers/specs/2026-12-27-playtest-automation-design.md); the loop of a fixer: design 6.

## Quirks kept from the original

The engine reproduces the original's behaviour, including what looks like a bug:

- **Two units can stand on one cell, and then look like one.** The original only checks for a blocker when a unit plans its path, not when it steps, so two enemies
  (for example wolves of one pack walking to the same spot) can end up on the same cell. The view keeps one sprite slot per cell, so the pair is drawn, and can be
  clicked, as a single unit. Checked against `allods2.exe` ([simulation §11.4b](docs/engine/simulation.md), [rendering §2](docs/engine/rendering.md)).
- **Heroes are drawn from their equipment** (the orange cloak, weapon and shield look), not from a fixed sprite ([animation §1.3](docs/formats/animation.md)).

## Layout

```
a2res/          stand-alone .res archive library
allods2/        file formats, decoders, data models (numpy, Pillow; no pygame)
engine/         the game: world, simulation, view, UI; only engine/backend_pygame imports pygame-ce
docs/           specifications: formats, mechanics, engine (each fact marked CONFIRMED or INFERRED)
tests/          pytest suite (tests that need the game files skip without them)
tools/          command-line utilities
```

Tests: `.venv/bin/pytest`.

## Documentation

The folder indexes ([engine](docs/engine/README.md), formats, mechanics, data) list the specs. Each states how a fact was established and what is still
open; open questions are collected in [docs/open-questions.md](docs/open-questions.md).

## Licence and rights

No licence has been chosen yet. Allods 2 and Rage of Mages are the property of their owners; this
project is not affiliated with them and is not a way to obtain the game.
