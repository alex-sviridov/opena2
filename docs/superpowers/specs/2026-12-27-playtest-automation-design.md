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

Numbers of step 2 (superseded by section 8): `--immortal` 55 of 92 runs won, normal 6 of 92. `playtest --compare` exits 1 for a run won before and not now.

The chase of a fleeing target (simulation, open question 2): in the bot's fights a follower trails 2-3 cells and catches the target as soon as it stops (map 32 seed 11); no chaser that never caught.

## 8. Step 3 as built (2026-12-28): why 71, 75, 103, 83, 90, 102, 110 were not won

Method: each map replayed with the bot (`--immortal`), goal, positions, hits and damage per interval (`Damage` / `Died` entries of `World.fight_log`), `combat.take_hit_detail` run 20,000 times
for the to-hit and the damage per swing against the foes (defence, absorption, resistance), trigger states.

| map | goal the bot was on | cause | class | now |
|---|---|---|---|---|
| 90 (seed 2) | bring the main druid to a hero | 15 allied necromancers stood in the corridors with `mode_go` and `mode_look` both set (a script's group command on a squad that was looking round): the Brain tick runs the look-around first, so they never walked, and `blocker_verdict` took them for walkers: the three heroes waited for them 5,000 ticks | ENGINE BUG: the Brain mode is one byte (`brain+8 := 1`, CONFIRMED asm `0x56d14e`, `0x56c8bf`; [simulation 11.2d](../../engine/simulation.md)) | won, both seeds (18,000-28,000 ticks) |
| 75 | bring the girl to the son | both are script units; the girl walks only after "Girl follows knight" (trigger 11, after the leader fought the knight); the goal search jumped to the last pair | BOT WEAKNESS: a pair that asks for a unit only the script moves is worked on through the trigger whose group command moves it (`goals.movers`, `Bot.script_moves`); an escorted unit (follow order on a hero) is not walked to; the closest approach is kept per goal cell | seed 1 won (8,080), seed 2 reaches the tick limit (the chain is long; an earlier build won both) |
| 103 | "Orc to Orakul" | the orc is moved by two group commands after the hero has handed it the stone and the head (switch puzzle, orc talk); the bot only waited at the point. Then the stone sack: a plain move to its cell replaced the pickup order every 8 ticks, three tries were used up, and a unit standing on the cell kept the carrier off it | BOT WEAKNESS (same rule; pickup order not replaced, carrier fetches alone, tries again after 800 ticks) | won, both seeds (23,000-27,000 ticks) |
| 83 (seed 2) | kill 16 necromancers | one fighter walks a winding way (196 steps for 70 cells); the stall rule (no closer approach in 192 ticks) read it as a stall and sent the party exploring | BOT WEAKNESS: progress = static route length, a shrink of 16 steps counts (`ROUTE_GAIN`); the fighter still hits 5 % (skill 78 against defence 165-240, 0.1-0.7 damage a swing) | won, both seeds (21,000-22,000 ticks) |
| 102 (seed 2) | kill the ghost and two groups of 38 zombies, skeletons, ogres, trolls | foes of defence 190-310, absorption 12-39, 205-1,229 HP: the fighters (skill 96 / 112, damage 13-36) hit only on a roll of 90 or more, 0.0-1.3 damage a swing; the party is petrified (state 0x1b) now and then; seed 1 kills 47 foes in 20,000 ticks with the mage's spells; a slow fight was read as a stall by the harness | LIMIT OF THE FRESH PARTY, and a BOT WEAKNESS in the progress clock: a foe hurt deeper than ever before is progress (`Bot.lows`) | won, both seeds (21,000-24,000 ticks) |
| 110 (seed 2) | kill Urd | see `docs/playtest-known.md`: a lone fighter cannot hurt Urd (absorption 39 against 13-20) and cannot out-damage three healing knights; the 10 mages of the winner of the druids / knights war are the army, and in seed 2 the war stalls | LIMIT OF THE FRESH PARTY (+ a QUIRK of the AI: sight and squad radius leave the last knight alone) | seed 2 stuck, seed 1 won |
| 71 | kill the four ogre groups | known list: ogres 512 HP, defence 210, a fighter does 0.10 damage a swing; the squirrels are hostile, the defeat triggers watch them, `--immortal` makes them a wall | LIMIT OF THE FRESH PARTY (+ an artifact of the oracle's guard) | stuck |

Engine bug found on the way (completed after the first report: every writer of the Brain mode byte replaces the whole mode, table in simulation 11.2d): the same fix changes two campaign maps the player will meet: **map 32** (the swordsman now walks to (71, 13) once the brigands are down to two, as the script
orders: the lone fighter must catch him, "we are late" otherwise: 3 of 8 seeds are won, was 7 of 8 with the unwalking swordsman) and **map 85** (a squad of owner 5 starts walking at tick 358: the
fresh party dies at tick ~1,100, normal mode 0 of 2, was 2 of 2).

Bot rules added (general, no map numbers): `goals.movers` / `Bot.script_moves`, escort-aware bring goals, the static route length as progress, the pickup order is kept and
retried, the item search goes first to the places the script names (`Bot.hint`), the carrier is left on its errand unless a foe is within 3 cells, no loot order over another rule's
order that has not begun, a foe hurt deeper than ever before is progress. `goals.executed(script)` reads the instants the script has run from the trace and from the fired flags of "once"
triggers; the trace is debug data that a save does not keep, so a bot that resumes a mission from a save starts with the fired flags only (a non-"once" mover trigger that already ran is then
worked on again; the run goes on, it is not wrong, only slower).

Numbers (`docs/playtest-baseline.csv`, 2 seeds, 40,000 ticks): `--immortal` 63 of 92 runs won (was 55), normal 3 of 92 (map 10 twice, map 32 once; was 6). Against the old baseline two immortal runs
are won no more: 91 seed 1 (35,256 ticks of 40,000: the walk is slower, no failure) and 92 seed 1 (at tick 16,439 a druid's own area spell hits a hero, `declare_war` sets the druids' war bit, and the "Druids attacked" trigger fails the mission; the party stood in the line of fire of the druids' fight with the necromancers; a
different course of the same fight decides it). The stuck detector reads "a kill, a new explored cell, a goal change or a foe hurt deeper than ever before".

## 9. The fitted party (step 4)

`python -m engine playtest --party fit` starts map N with the party a player would bring (`engine/playtest/party.py`; `python -m engine.playtest.party` prints the table per mission). **DECISIONs** (an upper bound, not a measurement of a player):

* **XP and gold.** The campaign is chained in unlock order by the objective run; the oracle fights nothing, so before every mission each hostile unit of the finished map pays its experience (hit credit `0.5 xp + 1` and kill credit `0.5 xp` through `xp.award`: Mind scaling, repeat list, off-school cut), the victims taken in turn by the heroes; a fighter earns in his weapon's school, a mage in the spheres of his damage spells in turn (the kill credit of a spell kill goes to the spell's sphere, `FUN_00512fcb`, [progression 3.1](../../data/progression.md)). Gold = the expected loot gold of those units plus the sacks of the map. Loot items are left out.
* **Shop rule.** In the open towns, from the stock the shops really generate, through the shop window's model: two passes, an equal share of the gold for each hero in turn, then all of what is left; each hero buys the dearest of the slot winners (for a slot the best piece he can use that beats what he wears: a fighter's weapon of his school by damage, everything else by price; a shield only with a one-handed weapon; a book of an unknown spell); a two-handed weapon is not bought; the piece it replaces is sold; what is left buys 5 healing potions a hero. No number depends on a map. Gold that remains late (map 103: 54,000 of 3.9 million spent in the visit) is below the price of any upgrade of the stock; the mage wears every slot that a mage can use (4, 5, 6, 7, 8, 10, 12: the item definitions allow no others) and only 4 of the 28 weapons are for mages.
* **Growth** (progression 3.1, CONFIRMED): Body, Reaction, Mind, Spirit never grow with XP; the only permanent source is the four attribute potions, which no shop stocks and no map hands out. The fighters stay at 156-181 HP from map 41 on (Body 40 and `G` at most 14), skills reach 100 by map 41, the mage stays at 20-90 HP. The table shows exactly the original's characters, it is not a bug of the party builder. Table of HEAD before this step's rule changes against after (map 10 ... 110): the party gold left drops from 257,768 to 54,430 at map 103 (317,086 to 56,346 at 110), the mage's HP at 110 89 (was 113, the armour pieces differ), the fighters' damage per hit 46.5 to 49.5-63.5, defence about the same (+-10).

**Why the fitted party loses in normal mode** (92 runs, 7 won, 77 lost, 8 stuck; the first dead hero of each lost run, `lost.py` of the session): the mission ends when **any hero of the human dies** (`FUN_00505347(0xb4)`, combat 12.3a; the mercenaries do not count), or a script condition fails.

| cause | runs | what the data say |
|---|--:|---|
| the mage dies first (BOT WEAKNESS + PARTY) | 18 | Mage_Hero 15-89 HP: median 7 hits (maps 43, 50, 76, 80: one or two blows of 25-37; 110: two spells of 60-75 from a Druid_Male4 at tick 51, the party starts between two armies at war, 12 cells from the druids; 84: a bat's 10 per hit, 13 hits). He leads the charge (a mage is quicker than the knights) and the foes pick the nearest. |
| a sturdy hero dies to a few heavy blows (LIMIT) | 13 | Troll 61-123 (`to_hit` 330 against defence 300), Ogre.3 51-102, Bat_Sonic.5 33-131 (damage kind 3: sure hit), Dragon, Succubus: 3-14 hits on 156-181 HP (maps 41, 70, 71, 80, 82, 101, 103) |
| a sturdy hero dies in a swarm (LIMIT + BOT WEAKNESS) | 36 | 12-60 hits of 10-50 by 3-8 foes at once; the party's blows (50-77 against defences 200-310) need 15-20 hits to kill one foe of 500-1,200 HP |
| a script condition fails (BOT WEAKNESS) | 10 | 32 (the swordsman, both seeds), 52 (the druid's talk), 53 (the runaway ataman), 60 (MercenaryOrc), 63 (CH_Xara, both seeds), 71 (a squad), 85 (both seeds): escorts and NPCs the script wants alive; the bot does not know the "keep it alive" checks of instant 5 |
| ENGINE BUG | 0 | the numbers checked: hero HP / mana (progression 3.1), the take-hit formula (combat 5), the drop cell of 110 (CONFIRMED `FUN_004f2c83`), the first damage at tick 23-46 comes from units that the map places 10-14 cells from the party |

Map 87 seed 2 (stuck in the first fitted batch) is won in both seeds with the new party; the seed of 103 that hit the tick limit in `fit-immortal` now is stuck in seed 2 (the item hand-over loop of the bot: the taker's way runs through two idle heroes in a one-cell corridor and the exe's blocker rule leaves it standing, [known list](../../playtest-known.md)).

**Bot rules tried and dropped** (normal `fit`, 2 seeds, 40,000 ticks; the unchanged bot: 7 won, 77 lost, mage first dead in 18 of the lost runs): (1) *frail hero steps back* (a hero under 100 HP walks 6 cells from the nearest foe behind the sturdy heroes): 7 won, mage first dead in 27; (2) *frail hero fights only a foe a sturdy hero is already on* (never leads): 4 won, mage first dead in 35 (standing idle in the open it is hit first); (3) *potions at 60 % instead of 40 %*: 4 won; (4) *the whole party withdraws with the hurt hero*: 5 won. A difference of 3 won runs of 92 is within the run-to-run change of a different course of a fight, none of these is kept. No rule names a map.

**Engine change of this step**: the kill credit of a mage's spell kill paid nothing (the school was always 0); `Unit.last_spell` (`victim+0x48`) now gives the sphere, a non-mage's spell kill pays and lists nothing (progression 3.1). The runs of fresh `--immortal` changed with it (5 newly won, 4 now at the tick limit: 63 seed 1, 76 seed 1, 100 seed 2, 103 seed 1; each won again with the old kill credit, so the XP of the mage changes the fight, the bot's walk then stalls; the baseline has the new rows).

**Batches at HEAD** (46 maps x 2 seeds, 40,000 ticks): `immortal` 63 won / 4 lost / 18 stuck / 7 at the tick limit; `normal` 3 / 89 lost; `fit-immortal` 70 / 5 / 11 / 6; `fit` 7 / 77 / 8 (the puzzles 93-96). No crash, broken or hang.
