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

**Engine change of this step**: the kill credit of a mage's spell kill paid nothing (the school was always 0); `Unit.last_spell` (`victim+0x48`) now gives the sphere, a non-mage's spell kill pays and lists nothing (progression 3.1). Four fresh `--immortal` runs then hit the tick limit (63 seed 1, 76 seed 1, 100 seed 2, 103 seed 1); why, and what it led to: [section 10](#10-the-kill-credit-stalls-of-63-76-100-103).

**Batches at HEAD** (46 maps x 2 seeds, 40,000 ticks): `immortal` 63 won / 4 lost / 18 stuck / 7 at the tick limit; `normal` 3 / 89 lost; `fit-immortal` 70 / 5 / 11 / 6; `fit` 7 / 77 / 8 (the puzzles 93-96). No crash, broken or hang.

## 10. The kill-credit stalls of 63, 76, 100, 103

After 6b309db four fresh `--immortal` runs (63 seed 1, 76 seed 1, 100 seed 2, 103 seed 1) hit the tick limit.  Method: the old kill credit as a switch in a throwaway script (`xp.kill_credit` as of 1bfcc69; it reproduces the old ticks 10,976 / 10,896 / 12,816 / 23,632 of the baseline before 0c97dc1), one state digest per tick (RNG state, the bot's commands, every unit's position, HP, state, order, mana, skills), first tick at which the two variants differ.

| run | first difference | chain to the stall (observed) | verdict |
|---|---|---|---|
| 63 seed 1 | tick 178: the kill at tick 177 pays the mage's fire pool (skill 30 against 31 at tick 207) | the party reached Xara while her monsters lived: trigger "ask for help" (v70) and the amulet hand-over ran at tick 5,751; "talk to hero" (hero next to her again, monsters dead, v71 == 0; it runs `Xara under Self control`) needs a second visit.  The old run came when the monsters were dead (tick 8,327, "talk" at once).  The bot's goal is "Xara near the tower": it walks the heroes to the tower and never goes back; Xara stood at (39, 82) and joined by luck at tick 36,584 | bot weakness (a goal about a foreign unit is walked to the cell, not to the unit) |
| 76 seed 1 | tick 995: a kill credit to the mage | the druid escort (order 0x11, leader the mage) was in Brain mode 5 when the id of its target was freed (stage 5): `combat.attack_mode` answered with `stop_unit` (tick 7,871), the order became a stand order and the druid stood at (96, 47) for 32,000 ticks | engine bug (the exe's mode 5 holds a pointer, `0x56eab5`): fixed, 76 is won in 10 of 10 seeds (4 / 10 before, 5 / 10 with the old kill credit) |
| 100 seed 2 | tick 1,526: a kill credit to the mage | the route to the king grew from 125 steps (tick 5,000) to 204 (tick 12,000) while the old run's shrank to 55: after fights the party was sent to `explore` (the stall clock counts fight time) and wandered west and north | bot weakness (stall clock); won with the rule at tick 31,648, not without it |
| 103 seed 1 | tick 541: a kill credit to the mage | both variants first stand in the hand-over loop (the stone is in `carried` only, the giver has no pack index, the taker's order is repeated every 24 ticks, until the drop at tick 5,888 (old) / 6,632 (new), by chance); then the new run reached the orc's cell at tick ~20,000 with the fight and explore cycle (95 "left alone" foes in both) and fired "orc to hero with artefacts" at 36,279 instead of 20,855 | bot weakness (pack index of a script-given item, stall clock); won with both rules |

None of the four is an engine bug in the kill credit: a different XP chain moves the fights by some ticks, which moves every random draw after it.  Test for chance, maps 63, 76, 100, 103 on seeds 1-10, both variants, 40,000 ticks: 24 (new) and 25 (old) of 40 won; 63: 8 / 9, 76: 4 / 5, 100: 6 / 6, 103: 6 / 5; 19 of the 40 runs have the other result in the other variant.  So the share of wins is equal, and each map loses runs in both variants for the causes above.

Suspects excluded (evidence): `last_spell` stale: every writer of a non-empty `last_attacker` (`combat.resolve_attack`, `spells.apply_point`, `drain_release`, `effects.point_tick`, `effects.reach`) writes `last_spell` with it, a cleared `last_attacker` pays nothing; a skill-up in the middle of a cast or an attack: 268 skill-ups in 63 seed 1 and 100 seed 2 (14,000 ticks each), 241 of them with a cast, an attack or a swing running, and none changed the auto spell, the cast, the target, the range, the phase or the spell book, the mana stayed within its maximum; the byte of a mage's own weapon blow (`victim+0x48`): CONFIRMED `0x5174c8`-`0x5174ee`, it is the blow's element (the record's `+0x15`, 0 without an elemental part) when the attacker is a mage, 0 otherwise (the engine had 0 for everyone; now `st.record.elem if st.mage`), progression 3.1.

Fixes: (1) engine: `combat.KEEP_ORDERS` (a mode-5 attack that lost its target ends the mode only for the orders 8 / 0xA / 0x11), test `test_a_mode_5_attack_that_loses_its_target_keeps_the_follow_defend_and_patrol_order`; (2) bot: a goal that a foreign unit has to reach, with no script command that moves it and no follow order on a hero, sends the party to the unit first (`Bot.plan`); (3) bot: the stall clock restarts at every decision in which a foe went to a new low (`Bot.hurt`), a fight that hurts nothing does not hold it (without that condition the first version ground against the immortal wall of map 71 in `fit-immortal` and the party stood still); (4) bot: the hand-over of an item and the potion look in the pack the hero's window shows (`Bot.backpack`: a hero that still has the template's strings has the item in `carried` only and `pack` empty, the drop found no pack index: map 103 seed 1 stood still from tick 4,408 to the end of the stuck detector at 9,824 once the other rules were changed).  Batches after the fixes (46 maps x 2 seeds, 40,000 ticks): `immortal` 67 won (63 before), `fit-immortal` 74 (70), `normal` 3, `fit` 7.  Won before and not now: `immortal` 92 seed 1 (lost fight, the druids' war bit) and 103 seed 2 (the ogre of the goal, [known list](../../playtest-known.md)), `fit-immortal` 42 seed 1 (tick limit); each is won again without the stall-clock rule, and the other seed of each map is won in both: it is the timing of the fight, not a lost map.  On seeds 1-10 the four maps now give 63: 10 / 10, 76: 10 / 10, 100: 6 / 10, 103: 7 / 10 (33 of 40; 24 and 25 before); the rest of 100 is the long walk with strong monsters (4 of its 10 seeds end at the tick limit or stuck), of 103 the goal ogre of the previous paragraph (seeds 2, 5, 6: the mage's casts, one hit per ~64 ticks, do not outrun the ogre's regeneration: seed 5 shows 178 damage in ticks 8,000-10,000 and full HP at 10,000).

## 11. The ogres of map 103 and the non-wins of map 100 (2026-12-28)

Start: `--immortal`, fresh party, seeds 1-10, 40,000 ticks, HEAD 9e4f091: 103 won 7 (seeds 2, 5, 6 stuck at 12,128 / 12,624 / 14,912), 100 won 6 (seed 3 stuck at 16,128, seeds 5, 6, 9 at the tick limit; seed 4 is won at 18,640 in this build, not stuck).  After the fixes: 103 **10 of 10**, 100 **8 of 10** (seeds 4, 7 at the tick limit).  Tools: per-tick instrumented runs (fight log per window, effect bits, bot log), the engine and the exe unchanged; no engine bug found.

Checked against allods2.exe (CONFIRMED): the hit `FUN_00516f6f` `0x5170de`-`0x517157` (roll `rand(200)-100`; full damage when `skill + roll > defence` or sure hit, else only when `roll >= 0x5a`), absorption subtracted and floored at 0 `0x517157`-`0x517191` (not for a sure hit), resistance `ftol(x*(100-p)/100+0.75)`; regeneration `FUN_0050fc5a` `0x50fcba`-`0x50fd98` (`hp*100 + acc + maxHP*2*(100+bonus)*k / regen`, every 4th 16-tick block of the object id, k = 3 after 80 ticks without a step; no fight condition); Stone Curse ticks `0x51b6ae`-`0x51b79f` (`L*15*16*(1 + learned)/100`, then `rand(ticks*(100-protEarth)/100)` on a creature).

| run | cause (evidence) | verdict |
|---|---|---|
| 103 seeds 2, 5, 6 | The goal is three `Ogre.4` (819 HP, regen 109 = 15 HP per 64 ticks, 45 resting, D 280, Ab 22; [combat 5.3 C](../../engine/combat.md)).  The fighters hit only on a roll >= 90 and lose 22 to absorption (seed 5, ticks 8,000-9,000: 30 swings 0 damage, 51 swings 26); only the mage hurts (26 casts, 449 damage per 1000 ticks of casting).  Two `Succubus.4` (410 HP flyers, level 158; the fighters cannot attack flyers) cast Stone Curse on the mage (mean 295 ticks, 19 casts in ticks 6,030-12,436 of seed 5): its state is `0x1b` for 36-88 % of every 2,500 ticks, so ogre regeneration (+300..556 per window) cancels its damage (241-690).  The bot made it worse: `FUTILE` left the ogres alone 7 / 9 / 6 times and the Succubi 9 / 8 / 9 times (1,600 ticks each) because a regenerating foe that is hit never goes below its lowest HP, and the stall / stuck clocks read the same cycle as no progress.  Without the harness stuck rule seeds 2 and 6 win at 30,992 and 33,488 (mage stoned 10,042 / 10,626 ticks), seed 5 not in 40,000 (stoned 19,647).  The seven won seeds: the Succubi die early (6 of 7) or never meet the mage (seed 1, stoned 990 ticks) | BOT WEAKNESS on a LIMIT: fixed, won at 17,232 / 36,704 / 14,288 |
| 100 seeds 3, 9 | Ten `Troll.4` (1,229 HP, regen 73 = 34 HP per 64 ticks, D 310, Ab 39, Stone Curse level 22, 10 % per group pass each) around (77-86, 106-116) on the way to the king.  Fighters do 0 (20-34 against 39), the mage 0.94 against 0.53 regeneration per tick.  Seed 3: the three heroes stoned in turn from tick 7,870, positions unchanged ticks 10,000-16,000, stuck at 16,128 (stoned 27 % of hero-ticks overall); seed 9: one hero stoned at (73, 108) from tick 20,000 to the end while the other two explored away, stuck at 42,096 with a 120,000 limit | LIMIT (the original party would be dead); now seed 3 won at 28,128, seed 9 at 25,760 by timing |
| 100 seeds 5, 6 | No lock (stoned 1-3 %).  The route to the king (125 steps, 21 ticks a step) runs through the troll pack; the party walks about 9 cells in `STALL` = 192 ticks, and the stall clock compared the route with the all-time closest approach: once pushed back (route 78 at tick 13,064, then 83-187) every decision was a stall and the party explored in a spiral for 10,000+ ticks (49 / 42 explore walks against 15-28 in the won runs).  Won at 43,504 / 41,440 with a 120,000 limit | BOT WEAKNESS (record never dropped) + tick limit: fixed, won at 33,520 / 32,368 |
| 100 seed 4 | Boxed in by seven trolls and the dinos at (109-114, 112-118) from tick 18,248 to ~38,600: the move orders fail at the occupied cells (order 1, Brain mode go, no step), immortal heroes; won at 42,016 with 120,000 ticks | LIMIT |
| 100 seed 7 | Walks and fights through the trolls near (81, 120) with 19 explore walks; won at 65,568 with 120,000 ticks | LIMIT (slow) |

The first two bot rules found: (1) a loss between two decisions is progress (`Bot.last_hp`; the immortal wall of map 71 is refilled each tick and still gives none); (2) when an exploring walk is over the record of the closest approach is dropped (map 42, fitted party: the dragon was reached once, route 4 at tick 14,584; every later decision on the way back was a stall, the run explored to the tick limit).  A third, found by the won-before / not-now run 103 seed 1: the mage dropped the stone and stayed on the sack's cell, the carrier stood next to it for 4,000 ticks until the stuck detector; an idle party unit on the sack's cell now steps aside (a first version without the idle test fought the loot rule on map 72 and was dropped).  Tests: `test_a_foe_that_loses_points_between_two_decisions_is_being_hurt_whatever_it_regenerates`, `test_the_walk_to_the_goal_is_timed_afresh_when_an_exploring_walk_is_over`, `test_a_unit_that_stands_on_the_sack_of_the_goal_steps_aside_for_the_carrier`.  Tried and dropped: `ROUTE_GAIN` 16 -> 4 (steps of route a walk must gain; 100 won 5 of 10, no better).

**92 seed 1 (immortal) and 42 seed 1 (fit-immortal)**, the two runs that the stall clock of 9e4f091 flipped.  The first difference is the stall clock in both: 92 seed 1 tick 4,097 (the old clock `fighting` explores nothing, the hurt clock explores 128 ticks earlier at (77, 45)), the run then ends `lost` at 20,672 (a druid's area spell hits a hero, [known list](../../playtest-known.md)); 42 seed 1 tick 1,193 (16 ticks: explore at 1,192 against 1,208) against the committed baseline code (no reset of the clock by fights), which wins at 13,952 by luck of the walk; the end of the committed code is the record of route 4 above.  Both are won with this step (92 seed 1 at 21,216, 42 seed 1 at 11,424).

**Batches after the fixes** (46 maps x 2 seeds, 40,000 ticks): `immortal` 68 won (67 before), `normal` 3, `fit-immortal` 73 (74), `fit` 7.  Won before and not now, each looked at: `immortal` 101 seed 1 (first difference tick 4,041: a foe the old clock left alone is fought on; lost at 15,030 by "Fail6: druids angry": at 15,017 a druid's area spell hit the mage, `declare_war` attacker owner 4 victim owner 1, the mechanism of 92 seed 1); `fit-immortal` 42 seed 2 (first difference tick 5,105, the old clock explored, the new one walks on; the party reaches the dragon at 16,000 and the stuck detector ends the run at 16,592, not traced further) and 71 seed 1 (first difference tick 1,561, the old run explored and won by luck, this one stands at the squirrel wall in front of the unreachable ogre 0x6024 and ends stuck at 5,024, the known wall of [71](../../playtest-known.md)).  A 16-tick shift of one decision moves the whole walk, as in section 10.

