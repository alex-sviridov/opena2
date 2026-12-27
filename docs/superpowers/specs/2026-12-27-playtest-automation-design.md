# Automated playtests: design

Status: proposal, waiting for the user's approval. Nothing here is built.

## 1. Purpose

Find the bugs a player would meet, without a player, and make every one of them reproducible with one command.
Three questions the current tools cannot answer:

1. Can each mission, and the campaign as a whole, be finished **by orders alone** (walking, fighting, picking up, using, shopping)?
2. Does anything break on the way: a crash, a hang, a broken world state, a save that does not continue the same game?
3. Did a change make a mission that used to be winnable unwinnable, or much harder?

Success:

- one command plays the campaign maps and prints a table: won / lost / stuck / crashed / broken, with a session for each failure;
- a failure replays to the same tick with the same signature;
- the user's own sessions, UI clicks included, replay the same way.

Sections 3 to 7 compare the engine with its own rules. Fidelity to the original is a second stage with its own tool, section 8: the same
scenario runs in both games and the states and pictures are compared. What it does not reach (sound, feel) stays on the user's "VERIFY IN GAME" lists. A bot that loses does not prove a mission unwinnable, and one that wins does not prove it feels right.

## 2. What exists and what is missing

| Tool | What it does | Gap |
|---|---|---|
| `engine/objective.py` | makes the win conditions true by world edits (kill, teleport, give item; HP refilled) | nobody walks, fights or dies; maps are "won, tick 32" |
| `engine campaign` | chains missions with that oracle, `--grind` attacks nearby foes | towns are a stand-in; the party cannot die |
| `engine coverage` | feature table, a 1600-tick run without a player | no player at all |
| `engine/session.py` + `replay` | commands by tick, a deterministic replay, a hash | see below |
| synthetic UI / shell tests | one rule each | no long run through real screens |

Gaps of the recorder, from reading the code:

- A mission resumed from a save records only the map and the seed (`backend_pygame/shell.py`, `loaded` branch), so `replay` builds a fresh
  mission instead of the loaded one.
- Only simulation commands are recorded. A bug in a window, a tooltip, the shop or the inn leaves nothing to replay.
- The hash is stored at the end only: a mismatch does not say when the runs parted.

Speed, measured 2026-12-27 without a player (one core, fog and AI on, 3000 ticks): 9576, 5704, 3202 and 2953 ticks/s on maps 32, 10, 50
and 92. A game second is 16 ticks, so 30 minutes of play (28 800 ticks) is 3 to 10 s before the bot's own cost and heavy fights.

## 3. Approaches considered

- **A. A bot that issues simulation commands.** Fast, deterministic, covers the rules, the scripts, the AI and the campaign. Blind to the UI.
- **B. A bot that clicks in the real window.** Covers everything, but runs through rendering, and a failure mixes UI and rule causes.
- **C. A language model that plays from screenshots.** Flexible, but slow, costly and not repeatable.

Chosen: **A for the mass of runs, and a thin B** that proves the same orders can be given with the mouse and walks through every screen.
C is out of scope; the observation and the command list of A would be its interface if it is ever wanted.

## 4. Structure

```
engine/playtest/            pure: no pygame
  view.py       what the player may know (own units, foes in sight, seen items and structures)
  goals.py      the next goal, read from the map script
  bot.py        goal + view -> commands
  monkey.py     random valid commands
  town.py       the bot between missions
  checks.py     invariants and stuck detection
  runner.py     one run; many runs in processes
  report.py     signatures, the table, comparison with a baseline
  shrink.py     cut a failing session down
engine/backend_pygame/inputs.py   the one source of events, pointer and time
```

A new command `python -m engine playtest`. The bot only returns `Command` objects, as the window's order input does; it never edits the world.
All its dice come from its own generator seeded by the run, never from the world's.

### 4.1 Goals

The backward search of `objective._plan` moves to `goals.py` and returns goals instead of edits: *kill this group / unit*, *reach this point*,
*bring this unit there*, *carry this item*, *take this sack*, *set this switch*. The oracle keeps its behaviour and maps a goal to an edit;
the bot maps the same goal to orders. A goal with no known way to act on it ends the run as `stuck` and names the check.

DECISION: the bot knows from the script **what** to do and where, since the player learns it from the briefing. It sees foes only through the
fog of war (`World.fog`), so fights start as they would for a player.

### 4.2 The bot

A short list of rules, first match wins, evaluated every 8 ticks per hero:

1. survive: heal by spell or potion; retreat when HP is low and the foe is slower or alone;
2. fight foes in sight that are at war with the party: focus the weakest in reach, casters at range, no attack on a peaceful player;
3. pick up near loot when nothing hostile is in sight, and equip what is better;
4. go on to the goal together: the leader waits for the others;
5. explore the nearest unseen reachable cell when the goal is not reachable or not known.

Three skill levels are parameters, not separate bots: `normal`; `careful` (rests to full HP before going on); and `immortal` (HP refilled, as the
oracle does). The last separates "the fight was lost" from "the mission cannot be finished", so a lost mission is run again with it.

### 4.3 Between missions

`town.py` drives the shell's screens (`engine/shell`) without a window: it feeds `Press` / `Release` / key events to `Shell.handle`, so the shop, the inn,
the world map and dialogues run their real code. Policy: talk to everyone, take every mission, sell spare loot, buy the best affordable
upgrade and potions, hire when the inn offers it. Side missions are taken, all four hero templates are played.

### 4.4 The monkey

Random but valid commands of every class (`engine/sim/commands.py`), weighted, aimed at random units, cells, items and spells; a second mode sends random
clicks and keys to the shell. It does not try to win. It is for crashes and broken states, which the bot's tidy play does not reach.
`Cheat` commands are off by default.

### 4.5 Checks

Every run has these on; the cheap ones every 16 ticks, the others at the listed moments.

| Check | When |
|---|---|
| no exception, no new ERROR line in the engine log | always |
| HP, mana, gold, stats and skills inside their bounds; coordinates on the map | 16 ticks |
| occupancy agrees with unit positions; no two solid units on one cell unless the rules allow it | 16 ticks |
| every item has one owner (pack, body, sack); orders and targets name existing objects | 16 ticks |
| **save, load, continue**: the hash equals the uninterrupted run | twice per run |
| the same run twice gives the same hash | sampled |
| **stuck**: no goal reached, no kill, no new cell seen for 3 game minutes | always |
| time per tick over the budget (reported, never a failure) | always |

An invariant is written from the specs in `docs/engine/`. If one fires on a documented quirk of the original, the check gets the exception, not the engine.

## 5. Sessions, format 2

- `start.sav` when the run began from a loaded save, and `replay` starts from it. This closes the first gap of section 2.
- Hash marks every 1024 ticks, so `replay --verify` names the first interval that differs.
- `input.json`: events and pointer moves with frame and tick, for the shell and the mission. Recording it needs one seam: the loops of
  `window.py`, `shell.py`, `fileview.py` and `optionsview.py` read events, the pointer and the clock from `inputs.py` instead of from pygame.
  Live play, playback and the UI bot are three sources behind it. The same seam gives a clock that runs faster than real time.
- A **bug mark**: a key in the game writes a screenshot, the tick and an optional line of text into the session. A manual playtest then
  gives reproducible points instead of notes. The key must be one that the original does not use.
- Format 1 sessions still replay.

Privacy: `input.json` holds what was typed in the game (hero name, save names). Sessions stay local and are never committed.

## 6. The UI run

A small set, not every map, through the real loops with a dummy display:

1. start to menu, new game, hero creation, map, mission;
2. the mission won with the bot's orders translated to mouse and keys (select, scroll, click, book, pack);
3. save and load inside the mission and in town, options, every window opened and closed;
4. shop, inn, next mission.

After each translated order the resulting `Command` is compared with the one the bot wanted. A difference is a UI bug by itself, found without
a mission having to fail. At fixed points a screenshot goes to the run's directory for a person to look at; pictures are not compared, since
no reference may be committed (they contain game art).

## 7. Running and reporting

```
python -m engine playtest                       all maps, bot, 1 seed, all cores
python -m engine playtest --maps 32,50 --seeds 5
python -m engine playtest --campaign MF         missions + towns, carried party
python -m engine playtest --monkey --minutes 30
python -m engine playtest --ui
python -m engine playtest --compare             against the saved baseline
```

- Each run is a separate process with a time limit, so a hang or a native crash loses one run.
- Results go to `out/playtest/<time>/` (gitignored): `report.md`, `runs.csv` and a session for each failure.
- A failure has a **signature** (exception type and place, or the check's name and its subject kind). Equal signatures are one line with a count.
- `shrink.py` cuts a session to the failing tick, then drops blocks of commands while the same signature still appears.
- The baseline is numbers only (map, seed, result, ticks, deaths, party level): `docs/playtest-baseline.csv`, updated on purpose, like `golden.json`.
  Worse than the baseline = won before and not now, or a new signature. A change in ticks or deaths is shown, not failed.

Tests in the normal suite: synthetic ones for each module, plus map 32 with the bot when the install is present. The long runs stay out of `pytest`.
There is no CI: the game files cannot be uploaded, so the runs are local.

## 8. The same scenario in the original game

Feasibility is not proven: the original has not been run under automation yet. Step 0 below answers that before anything is built on it.

### 8.1 The scenario file

The part to get right now, since both games read it. A scenario is a **start save** (`game%d.sav`), a random seed, commands by server tick, and
checkpoints (ticks at which to take the state and a picture). Constraints it puts on sections 4 and 5:

- it starts from a save, never from an engine-only snapshot (`campaign.pkl` is unreadable to the exe);
- units, items and structures are named by the ids the save holds, not by the engine's internal ones;
- commands are stored as the engine's `Command` with a mapping to the exe's messages (`0x1b` defend, `0x24` use, `0x1f` cast...). One without a mapping
  makes the scenario engine-only, and the runner says so;
- any bot, monkey or user session can be exported as a scenario if it meets these rules.

### 8.2 Driving the original

A debugger or an injected helper attached to a private copy of the install; the files in `samples/` are not changed. It:

1. fixes the seed. The exe seeds from the clock (`srand(timeGetTime())`, simulation.md 10);
2. gives the client its own random stream. The exe's drawing code draws from the same `rand` as the rules, so the sequence depends on the frame
   rate. A call made inside the server tick (`FUN_004f8521`) uses the seeded stream, any other call a second one;
3. feeds each command into the server's queue at its tick. Mouse clicks stay a separate, smaller set, for the UI;
4. at a checkpoint holds the tick, saves the picture and dumps the state.

The first two change how the exe draws random numbers, not what it does with them.

### 8.3 What is compared

| Level | Compared | Needs | Finds |
|---|---|---|---|
| 1. Still pictures | menus, town, inn, shop, first frame of a mission | nothing but the start save | layout, fonts, colours |
| 2. State by tick | positions, HP, mana, orders, items, script variables, count of random draws | 8.2 points 1 to 3 | **the first tick and the first field that differ** |
| 3. Pictures in motion | frames at checkpoints while level 2 still agrees | all of 8.2 | animation, effects, draw order |

Level 2 is worth the most. Pictures alone would be weak evidence: one different random draw changes a hit, and from then on every frame differs without
saying why. The state names the tick and the unit, which leads to one routine in the exe. A picture is only judged while the states agree.

Pictures: same size, cursor hidden or masked, a small tolerance for 16-bit colour, differences reported as regions with both crops and a heat map.
They contain game art, so they stay in `out/`.

A divergence is not always our bug: DECISIONs marked in the specs are expected ones. They go to an exception list with a link to the spec line.

### 8.4 Where it runs

The exe is a 32-bit Windows program using DirectDraw. The present sandbox has no Wine, no virtual display and no root to install them, so
it needs either an image with 32-bit Wine and Xvfb, or the user's machine where the game already runs. The scenario runner on that side is one
script that takes a folder of scenarios and returns a folder of states and pictures; the comparison is done here.

## 9. Order of work

Each step is useful alone and ends with a commit and a run.

0. **Probe of the original** (throwaway): start the exe in the chosen place, load one of our saves, fix the seed, read a unit's position at a tick, take a
   picture. The answer decides whether section 8 is built as written. Can run beside step 1; needs the environment of 8.4.
1. **Sessions**: `start.sav`, hash marks. Small, fixes a present defect.
2. **Runner, checks, report, monkey.** The first bugs should come from here, before any clever bot exists.
3. **Goals and the bot**, map 32 first, then all 46 maps; the misses are sorted into bot weakness and engine bug.
4. **Towns and the campaign**, four heroes, the baseline.
5. **The input seam, UI recording and the bug mark.**
6. **The UI run**, then `shrink.py`.
7. **The original**: level 2 on short scenarios (a walk, one fight, one spell), then level 1, then level 3. If step 0 succeeds, this moves ahead of step 4.

Steps 1 to 4 fix the scenario rules of 8.1 from the start. They do not touch the play loop. Step 5 does, and it is measured with the existing loop benchmark before and after.

## 10. Risks

- **The bot is weak.** Expected on escort missions (map 77 defeats the oracle too). `immortal` and the reason of the stop keep such a result from
  being read as an engine bug. Target after step 3: 30 of 46 maps won on `normal`, all but the known misses on `immortal`. These are guesses to be
  revised after the first full run.
- **False alarms from checks.** Each new check runs over all maps before it counts as a failure.
- **Fresh parties are too weak for late maps** when they are run alone. Maps are therefore started from the campaign snapshot of step 4 once it exists; until
  then late maps are judged on `immortal` only.
- **The original diverges at once** for a reason we do not control (a clock read in the rules, uninitialised memory; some known quirks read the heap). Then
  level 2 falls back to short scenarios with a fresh start each, and to comparing distributions over many seeds.
- **Our saves are not yet proven in the exe** (save.md 10, list B). Step 0 is the first real test; until it passes, start saves are made by the original.
- **UI playback drifts** if any code still reads the real clock. A boundary test forbids direct pygame event, pointer and clock reads outside `inputs.py`.
