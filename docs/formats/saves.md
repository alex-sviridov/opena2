# Saves: `.a2c` characters, `famehall.dat`, `game%d.sav`

Code: `allods2/formats/saves.py` (readers, writers, byte layer), `engine/party.py` (`place_party(record=)`, `apply_record`).
Tests: `tests/test_saves.py`, `tests/test_saves_l10b.py`, `tests/test_engine_party.py`. Addresses refer to the GOG `allods2.exe`
(sha256 in [README](README.md)); `FUN_` names are Ghidra's.

**Evidence.** The install holds no `.a2c` and no `.sav` (a fresh install has no characters or saves); only
`famehall.dat` (228 B, decoded exactly: 10 entries) is a real file. The `.a2c` and `.sav` layouts below are read from the code
(reader and writer both decompiled, the fields cross-checked between them), and the readers / writers are tested on files built
from that layout. Everything marked CONFIRMED is a routine checked in the exe; no byte of a real `.a2c` / `.sav` was compared.

## 1. Where the hero lives (summary, CONFIRMED unless noted)

* **Single player keeps the party in memory.** The campaign maps hold no hero of the human ([triggers §9](../engine/triggers.md#9-the-party-at-map-start-fun_004f2c83)).
  The hero is created once (new game: the character screen sends message `0x48` with strength / dexterity / mind / spirit / school /
  flags, handler `FUN_004f6af6` -> `FUN_004f254b`, [triggers §9.3](../engine/triggers.md#93-a-fresh-character-fun_004f254bplayer-str-dex-mind-spirit-school-flags-confirmed))
  and stays in the player's unit list (`player+0x24`, main hero `player+0x38`) across the whole campaign. The server object is not
  rebuilt between missions: the end-of-mission routine `FUN_004ebd5f` (§4) cleans the map and keeps the humans' units.
* **Single player never uses a stored character's items (CONFIRMED this round).** The only routine that builds a hero from a `.a2c` record, `FUN_004ea6ab`, is called by the server's message handler `FUN_004f515d` at `0x4f79e2` / `0x4f7a66` (the "join with a character" message); the branch is taken only when `server+0x1a8 != 0` (`0x4f7841`; `+0x1a8 = (+0x74 != 0)` and `+0x74 = (p < 2)` is the multiplayer flag set by `FUN_004eb356`), and with
  `+0x74 == 0` (single player) the handler skips it (`0x4f7858` -> `0x4f7a53`). A new single-player game builds its hero from the character screen's message `0x48` (`FUN_004f254b`); no `.a2c` is read or written. **Which screen a loaded town save resumes on:** a save can only be made from a town scene (save-ui 3), so the current location always exists when it is written; `FUN_0048db37` builds that town's scene (`FUN_0041aaa5`).
* **A saved game** (`game%d.sav`, §6) serialises the whole server (players, creatures with their items, map state, script state) plus the
  client's `.reg` tree and the Scenario.dll state (the 1000+ script variables travel there).
* **The `.a2c` character file** (§2) is the *network* hero record: a client sends it in the join message `0xbe` (`FUN_0041c6b5`), the
  server builds the hero from it (`FUN_004ea6ab`). In single player the character screen (`FUN_0049183e`, taken when `client+0x30 & 1`
  or the game kind `[client+0x5d8] == 2`) sends message `0x48` instead: **an existing `.a2c` only supplies the four attributes, the
  school and the class flags in single player** (its items, XP, spells and gold are not used; INFERRED consequence: the point budget
  of `FUN_004f254b` can reject an advanced character's attributes, then all four become 25).
* The client rewrites the file while playing (writer `FUN_004edbaf` called from the creation screen `0x4915cd`, `0x491078`, `0x491f1c`, `0x4920ee`, `0x4921be` and
  twice from the message pump `FUN_0040d9b2`, one chunk set per call; triggers INFERRED: the server messages and inventory window events that carry the data). The server-side writer
  `FUN_004e9e97` (hero -> file) cannot run in this build: it needs `[server+0x1a8] == 0 && [server+0x74] != 0`, but the starter
  `FUN_004eb356` stores `+0x74 = (mode < 2)` and `+0x1a8 = (+0x74 != 0)`, and nothing else writes `+0x1a8` of the server. The
  loader `FUN_004ea472` (path `%schr\%s\%u%u.a2c`) has no caller at all. The earlier note "writer `0x4eab4a`" was an
  address inside `FUN_004ea6ab` (the skill recompute), not a writer.

## 2. The byte layer (CONFIRMED)

| Name | Routine | Rule |
|---|---|---|
| checksum | `FUN_004edacd` | `h = 0; for b: h = 2h + b` (u32). Only the last 32 bytes matter: a byte shifted out after 32 steps leaves no trace, so the first bytes of a long chunk are not protected (quirk, tested) |
| stream cipher | `FUN_004edb23` (own inverse) | key = the chunk's 16-bit flags; `r = key | key << 16`; byte `i ^= (r >> 16) & 0xff`; `r <<= 1` (u32); after byte `i & 15 == 15`: `r |= key` |
| RLE (bytes) | `FUN_00421080` / `FUN_0053c140` | `u32 n` units, then ops: `0x80 | c` + one unit = run of `c` (1..0x7f); `c < 0x80` + `c` units = literal. Encoder: run needs two equal units (cap 0x7f), literal stops before the next pair (cap 0x7e) and takes the last unit at the end; the exe peeks one unit past the buffer (here: never equal) |
| RLE (words) | `FUN_0053a330` / `FUN_00539e70` | the same with 16-bit units (run op = 3 bytes) |

## 3. The `.a2c` character file

### 3.1 Container (`FUN_004ee7cb` reader, `FUN_004edbaf` writer)

`u32 0x04507989`, then chunks to the end of the file (the exe requires the file to be `< 0x10000` bytes, `FUN_004ea472`). A chunk:

| Offset | Size | Field |
|---|---|---|
| 0 | 4 | tag |
| 4 | 4 | length of the stored payload (the reader ignores it for tag `0x41392521`) |
| 8 | 2 | 0 |
| 0xa | 2 | flags = `rand(0x7fff)`: the cipher key (and the junk-byte mask of the stats chunk) |
| 0xc | 4 | checksum of the **plain** payload |

An unknown tag or a bad checksum makes the reader fail (the hero is not built). The writer (`FUN_004edbaf(path, id, stats, blob, equip, pack, hotkeys, hotkey_len)`)
reads the existing file first and **replaces only the chunks it is given**, so the client updates one chunk at a time (each caller passes a different subset).

| Tag | Content | Stored as | Writer (client / server) | Reader |
|---|---|---|---|---|
| `0xAAAAAAAA` | identity, 0x34 bytes (§3.2) | cipher | `FUN_004915cd` (creation, all chunks), `FUN_00491f1c` (with stats; called by the message pump `FUN_0040d9b2` and the shell `FUN_004852d8`-area `0x484bae`), `FUN_00491078` (identity alone), `FUN_004e9e97` (dead) | `FUN_004ea6ab`, `FUN_004904c5` (character list) |
| `0x41392521` | stats, 0x34 bytes (§3.3) | per-field transforms + junk bytes | same | same |
| `0x55555555` | client settings, `0xa00` bytes | byte RLE, cipher | `FUN_004921be` (`client+0x3f70`; pump sites `0x40ee51`, `0x40ee9b`) | `FUN_004ea6ab` copies it to `player+0x44` |
| `0xDE0DE0DE` | the 12 equipped items (§3.4) | cipher | the message pump `FUN_0040d9b2` at `0x4122d7` (the equipment packet), creation (`0x685298`) | `FUN_004ea6ab` |
| `0x3A5A3A5A` | the backpack (§3.4) | cipher | the message pump at `0x411aa2` (items of `client+0x4974`) | `FUN_004ea6ab` |
| `0x40A40A40` | 9 hotkey records, variable | cipher | `FUN_004920ee` (inventory window events `0x4a3e3d`, `0x4c745f`), creation | `FUN_004904c5` (`FUN_0041e0c2` x 9) |

The exe's builders write them in the order identity, stats, settings, equipment, pack, hotkeys (server) — the reader accepts any order.
`FUN_004ea6ab` fails (returns null) without the identity, the stats and the equipment chunk.

### 3.2 Identity chunk `0xAAAAAAAA` (0x34 bytes, CONFIRMED)

| Offset | Size | Field | Source / use |
|---|---|---|---|
| 0 | 8 | two u32 ids; the file is `%u%u.a2c` (`0x5fc360`) | player `+0x10`; client `this+8` |
| 8 | 4 | extra u32 | client `this+0x64` |
| 0xc | 32 | name, NUL padded; `name|title`: the character list splits at `|` (`FUN_004904c5`) | player `+0x18` (CString) |
| 0x2c | 1 | class flags: `0x80` female (`FUN_0053a5c0`), `0x40` mage (`FUN_0053a5a0`); `& 0xc0` picks `Start_MF / MM / FF / FM` (0, 0x40, 0x80, 0xc0) | hero |
| 0x2d | 1 | portrait / face -> hero `+0x4b` | hero `+0x4b` |
| 0x2e | 1 | best school 1..5 -> hero `+0x23c` | hero `+0x23c` |
| 0x2f | 1 | server writes 4; the character screen keeps its byte (`this+0x30`); bit 0 set = "send the creation message `0x48`" in `FUN_0049183e` (INFERRED meaning: not yet created in a game; every rewrite of the file is gated by `+0x5d8 != 2` = network, so a single-player game neither reads nor writes it; the engine keeps writing 4 / the stored byte: nothing to build) | |
| 0x30 | 1 | difficulty (player `+0xa44`; client `this+0x88`) | |
| 0x31 | 3 | stack garbage | |

### 3.3 Stats chunk `0x41392521` (0x34 bytes, CONFIRMED)

Thirteen words read in order; before field `i` a junk byte (a `rand(0xff)`) is present when the flags bit is set. Stored value -> plain value
(`v0..` are the plain values; all u32 wrap):

| Offset | Size | Field | Flag bit | Plain value from stored `s` | Player / hero field |
|---|---|---|---|---|---|
| 0x00 | 4 | monster kills | 0x1 | `v0 = s ^ 0x01529251` | player `+0xa48` |
| 0x04 | 4 | player kills | 0x2 | `v1 = s + 0x13141516 + 5·v0` | player `+0xa4c` |
| 0x08 | 4 | statistic | 0x4 | `v2 = s + 0xabcdef + 7·v1` | player `+0xa58` |
| 0x0c | 4 | hero deaths | 0x8 | `v3 = s ^ 0x17ff12aa` | player `+0xa54` |
| 0x10 | 4 | **gold** | 0x10 | `v4 = s - 0x21524542 + 3·v0` | player `+0x3c` |
| 0x14 | 1 | body (base) | 0x20 | `v5 = s + 0x11·(v4 & 0xff) + 0x13·(v0 & 0xff)` | hero `+0x84` (the server stores `+0x84 - (s8)+0xd4`: no effect bonus) |
| 0x15 | 1 | reaction | 0x40 | `v6 = s + 3·v5` | `+0x86` (`-` byte `+0xd5`) |
| 0x16 | 1 | mind | 0x80 | `v7 = s + v5 + 5·v6` | `+0x88` (`+0xd6`) |
| 0x17 | 1 | spirit | 0x100 | `v8 = s + 7·v5 + 9·v7` | `+0x8a` (`+0xd7`) |
| 0x18 | 4 | spell book mask (bit n = spell n, 1..29) | 0x4000 | `s - 0x10121974` | hero `+0x140` (`FUN_0051c4a4`); applied only to a hero with max mana > 0 |
| 0x1c | 4 | selected special-spell slot | 0x2000 | raw | brain `+0x78` of `+0x1c4` (mages only) |
| 0x20 + 4i | 4 | XP pool of school 1+i (i = 0..4) | 0x200 << i | `p0 = s ^ 0xdadedade`; `p_i = s - 0x771·p_{i-1}` for i > 0 | hero `+0x240 + 4i` |

The flags bit `0x2000` is shared by the word `+0x1c` and pool 4, so that bit writes two junk bytes while the header length (`0x34 + popcount(flags)`,
counted by the writer over all 16 bits) counts one; the reader consumes by field, not by length. Plain checksum = over the 0x34 plain bytes.
A hero's skills are not stored: skill `k` (1..5) = `level_of(pool_k)` (`FUN_00512870`), `+0x116` copies them, `+0x130` is the pool sum.

### 3.4 Item chunks (CONFIRMED)

The inventory message (net type `0x76`, packet ctor `FUN_0050c7f5`) is stored from packet offset `+0xa`: 3 uninitialised bytes, `u16 count` (`+0xd`:
the number of items in the pack; 0 in the equipment packet), `u16` (`+0xf`, 0), `u16 length` (`+0x11` = bytes of the item stream), then the items
(chunk length = `length + 9`). The equipment chunk always carries 12 items, read in order into the slots (`FUN_004ea6ab` reads exactly 12): the
weapon `hero+0x74`, the second hand `+0x78`, then `+0x214..+0x238` (slots 3..12; the fighter/mage slot names of [items §5](../data/items.md#5-modifiers-effects-and-the-stats-group)
are INFERRED to follow the same 1..12 order). An empty slot is `00 00 80` (code 0). The pack chunk is read until `length`.

Item (`FUN_005241bf` writer, `FUN_004ed5f5` reader): `u16 code` ([items §3](../data/items.md): `material << 12 | class << 8 | quality << 5 | index`; class 1 weapon,
2 shield, `0xe` special (key `code & 0xff`), else armour), `u8 f`:

| `f` | Meaning |
|---|---|
| `f & 0x80` | stack of `f & 0x3f` items, nothing follows (a stack needs `count < 0x40`) |
| `f & 0x20` | a single item with modifiers: `u32 price` (item `+0x1c`), then records; `f & 0xf` = record units still to read |
| neither | stack of `u16 count` |
| `f & 0x40` | written when the item was flagged new (`item+8`), ignored by the reader; `f & 0x10` marks a castSpell record |

Records (kind byte = the data.bin stat id): kind 41 castSpell `41 spell 0x32 charges` (2 units), kinds 44-48 `k min k spread` (2 units), any other kind `k value`
(1 unit); kind 1 is not written. The reader decodes the item (class by the code), applies the records, and flags the owner `+0x1bc = 1` when the modifiers
exceed 1.5 x the capacity ([items §12](../data/items.md#12-trade-hero-window-and-wire-flags)).

### 3.5 Hotkey chunk `0x40A40A40` and settings `0x55555555`

Nine records `u16 a, u16 b, u32 n, n bytes` (`FUN_0041df0c` write, `FUN_0041df74` read; client `+0x8c + 12 i` while playing, `+0x4dc + 12 i` in
the save code); INFERRED: the nine quick-use slots. The settings blob is the client's `0xa00` bytes at `client+0x3f70`, copied to `player+0x44`. **CONFIRMED content: the viewer's knowledge table**, one byte per unit type id (server id `+0x14c`, 0..0x9ff), the hero's kill count of that type capped at 14; the info panel's detail level is `byte >> 1` ([ui-layout 11.1](../engine/ui-layout.md#detail-level-and-the-knowledge-table), writers `FUN_0052b459` / `FUN_00505582`).
The character screen creates a file with gold 1000, the chosen attributes / pools / spell mask / slot and these two (`FUN_004915cd`).

### 3.6 Building a hero from a record (`FUN_004ea6ab`, CONFIRMED order)

1. Parse the chunks (`FUN_004ee7cb`); fail unless identity, stats and equipment are present.
2. Create the template by `flags & 0xc0`: `Start_MF` / `MM` / `FF` / `FM` (`FUN_005143e4(name, 1, 0)` = the constructor `FUN_005145d1`; its tail at **`0x514920`** is the
   loop that equips the data.bin equipment strings — *not* a load routine; the loader replaces that equipment below).
3. Attributes `+0x84..+0x8a` = the four bytes; portrait `+0x4b`; pools `+0x240..` = the five words; best school `+0x23c`; skills `+0xa8 + 2k` and `+0x116 + 2k` =
   `level_of(pool_k)`; `+0x130` = pool sum; recompute (vtable `+0x58`).
4. If max mana > 0 (a mage): flag `+0x4c |= 6`, a new spell book, spells added for mask bits 1..29, brain byte `+0x78` = the slot.
5. The hero's name `+0x80` := the player's name; player `+0x3c` = gold, `+0xa48 / +0xa4c / +0xa54 / +0xa58` = the four statistics words; the settings blob -> `player+0x44`.
6. Equipment: clear the template's (vtable `+0x4c`; the weapon / second item go back to the pack), a new empty pack, equip the 12 decoded items (vtable `+0x44`), insert the
   pack items (`FUN_00529ac2`).
7. New brain objects `+0x1c0` / `+0x1c4`, cleared orders `+0x40/+0x44/+0x5c/+0x64/+0x68`, recompute, **HP := max, mana := max** (`+0x94 = +0x96`, `+0x9a = +0x9c`),
   dying latch `+0x13c := 0`, state bit `+0x4c &= ~8`, `+0x1a4 := player+0x30` (the player slot).

`engine/party.py` `apply_record` follows steps 2-7: template, attributes, pools -> skills, school, spell mask, gold and statistics, and step 6 through the equip
methods of [items §15](../data/items.md#15-equip-use-pack-and-ground-items-confirmed-engine-sim-gearpy) (`gear.put_and_file` per chunk item in record order, then the pack items;
the maximum HP / mana, the speed and the combat numbers include the equipment, HP and mana start at the maxima). Item `i` of the equipment chunk is creature slot `i + 1`
(0 weapon, 1 second hand, 2..11 the armour table slots 3..12; an armour piece goes to the slot of its class, not necessarily slot `i + 1`). Without an item table
(synthetic worlds) the items are only stored.

## 4. Carry-over between campaign maps (single player, CONFIRMED)

The humans' units stay in the player's list; the server object stays. End of a mission (`FUN_004852d8` `0x486ae1` / `0x486c03`: after the result, the mission time is recorded
(`FUN_00493b40`, tick / 16), the client calls the server's **`FUN_004ebd5f`**, then `ScenarioLeaveLocation` and the recruit, [triggers §11](../engine/triggers.md#11-the-end-of-the-mission-scenariodll-and-the-client-flow)).
`FUN_004ebd5f(server)` in order (asm `0x4ebd5f`-`0x4ec3xx`; "human" = a player with `+0x2c == 0`, "has a hero" = `+0x38 != 0`):

1. `FUN_004ed298`: housekeeping only (INFERRED: removes a temp file whose name is the CString `0x627158` when it is non-empty; logs a line in the lobby mode `[0x68f628]+0x4e0 == 3`); `server+0x8c := 1`.
2. **Per-player upkeep** for every human with a main hero, keyed by the hero's position record `hero+0x10` (a cell): `FUN_004f3cad` = the structure standing on that cell looked up in
   the structure table `server+0x7c` (`FUN_0052c129`) and accepted when it is of the class with RTTI `0x5f90e0`, `FUN_004f3d14` the same for the class `0x5f91b8`
   (`__RTDynamicCast`; `FUN_004f3cad` returns `0x68ff30` at once when `server+0x1a4 != 0`, the network flag). For the first class (the shop: its `+0x6c` object holds the four 28-byte
   stock blocks of [items §11](../data/items.md)) `FUN_005226f5(hero)` / `FUN_00522936(hero)` end the hero's open shop session; for the second class (the quest-giver of [items §14](../data/items.md#14-quests-and-the-item-upgrade-message-0x38))
   `FUN_0052f8e2(hero, -1)` removes the hero from its visitor lists (`+0xa4` / `+0xa8`) and, in network games only (`server+0x74 != 0`), sends `FUN_005103ae`. **No persistent state**: a session cleanup for a hero
   that ends the mission standing on a shop / quest structure (INFERRED purpose; the removals themselves CONFIRMED). Nothing the campaign needs.
3. A main hero flagged dead (`+0x13c`) is rebuilt by `FUN_004f254b(player, 0,0,0,0,0)` and placed (`FUN_004f2c83`) **only in the network modes** (`server+0x74 != 0`). In single player the death of the main hero is the defeat ([combat §12.3a](../engine/combat.md#123a-hero-death-message-0xb4-the-dialog-and-the-game-confirmed-unless-marked-allods2exe-sha256-in-formatsreadmemd)), so the branch never runs.
4. `FUN_004f03e9`: frees the object at `server+8` (INFERRED: the pending message list). The map objects are freed: `DAT_0066832c` (the path finder / world manager) and `DAT_00670e48` (the map) are deleted and set to 0.
5. The list at `unit+0x20` of every unit of every human (`0x4ec159`-`0x4ec1b7`) is emptied: each element gets `+0x42 := 1`, `+0x44 := 0`, is detached via its vtable `+0x38(unit)` and removed from the list
   (CONFIRMED `0x4ec159`-`0x4ec1b7`: the applied spell effects, the list the item serialiser walks for modifiers, so **timed effects end with the mission**).
   Nothing empties the list between a shop and the next mission: a timed potion used there acts from the start of that mission ([town-shop 11.1](../engine/town-shop.md#11-third-rea-round-2026-11-16)).
6. Every player that is a computer (`+0x2c != 0`) or is named "Self" (`FUN_00439e10` against `0x5fc448`) is unlinked and deleted (`FUN_0053b010`, `0x4ec1f0`-`0x4ec222`): only the human stays. For it: the ready flag `player+0x41 := 0` (so `FUN_004f2c83` places the party
   again on the next map), then for **every unit of the player's list**:
   * unit type `+0xe` outside `0x21..0x3f` -> deleted (`FUN_005161eb`): summons, monsters, **and the hired mercenaries** (their `+0xe` is the template's own type id 15 / 5 / 23 / 100-102 / 26, [triggers §11.3](../engine/triggers.md#113-recruit-routines));
   * else (the heroes and companions, `+0xe` = `0x21..0x24`): **HP := max** (`+0x94 := +0x96`), **mana := max** (`+0x9a := +0x9c`), the death flag `+0x13c := 0`, orders / targets `+0x40, +0x44, +0x5c, +0x64, +0x68` := 0, and the
     stand-state reset **`FUN_005105e6(unit)`** (below). Level, XP, skills, items (equipped and pack), spell book, name, `+0x14c` hero number and the group stay as they are.
7. `server+0xb8 := 0`, `FUN_00437b90()` (a one-line wrapper, INFERRED a string reset), `+0xd4 := 0` (scenario id), `+0x94 := 0` (loaded flag), `+0 := 0`, `+4 := 0` (both tick counters); when `server+0x74 == 0` the player manager's next player number := 2 (`[0x68d2c4]+0x20`, `FUN_0053b450(2)`, `0x4ec335`); message `0xb8` (`FUN_005052f8`) and the flush `FUN_00504bb7`.

**`FUN_005105e6(unit)`, the stand-state reset (CONFIRMED `0x5105e6`-`0x5106d1`)**: `FUN_00510745(unit)` (cancels a pending spell, [combat §12.1](../engine/combat.md)); then, when `+0x136 == 0` and `+0x68` holds a
spell-effect object (kind byte `0xe`), that object and the carrier `+0x64` are deleted and both fields cleared; finally always `+0x64 := 0`, `+0x58 := 0`, **`+0x136 := 1`**, state `+0x54 := 0`, order `+0x50 := 0`. Net effect: the unit stands
idle with no action, no pending cast and no target.

**Dead units.** A unit whose HP fell to <= -10 has already been removed from the owner's list at its removal tick ([combat §12.3](../engine/combat.md)): **a dead companion is gone for good** (no resurrection, no replacement except the recruit rules of
triggers §11.3). A unit that is dying but still in the list when the mission ends (HP <= 0, flag `+0x13c == 1`, not yet removed) **is revived** by step 6: full HP / mana, flag cleared (CONFIRMED code; the situation needs the end of the mission within `D` ticks of a death,
[combat §12.1](../engine/combat.md)). The hero-death script variables are a separate mechanism ([triggers §11.4](../engine/triggers.md#114-hero-death-variables)).

**What persists after the call (the L1 carry-over contract).** Per human player: the unit list (hero numbers `+0x14c`, level / XP / skills / pools / items / spells of each unit with `+0xe` in `0x21..0x3f`), `player+0x38` main hero, gold `player+0x3c`,
the statistics words, the spell book; the Scenario.dll variable array. Reset: HP / mana / death flag / orders / effects of the units, `player+0x41`. Gone: every other unit of the list. 
The Scenario.dll variable array ([triggers §2](../engine/triggers.md#2-compilation-at-map-start-fun_00562745)) is a global of the DLL, not reset by this routine; `ScenarioNewGame` (`0x100033be`, called at `0x4862ba`) initialises it for a new campaign: all zero except Var(0x300) = 10.

## 5. `famehall.dat` (CONFIRMED, the install's file decodes exactly)

Loader `FUN_004a91d5` (file `famehall.dat`, `0x5f31f4`), writer `FUN_004a90c9` (`0x4825c4`, opened `0x1001`; called at shutdown from the client destructor `0x482526`, CONFIRMED: [save 8](../engine/save.md#8-famehalldat-l10f-enginefamehallpy)); the object is at `client+0x598`. `u32 count` (0 = the default hall,
`FUN_004a9730`), then per entry `u32 length`, the name with its NUL (`length` bytes), `u32 a, u32 b, u32 c`. The install's 10 entries are sorted by `a` descending (70006,
65817, ...) with `b = c = 0`. **`a` = the score (CONFIRMED `FUN_004a8d28`); `b`, `c` are never set**: an entry is built by the constructor `FUN_004aa070` (zeros) and only name and score are assigned, so the exe writes `b = c = 0` always (CONFIRMED).
Size = `4 + sum(16 + length)` = 228. **Default hall (CONFIRMED):** a missing / unreadable file (`0x48177a`, `0x481767`) runs `FUN_004a938a`: nine entries `i = 0..8` with score `70000 - 7000 * i + rand(5000)` (`FUN_004a0fd0(0x1388)`) and the name = text `0x107 + i` of the string table `0x622600`, then a tenth with score 0 and
text `0x110`; **`FUN_004a9730`** (`FUN_004a9510(-1, 0)`) merely empties the list (used for a file whose count is 0). The install's file has exactly that shape (70006 = 70000 + 6, 65817 = 63000 + 2817, ...), so the engine's first-run copy of it is what the exe would generate.
**Score (CONFIRMED `FUN_004a8d28`, conversion `0x582c0c` = truncation toward zero, not rounding):** `trunc(hero_xp / (time_sum * 10.0) * kills)`, `/ 500000.0` when `time_sum == 0`, with `hero_xp` = the hero view's `+0x110` (sum of the five XP pools), name = hero `+0xec`.
The client object at `client+0x598` (ctor `FUN_004a8b73`) holds: `+0` u32 chapter-like value set to 1 at a new game (`FUN_00493b60`; read by `FUN_00493b80` for the server's `0x493d80(+0 + 1)`), `+4` **time sum** (`FUN_00493b40` adds `server tick / 16` at every mission end, `0x486bb0`), `+8` **kill counter**
(`FUN_0041fa00`, called from the client message loop `FUN_0040d9b2` at `0x410891` when a death-kind message (`kind < 2`) concerns a unit hostile to the client (relation bit 1, `FUN_0041e830`)), `+0xc` = 10 (the hall limit), the hall list at `+0x10`, the **mission list** at `+0x24`; `FUN_004a8c3f` clears `+4` and `+8` at every new game.
After the hall insert the end-of-campaign path posts `0x428` (credits, then `0x429` the hall of fame screen, [shell](../engine/shell.md)).

## 6. The saved game `game%d.sav`

Slot names (`FUN_0043ece0` and the list code `FUN_0043dc54`): `game%04ld.sav`-style zero padding (`game000%ld`, `game00%ld`, `game0%ld`, `game%ld`), the list scans `\game*.sav`; the
literals `game9998.sav` / `game9999.sav` and `game0000.sav` (read by the server start when `server+0x1ac != 0`, `0x4eb992`). The save UI
formats `game%d.sav` (`0x48850d`) as `9999 - slot`. **CONFIRMED** (full caller audit in [ui-layout 11.4](../engine/ui-layout.md#114-in-game-menu-pause-freeze)): `game9999.sav` is the automatic save written by the mission entry `FUN_0048c8a3(0)` (message `0x442`, description patch `0x37` "Restart last mission"); `game9998.sav` is written by message `0x442` with wParam 1, posted by the three town scenes' leave click right before `0x42d` (`0x4cad5d`, `0x4d0758`, `0x4d3058`, [town-worldmap 1](../engine/town-worldmap.md); description patch `0x5f` "Abort mission and return to town"); the Save dialog hides both, the Load dialog lists them. Single player never writes a `.a2c` (all writers gated by `+0x5d8 != 2`).

### 6.1 Container (CONFIRMED, `FUN_004e9816` writer, `FUN_004e9b95` reader)

| Offset | Size | Field |
|---|---|---|
| 0 | 4 | `0x26677342` ("Invalid save file" otherwise) |
| 4 | 4 | end of the server block (patched after the write; the loader skips it; the client reader seeks to it) |
| 8 | 4 | version `0x0BAD0002` ("Outdated save file" if lower; a higher one loads) |
| 0xc | 4 | length of the compressed block |
| 0x10 | n | word RLE (§2) of the server stream, `u32` = number of 16-bit words (the stream is padded to an even length) |
| end | | multiplayer saves: a 0x100-byte "Server Multiplayer save file." header (`+0x74 != 0`), out of scope |
| end | | the client tail (§6.3), written by `FUN_0048dc9f`: opened read-write, seek to the end |

Before writing, the server removes from the group list (`player+0x28`) of every human player (`+0x2c == 0`) the entries for which `FUN_0044fc20` returns 0 (cleanup pass `0x4e9886`-`0x4e990f`; INFERRED: empty groups).

### 6.2 The server stream (`FUN_004ec732`, the same routine saves and loads; MFC archive, little endian)

| Order | Content | Server field |
|---|---|---|
| 1 | u32 | `+4` **tick counter** |
| 2 | u32 | `+0` **16-tick block counter** |
| 3 | CString (length byte, `0xff` + u16 above 254) | `+0x90` map / scenario name |
| 4 | 11 x u32 | `+0x174, +0x17c, +0x180, +0x184, +0x188, +0x18c, +0x190, +0x194, +0x1a0, +0x19c, +0x198` (options; 6.11: only the first is read) |
| 5 | u32 | `+0xd4` mission / scenario id (non-zero builds the `Scenario\<n>` name) |
| 6 | u32 | `+0xd8` difficulty (applied on load only when 1..3) |
| 7 | `FUN_0052d16b`, then vtable `[0]` of the object at `[server+0x7c]+0xc` | player / object tables (INFERRED: the player list with the hero units) |
| 8 | u8 loaded flag (`+0x94` set), when 1: `FUN_0052c3da`, `FUN_0052d5cb`, `FUN_00550008` (map state), `FUN_0057468d` (script state: 1000 values, 1000 fired flags, counters, [triggers §1](../engine/triggers.md)), `FUN_0052d5b2`, `FUN_0053bbd0` | |
| 9 | u32 `0xbadface1` twice (the loader reads and ignores them) | |
| 10 | `FUN_0057a951` | |

**Tick counters after a load (CONFIRMED).** The first two words are `server+4` (tick) then `server+0` (block). The new-game branch of `FUN_004eb715` (`this+0x1ac == 0`) loads the
map and zeroes both (`0x4eba47`); the load branch (`this+0x1ac != 0`) calls `FUN_004e9b95` and skips the zeroing, so **both counters resume exactly as saved**, then `+0x94 := 1`.
The loader rebuilds the player lists, calls `FUN_0052b22a` for every unit without bit `0x8` of `+0x4c`, creates the map object (`FUN_00534ad4`, `Scenario\...` name), the path
finder (`FUN_00568c9a`), recompiles the script (`FUN_00562745(map, 0)` without reset) and restores the client-visible state. The creatures', groups' and map's own serialisers
are not decoded (open questions).

### 6.3 The client tail (CONFIRMED, `FUN_0048dc9f` writes, `FUN_0048c2e9` reads from `[offset 4] + 0x100`)

| Order | Content | Routine |
|---|---|---|
| 1 | 0x100 bytes slot description (`client+0x148`) | |
| 2 | a `.reg` tree in the [reg](reg.md) layout (`FUN_004e4bb0` + setters, `FUN_004e4a86`) | keys below |
| 3 | mission list: `u32 n`, `n x (u32, u32)`, `u32 +4`, `u32 +8` of the object at `client+0x598` | `FUN_004a8f96` / `FUN_004a9032` |
| 4 | Scenario.dll block (`ScenarioSave`, ordinal 12, `0x10003585`): 0x1000 bytes of the variable array (1024 x i32, DLL `0x10036028`), 0x140 bytes of the shop table (4 towns x 4 blocks x 20 bytes), `u32 n`, `n x {u32 index, u32 type (1 mission, 2 town), 16-byte name}`, `u32` position of the current location in the list | `ScenarioLoad` `0x10003686` |
| 5 | nine hotkey records (§3.5) from `client+0x4dc` | `FUN_0041df0c` / `FUN_0041df74` |

`.reg` keys written (`FUN_004e7018` int, `FUN_004e6e2d` string, `FUN_004e7cc2` int array, `FUN_004e7b2a` id array): `CurrentState/InBattle` (client `+0x404 & 1`), `Character/Name`
(client `+0x460`, 32 bytes), `GameOptions/{Wimpy, ShowHP, FlyingHP, Formation, Speed, ShowTimeFlow}`, `View/{X, Y}`, `SpellBook/{IsOpen, Pressed, Shortcuts}`, `Objects/Selection`,
`Objects/Group<n>` (n = 0..9, only the non-empty ones), `Inventory/IsOpen`; only when in battle (`InBattle` = 1): `Projectiles/FreeIndex`, `Projectiles/IDs`, one section `Prj<id>` per
projectile with `x, y, z, picture, dir, phase, lastaction, action, actiondir, actiontarget, actionx, actiony, actionz, actionphase, actionsegments, actionspell`, and `Fog/FirstState` +
`Fog/Data` (run lengths of the fog bit 15 over the map cells). **Value kinds (CONFIRMED `FUN_004e7b2a` id array, `FUN_004e7cc2` int array):** both write an entry of the int-array kind 6 with 4-byte elements (`shl 2`), through `FUN_004e62a6` (blob room); `Fog/Data` and the `Projectiles/IDs` are the same kind. The engine's `build_reg` writes kind 6 for every int list, a sorted root and unsorted sections as the exe's writer does, so the exe's reader accepts the tree (the file is self-describing: signature `0x31415926`, N, G, directory, D, blob; the exe's `FUN_004e488c` only checks the signature). The loader reads `CurrentState/InBattle`, `Character/Name` (default "No name") and `GameOptions/*`.

Gold and the 1000 script variables: gold is `player+0x3c` inside the server stream (players), the script variables are in the Scenario.dll block (tail item 4) and in the script state
(`FUN_0057468d`, `values`).

### 6.4 MFC archive layer of the server stream (CONFIRMED unless noted)

Read / write direction is chosen by `FUN_00401db0` (true = storing: `archive+0x14 & 1 == 0`); every serialiser below is one routine with a store branch and a load branch, and the two
branches agree field by field in everything decoded here. Primitives (little endian): `FUN_0053ba30/0053baf0` u32 write / read, `FUN_0053ba50/0053bb10` u8, `FUN_00543170/005431e0` u16
(`FUN_00543190/00543200` the signed variants, same width), `FUN_005aa981/005aa873` raw bytes (`ptr, n`), `FUN_005aa47d/005aa4f7` CString (§6.2 item 3).

* **Counted lists** (`FUN_00546610` players, `FUN_005462b0` buildings, `FUN_00546850` spell effects, `FUN_00546750` class `0x5f91a0`, `FUN_0053bbd0` virtual casters, `FUN_00546360` a group's units,
  `FUN_00546410` a unit's sub-list): `u32 count`, then `count` MFC object pointers (`FUN_005ac36a` store, `FUN_005ac3e9(CRuntimeClass*)` load, a class-checked read). The load side clears the list first.
* **Object pointer = MFC `WriteObject`** (`FUN_005ac36a`): `u16 0` null; a pointer already written: `u16 index` (`index <= 0x7ffe`) or `u16 0x7fff` + `u32 index`; a new object: the class tag (new
  class `u16 0xffff, u16 schema, u16 nameLen, name`; known class `u16 0x8000 | classIndex`; MFC standard) and then the object's `Serialize` (vtable slot 2, `+8`). The running map counter is at
  `archive+0x30`; the object's index is stored in a per-object slot (`FUN_005a120b`) and the counter increments after the class tag and before `Serialize` (CONFIRMED order in `FUN_005ac36a`;
  CONFIRMED: the first index is 1, see 6.10). A re-implementation must reproduce this tagging; indices are in write order, classes and objects share one counter.
* **Raw pointers as keys.** Several serialisers write `this` (or a stored pointer) as a plain u32; the loader maps the old value to the new object with a global map (`SetAt(old, this)`, initialised
  with `SetAt(0,0)` in `FUN_0052d16b`) and fixes stored pointers with `FUN_00546700` / `FUN_005465d0` (lookup, 0 when missing). The values are therefore arbitrary but must be unique and
  consistent: **any unique non-zero ids work** (INFERRED for the write side, CONFIRMED for the read side's use as keys).
* **XOR-protected words**: `FUN_00546740(x) = x ^ 0x5c073f4d` is applied to player `+0x3c` (gold, §6.1) and `+0xa48` on both directions.
* CRuntimeClass table (record = `name, objectSize, schema, create, base, next`): `Player` `0x5f82b8` (size `0xa80`, schema 1, base CObject); the game-object base `0x5f8240` (size `0x3c`, create `0x50d3df`);
  `Unit` `0x5f8270` (name pointer `0x5fb6e8`, size `0x208`, create `0x50db74`, base `0x5f8240`); `Building` `0x5f9098` (`0x6c`), `SpellEffect` `0x5f8310` (`0x48`),
  `Sack` `0x5f91a0` (`0x50`), `Item` `0x5f9140` (`0x54`), `Effect` `0x5f8f20` (`0x48`), `Spell` `0x5f8e68`, `VirtualCaster` `0x5f8258` (`0x44`); `Humanoid` `0x5f8288` derives from `Unit` (6.10): all schema 1, base `0x5f8240`.
* Vtables (slot 2 = `Serialize`): `Player` `0x5d1030` (`0x52d1c5`), `Unit` `0x5d0eb0` (`0x52c618`), `Building` `0x5d1268`, `SpellEffect` `0x5d1060`, `VirtualCaster` `0x5d0e78`, `Sack` `0x5d1530`, `Item` `0x5d1388`, `Effect` `0x5d1178`.

### 6.5 Server stream, annotated (`FUN_004ec732`, store branch order; CONFIRMED)

After the CString and the options, the **thirteen u32 words** are, in this exact order: `+0x174, +0x17c, +0x180, +0x184, +0x188, +0x18c, +0x190, +0x194, +0x1a0, +0x19c, +0x198` (the "11 option
words", read with `FUN_0053baf0` in the same order), then `+0xd4` and `+0xd8` (items 5, 6). Load applies `+0xd8` only for 1..3 (`0 < v < 4`). The loader first calls `FUN_004f8cc9` (resets state). Meaning of the
11 option words: 6.11 (only `+0x174` is ever read). After items 5, 6:

| Step | Routine | Writes |
|---|---|---|
| a | `FUN_0052d16b` | `u32 [0x68d2c4]+0x20` = the player manager's **next player number** (constructor 1; the add routine `0x5165dd` gives the lowest free number and sets the word to number + 1 when it is not below it; 2 in a town save, highest number + 1 in a mission; CONFIRMED); then the **player list** (`FUN_00546610`, §6.6) |
| b | vtable `[0]` of `[server+0x7c]+0xc` (store) / `[1]` on load | a polymorphic object; not decoded |
| c | `u8` loaded flag | 0 = town save, the stream continues at `FUN_0057a951` (item e); 1 = mission |
| d | flag 1: `FUN_0052c3da` = building list (`FUN_005462b0`, `Building`); `FUN_0052d5cb` = spell-effect list (`FUN_00546850`, `SpellEffect`); `FUN_00550008` map layer; `FUN_0057468d` script state (only `if DAT_0066832c == 0` on load, always on store); `FUN_0052d5b2` = **Sack** list (`FUN_00546750`, ground sacks / items on the map, INFERRED); `FUN_0053bbd0` = virtual-caster list | |
| e | `u32 0xbadface1` x 2 (written; the loader reads two u32 and ignores them), then `FUN_0057a951` | **`400` raw bytes** at the end of the stream (`FUN_005aa981(this, 400)`); `this` is the object left in ECX (INFERRED: the random generator state; not confirmed which object) |

Order on load differs only in object creation: the loader walks every player's groups' units calling `FUN_0052b22a` for units without bit `0x8` of `+0x4c`, creates the building list / spell-effect list holders
(`[server+0x7c]+0` size `0x1c` `FUN_0052bf45`, `+4` size `0x20` `FUN_0052c1e9`, `+8` size `0x1c` `FUN_0053ab10`), the map (`FUN_00534ad4`, size `0x3b8`) and the map object `FUN_0054d2d9` (size `0xa4570`, `DAT_00670e48`),
the path finder only when `DAT_0066832c == 0` (before the script state), recompiles the script and calls `FUN_004a6430(1)`. For a town save (flag 0) the loader zeroes `+0x40, +0x44, +0x5c` of every unit.

### 6.6 Player (`FUN_0052d1c5`, CONFIRMED order; field = player object offset)

| Order | Type | Field | Meaning |
|---|---|---|---|
| 1 | CString | `+0x18` | player name |
| 2 | u16 | `+4` | player number; the human is added first and is 1 (CONFIRMED `0x5165dd`) |
| 3 | u32 | `+8` | colour (constructor 1; the map loader writes the record's colour only into the players it creates, `0x5612af`-`0x561412`, so the single-player human keeps 1; CONFIRMED) |
| 4 | 8 bytes | `+0x10` | the login id pair set at the join (`0x4f1743`, `0x4f1749`; constructor 0), not the map record's flags and money; single player finds its player by name alone (`0x4f12a6`-`0x4f12ff`), the engine writes 0 |
| 5 | u8 | `+0xa44` | difficulty |
| 6 | u32 | `+0x2c` | 1 = computer-controlled |
| 7 | u16 | `+0x30` (load copies to `+0x32`) | the player's own sight bit: `1 << (abs(id) & 15)` for a human, 0 for a computer player (CONFIRMED `0x5166c4`-`0x516790`); `+0x32` = this bit with those of the players sharing vision |
| 8 | u32 | `+0x3c` XOR `0x5c073f4d` | gold ([§6.3](#63-the-client-tail-confirmed-fun_0048dc9f-writes-fun_0048c2e9-reads-from-offset-4--0x100)) |
| 9, 10 | u8, u8 | `+0x40`, `+0x41` | death code; `+0x41` = 1 once the player has entered the mission (CONFIRMED: set at `0x4f2109`, reached only from the client's message `0x4f7ea3`-`0x4f7ee4`, so humans only; cleared at the mission end `0x4ec22a`, so 0 in a town save) |
| 11 | u32 | `+0xa48` XOR `0x5c073f4d` | second protected value |
| 12 | u32 | `+0xa50` | server-tick mark (constructor 0): once above 0 and past, the player pass `0x516369` takes the player's units off the map (CONFIRMED). Set at `0x50f9c5` (a unit of type `0x42`; the condition's meaning INFERRED), `0x505dc4`, `0x516184`. The engine keeps 0 |
| 13 | u16, u16 | `+0xa54`, `+0xa4c` | stored clamped to `0x7fff`; loaded as ints |
| 14 | u32 | `+0xa5c` | mana reserve percent (constructor 95); unit `+0xa0 = max mana * it / 100` (CONFIRMED) |
| 15 | u32 | `+0x38` | player id |
| 16 | u32 | `this` | old pointer (key for the load map, §6.4) |
| 17 | 0xa00 bytes | `+0x44` | the kill count per unit type id, one byte each, 0..14 (CONFIRMED, [ui-layout 11.1](../engine/ui-layout.md#111-unit-info-panel-window-7)) |
| 18 | group list | `FUN_0052c3f3` on `player+0x28` | `u32 count`, per group `FUN_0052d932` (§6.7) |
| 19 | 0x24 bytes | `FUN_00574656` (`FUN_005aa981(this, 0x24)`); `this` = `player+0x34` (CONFIRMED `0x52d516`-`0x52d51d`; created at `0x515ee2`, constructor `0x5691c8`) | party options: `+0x1f` = the server's formation byte (0 off, 1 on, 2 auto; constructor 2), `+0x20` = the party-AI byte (constructor `0xff`), everything else 0 (CONFIRMED: no other field has a reader or writer found through `player+0x34`) |

Load tail: `+0x38` is registered, and for every unit of every group in `player+0x28`: `FUN_0052b22a(unit)` and `unit+0x14 = player`. The base-class call `FUN_00401970` is an empty function (CONFIRMED).

### 6.7 Group (`FUN_0052d932`, size `0x50`; CONFIRMED)

1. embedded polymorphic object at `group+0x20`: its `Serialize` (vtable slot 2; class not identified).
2. `FUN_00574560` on `*(group+0x3c)`: `0x50` raw bytes of that object, then its `+0x4c` sub-object (size `0x1c`, built by `FUN_005420f0(10)`, polymorphic): load deletes the old one through vtable slot 1
   (with arg 1), creates a new one and calls `Serialize`; store calls `Serialize`. INFERRED: the group's order / AI block.
3. the unit list (`FUN_00546360`: count + MFC object pointers of class `Unit`, `FUN_0050dc0f`).
4. `u32 +0x1c`, `u32 +0x40` (pointer, fixed by `FUN_00546700`), `u32 +0x44` (pointer, `FUN_005465d0`).

### 6.8 Unit (`FUN_0052c618`, class `Unit`, size `0x208`; CONFIRMED order, meanings mostly open)

Common part first: `FUN_0052cf8d` (object base `0x3c`): empty base `FUN_00401970`, `FUN_0054ffd1` (not decoded), then `u32 +4` (an id; on load non-zero ids go to `FUN_004f8cec`), `u16 +0xc`, `u16 +0xe`,
`u32 +8`, `u16 +0x18` (load forces 0), `u32 +0x1c`, `u32 this` (old pointer), `u32 +0x14` (pointer, `FUN_005465d0`). Then in this order: `FUN_00546410` (a counted MFC list of
class `0x5f...` via `FUN_0051ca31`, not decoded), the objects at `unit+0x1c8` and `unit+0x1e4` (polymorphic `Serialize`), `FUN_00515bea` (`0x18` raw bytes), `FUN_005157ee` (`0x16` raw bytes),
`FUN_00515bea`, `FUN_005114bc`, `FUN_005595a8`, `FUN_00574452` (not decoded; ECX = embedded sub-objects of the unit, INFERRED). Then the unit's own fields (store order):

| # | Type | Field | # | Type | Field |
|---|---|---|---|---|---|
| 1 | u8 | `+0x49` | 22 | u8 | `+0xa2` |
| 2 | u8 | `+0x4a` | 23 | u8 | `+0xa3` |
| 3 | u8 | `+0x4b` | 24 | u16 | `+0xa0` |
| 4 | u8 | `+0x4c` (low byte of the dword) | 25 | i16 | `+0xa4` |
| 5 | 4 bytes | `+0x50` | 26 | u8 | `+0x12c` |
| 6 | 4 bytes | `+0x54` | 27 | u32 | `+0x130` |
| 7 | 4 bytes | `+0x58` | 28 | u8 | `+0x134` |
| 8 | u8 | `+0x60` | 29 | u8 | `+0x135` |
| 9 | u8 | `+0x61` | 30 | u8 | `+0x136` |
| 10 | byte (`FUN_005464c0/e0`) | `+0x6c` | 31 | u32 | `+0x138` |
| 11 | MFC pointer | `+0x74` | 32 | u8 | `+0x13c` |
| 12 | MFC pointer | `+0x78` | 33 | u32 packed | `word(+0x14c)` \| `(+0x204 != 0) << 16` \| `(+0x1a0 != 0) << 24` |
| 13 | CString | `+0x80` | 34 | u32 | `+0x144` |
| 14-27* | 14 x u16 | `+0x84, +0x86, +0x88, +0x8a, +0x8c, +0x8e, +0x90, +0x92, +0x94, +0x96, +0x98, +0x9a, +0x9c, +0x9e` | 35 | MFC pointer | `+0x68` |
| | | | 36 | u8 flag (`+0x7c != 0`) | then `FUN_0052da4d` (not decoded) when 1 |
| | | | 37 | u8 flag (`+0x140 != 0`) | then the object's `Serialize` (size `0x1c`, `FUN_0053a600`) when 1 |
| | | | 38 | u32 x4 | `+0x5c, +0x64, +0x44, +0x40` |
| | | | 39 | byte | `+0x48` (`FUN_005464c0/e0`) |

(*) the 14 u16 are interleaved by the decompiler's `in_ECX[n]` / `+0x86` pairs: they are written in the order listed; the item numbers of the left column skip 14..27 for them.

Offsets are the decompiler's `index * 4` arithmetic (the two branches use identical offsets); the **meaning** of each field is not decoded (stats / position / HP are in the object base and the `+0x84..` pairs, INFERRED:
current / maximum value pairs). Load post-fixups: `unit+0x3c = FUN_0041e890(short +0xc)` unless virtual `[0x30]` returns non-zero (then 0); `+0x204` and `+0x1a0` come from bytes 2 and 3 of the packed word.

### 6.9 The remaining serialisers (CONFIRMED order unless noted; second pass)

Class identities (name strings read at the `CRuntimeClass.name` pointers): `0x5f9140` = **Item** (size `0x54`), `0x5f91a0` = **Sack** (size `0x50`, name pointer `0x5fbc7c`), `0x5f8f20` = **Effect** (`0x48`),
`0x5f8e68` = **Spell** (element of the unit's spell array), `Unit` has a subclass record at `0x5f8288` = **Humanoid** (size `0x254`, create `0x51207c`, base Unit; decoded in 6.10). Shared helpers: `FUN_00401970` empty; `FUN_005aab4d / 005aab7b` = MFC count (`u16`, or `0xffff` + `u32` when
`>= 0xffff`); `FUN_00543570 / 005435c0` = u32; `CList<u16>`-like lists (`FUN_005420f0(10)`, vtable `0x5d0f28`, `Serialize` `0x542230`): `count` (MFC count), then `count` elements of 2 bytes (`FUN_00421390`, INFERRED u16).

| Routine | Class / object | Layout (store order) |
|---|---|---|
| `FUN_0052cf8d` (base of every game object, size `0x3c`) | `Object` | `0xc` raw bytes (`FUN_0054ffd1`, ECX not verified); u32 `+4`; i16 `+0xc`; i16 `+0xe`; u32 `+8`; i16 `+0x18`; u32 `+0x1c`; u32 `this`; u32 `+0x14` (pointer). Load: `+4 != 0` registers the id (`FUN_004f8cec`), `+0x18` forced 0 |
| `FUN_0052029c` | **Building** (`0x52029c`, vtable `0x5d1268`) | base; `0x16` raw bytes (`FUN_005157ee`); u8 `+0x40`; u16 `+0x42`, `+0x44`, `+0x46`; u8 `+0x48`, `+0x60`, `+0x61`; u32 `+0x64`, `+0x68` (`FUN_00543570`). Load: `+0x3c = FUN_004a65d0(+0x40)` when `+0x40 != 0` else 0 |
| `FUN_0051c6b5` | **SpellEffect** (vtable `0x5d1060`) | base; u8 `+0x40`; u8 `+0x41` |
| `FUN_0052db3e` | **VirtualCaster** (vtable `0x5d0e78`) | base; u8 `+0x3c`; 6 raw bytes at `*(+0x40)` (a 6-byte sub-object built by `FUN_0055b95f`, INFERRED the same "effect6" as the cell record's `+0x34..+0x39`) |
| `FUN_0052d8de` | **Sack** (vtable `0x5d1530`) | base; u32 `+0x3c`; then `FUN_0052da4d` |
| `FUN_0052da4d` | Sack / unit pack (also unit `+0x7c`) | `FUN_00546970` = counted list of **Item** pointers (`FUN_00522e40`); u32 `+0x1c` (insertion index, constructor `0x5299b3` 0x7fff); u32 `+0x20` = **the total weight**, sum of item `+0x4a` x `+0x42` (CONFIRMED: added in `FUN_00529ae2`, taken off in `FUN_00529fb6`) |
| `FUN_0052d65a` | **Item** (vtable `0x5d1388`) | base; `FUN_00546410` (counted list of **Effect** pointers, `FUN_0051ca31`); i16 `+0x40`; i16 `+0x42`; u8 `+0x44`, `+0x45`, `+0x46`; u16 `+0x48`, `+0x4a`; u8 `+0x47`. Load: `+0x3c = FUN_00439df0(+0xc)` when `+0xc < FUN_0053e1c0()` (item type table) else 0 |
| `FUN_0051c5ed` | **Effect** (vtable `0x5d1178`) | base; u8 `+0x3c`; u8 `+0x3d`; u32 `+0x40`; i16 `+0xc` |
| `FUN_0051c505` | unit `+0x140` (CArray of **Spell** pointers, vtable `0x5d0b20`) | u32 `+0x18`; u32 `GetSize`; then elements `1 .. GetSize-1` as MFC **Spell** pointers (element 0 is not saved) |
| `FUN_00574560` | `*(group+0x3c)` (size `0x50`) | `0x50` raw bytes; a `CList<u16>` at `+0x4c` (load: delete old, create new, `Serialize`) |
| `FUN_00574452` | block at unit | `0xb8` raw bytes; a `CList<u16>` at `+0xb4` (same rule) |
| `FUN_00515bea` / `FUN_005114bc` / `FUN_005595a8` | unit sub-blocks | `0x18`, `0x40`, `0xb4` raw bytes (ECX = embedded sub-object, not verified) |
| unit `+0x74`, `+0x78`, `+0x68` | Item pointers | `FUN_00522e40` on load, `FUN_0053bc80` on store |

So a **unit's items** are Item objects: the pack at `unit+0x7c` and the held-item pointers `+0x74 / +0x78 / +0x68`; **effects on a unit** are the Effect list at the start of the unit serialiser
(`FUN_00546410`), and each Item carries its own Effect list.

**Script state (`FUN_0057468d`, ECX = the script runner / trigger object; offsets from it; CONFIRMED):** raw `4000` bytes at `+0xc784` (1000 x i32 values), `1000` bytes at `+0xe6c4` (1000 fired flags),
`0x30` bytes at `+8`, `400` bytes at `+0xa728`, `0x132c` bytes at `+0xa8bc`, u8 `+0xa48`, u8 `+0xa49`, u32 `+0xa4c`, u32 `+0xbe0c`, `+0xbe10`, `+0xbe14` ([triggers](../engine/triggers.md)).
(`+0xa728` 400 bytes is a block of the same size as the stream's last 400 bytes but a different object.)

**Map dynamic layer (`FUN_00550008`, ECX = the map object, size `0xa4570`; CONFIRMED):** store: scan positions `i = 0x807 .. 0xedec` of the two planes at `map+0x10000` and `map+0x20000` (bytes `a` = `[+0x10000+i]`,
`b` = `[+0x20000+i]`); for each `i` with `b > 0xf` collect the u32 `(i << 16) | (b << 8) | a`; then `FUN_0055fc20` writes the collected list (MFC count + one u32 per element, element order
= collection order); then the polymorphic object at `map+0x54084` (`Serialize`, class not identified); then u32 `this`. Load: `FUN_0055fc20` reads the list back, the object at `+0x54084` reads, u32
old pointer (`SetAt`), and each element is written back: `[+0x20000 + (e >> 16)] = (e >> 8) & 0xff`, `[+0x10000 + (e >> 16)] = e & 0xff`. So the dynamic layer is **a sparse list of (index, plane-2 byte > 0xf, plane-1 byte)**;
the planes themselves are rebuilt from the map file by the loader (INFERRED: plane 2 bytes `<= 0xf` are the static state). The 2 planes are not otherwise saved.

**Stream end.** `FUN_0057a951` writes `400` bytes with ECX = the object left in ECX by `FUN_004ec732` (not identified from the decompiled form; INFERRED RNG).

**Server start and `game0000.sav` (`FUN_004eb715`, CONFIRMED):** when `server+0x1ac != 0` (`in_ECX[0x6b]`) the server loads `game0000.sav` with `FUN_004e9b95` (nonzero = error code 4); when 0 it loads the map
(`FUN_005606aa`, error 5) and zeroes tick and block counters. `server+0x1ac` is therefore the "load the pending save" switch: `game0000.sav` is a **scratch slot** the client writes (the load path copies
the chosen slot there, INFERRED; the writer was not found, open question). Also clears `DAT_0068ec78` (a 32 x 32 u16 table) after the load.

### 6.10 Round 3: exact MFC tags, Humanoid, embedded objects, stream owners (CONFIRMED unless noted)

**MFC tags** (`FUN_005ac36a` object store, `FUN_005ac598` class store, `FUN_005ac3e9` load; little endian):

| Case | Bytes |
|---|---|
| null pointer | `u16 0x0000` |
| object already written, index `< 0x7fff` | `u16 index` |
| object already written, index `>= 0x7fff` | `u16 0x7fff`, `u32 index` (no flag bit) |
| new object, class not yet written | `u16 0xffff`, class record (`FUN_005aa6c9`: schema word of the CRuntimeClass at `+8`, which is **1** for every class here; then name length and name, MFC `CRuntimeClass::Store`, CONFIRMED widths u16 / u16 / bytes, `FUN_005aa6c9`), then the object body (`Serialize`) |
| new object, class already written, class index `< 0x7fff` | `u16 (0x8000 | classIndex)`, then the body |
| new object, class index `>= 0x7fff` | `u16 0x7fff`, `u32 (0x80000000 | classIndex)`, then the body |

Numbering: one counter (`archive+0x30`) shared by classes and objects; a new class takes the next index when it is written, then the object takes the next one **before** its body is serialised (so a child's
back-reference to its parent works). **Counter start (CONFIRMED, `FUN_005ac4a0` = MFC `MapObject(NULL)`, run first by every `WriteObject`):** on the first call of a storing archive it builds the store map, sets `SetAt(NULL, 0)` and `archive+0x30 := 1` (`0x5ac500`); a loading archive does the same with `+0x30 := 1`
(`0x5b80b8`, load array slot 0 = null). So the first class or object takes **index 1**, index 0 = null. `FUN_005ac356` is the overflow check (`+0x30 >= 0x3ffffffe` -> error 5). **Class record width (CONFIRMED, `CRuntimeClass::Store` `FUN_005aa6c9`):** `u16` schema (`class+8`), `u16` name length, then the name bytes (no NUL); no other field.
The reader maps the new object with
`FUN_0059f62b(count, ptr)` in the same order. A reader that meets a class tag for a class whose pointer type check fails raises error 6 (`FUN_005ac8ad`), an index above the map size error 5.

**Humanoid** (`FUN_0052d7c8`, vtable `0x5d0f40`, size `0x254`): `Unit::Serialize` (6.8), then `0x18` raw bytes at `+0x23c`, then 12 **Item** pointers for `+0x20c .. +0x238` (slots 1..12; slot 0 not saved; INFERRED equipment slots).

**The class set (closed for classes based directly on the object base; the carriers derive from `SpellEffect`, 6.12).** The `.data` records whose base is the object base `0x5f8240` are exactly `VirtualCaster`, `Unit`, `SpellEffect`, `Effect`, `Building`, `Item`, `Sack` (search of the pointer value), plus
`Humanoid` (base `Unit`), `Player` and `Spell` (base CObject). **Spell** (`0x5f8e68`, size `0x14`, vtable `0x5d1160`, `Serialize` `0x51bf44`): u8 `+8`, u8 `+9`, u8 `+0xa`, u16 `+0xc`, u32 `this`; load: `+4 =
FUN_0053e260(+8)` (spell table lookup).

**Unit embedded objects (assembly of `FUN_0052c618`, ECX per call):** `+0x20` = counted list of **Effect** pointers (`FUN_00546410`); `+0x1c8` and `+0x1e4` = embedded `CList<u16>`-style lists (vtable `0x5d0f28`, `Serialize`
`0x542230`: MFC count, then `count` 2-byte elements); raw blocks: `0x18` bytes at `+0xa6`, `0x16` at `+0xbe`, `0x18` at `+0x114`, `0x40` at `+0xd4`, `0xb4` at `*(unit+0x1c0)` (the **brain** object), and `0xb8`
bytes at `*(unit+0x1c4)` followed by a `CList<u16>` at that object's `+0xb4` (the second brain object, same shape as the group's `*(group+0x3c)`). Store order of the head: base, effects, `+0x1c8` list,
`+0x1e4` list, `+0xa6`, `+0xbe`, `+0x114`, `+0xd4`, brain `+0x1c0`, brain `+0x1c4`, then the fields of 6.8. The group's `+0x20` object is the same embedded `CList` kind (INFERRED, constructed by `FUN_005420f0(10)`).

**Server-side holders (assembly of `FUN_004ec732`):** `FUN_0052d16b` and the player list run on the global player manager `[0x68d2c4]`; `FUN_0052c3da` on `*[server+0x7c]` (buildings), `FUN_0052d5cb` on
`[server+0x7c]+4` (spell effects), `FUN_0052d5b2` on `[server+0x7c]+8` (sacks), `FUN_0053bbd0` on the **embedded** list at `[server+0x7c]+0x10` (virtual casters); the polymorphic object at `[server+0x7c]+0xc`
is called through vtable slot **0** to store and slot 0 to load (and slot 1 after the load: it is not an MFC `CObject`, there is no `GetRuntimeClass` slot); the map is `[0x670e48]`, the script runner
`[0x66832c]`. Store order check: tick, block, name, 13 words, player manager, `+0xc` object, flag `[server+0x94]`, then (flag 1) buildings, effects, map, script, sacks, casters, then the two `0xbadface1`.

**The 400-byte tail (see 6.11).** `FUN_0057a951` runs with ECX = `[server+0x170]` (a debug block, 6.11: `FUN_005aa981(this, 400)` writes the first 400 bytes of it at the very end of the stream, after the two `0xbadface1`). It is **not**
the engine's RNG: [engine/rng.py](../../engine/rng.py) models the CRT generator whose whole state is one 32-bit word (`ptd+0x14`), and no 4-byte RNG word was found in any decoded serialiser, so a reload does not
restore the CRT sequence (INFERRED: the undecoded polymorphic objects might hold one). What the 100-dword block is (a per-server table) is open. For a writer: copy the 400 bytes through, or zeros.

**Save list date (CONFIRMED).** `FUN_0043dc54` lists the directory with `FindFirstFileA` (pattern `\game*.sav`), skips directories, skips `game9999.sav` and `game9998.sav` for the Save dialog (parameter 0; the Load dialog, parameter 1, keeps
them), copies the whole `WIN32_FIND_DATAA` (0x50 dwords) into a list entry (`FUN_0044fd10`) and sorts. The date is therefore the **file system's last-write time** (`ftLastWriteTime`), not a field of the file;
the description string is the 0x100-byte block of the client tail (6.3). A writer must only set the file time normally.

**`game0000.sav`.** The literal is referenced only by the reader in `FUN_004eb715` (`0x4eb992`, taken when `server+0x1ac != 0`); `FUN_004e9816` is called by exactly two sites (the client writer `FUN_0048dc9f`, and
the network case `0x4f723d`). So there is **no dedicated writer**: slot 0 of the `game%04d` numbering (`9999 - slot` in the save UI, 6) is `game0000.sav`, written by the ordinary save when the UI slot maps to it. **CONFIRMED this round (`FUN_0043ece0`, `engine/saveslots.new_name`): the Save window's new file takes the smallest unused index from 0, so `game0000.sav` is simply the first manual save made in a folder without `game0000.sav`
(Save Game from a town scene or a mission, row 0 "new file")**; the server-side literal (`0x4eb992`, `server+0x1ac != 0` without a client-given name) is the debug / network fallback, not used by a single-player load (the client passes `this+0x248`).

**`game9998.sav`.** The two literals `game9999.sav` / `game9998.sav` appear **only** in the list filter above. A load of either goes through the generic loader (`FUN_0048db37` -> `FUN_004e9b95`): there is no special
restore. `game9998` is a mission-kind save written at the town leave click ([6 intro](#6-the-saved-game-gamedsav)), so loading it restores the state captured at that point. **CONFIRMED instant (caller audit, ui-layout 11.4):** the leave click of a town scene posts `0x442` (wParam 1) **before** `0x42d` builds the mission, so the file holds the town the party is leaving
(client `InBattle` 0, server loaded flag 0: a town save, which is what the engine writes); loading it runs `FUN_0048db37`'s non-battle branch and stands in that town's scene, i.e. "Abort mission and return to town" = the state just before the mission started.

**Mission list of the client tail (`FUN_004a8f96`, 6.3 item 3; CONFIRMED this round).** `u32 count`, then per entry two raw u32 (`FUN_004a88db`: entry `+0` = an id, `+4` = a flag, built by `FUN_004a879f(id, 1)`), then the client object's `+4` (the time sum) and `+8` (the kill counter), see section 5. The list is filled by exactly one call, `FUN_004a8df6(1)` at the client start (`0x481344`:
"add id 1 unless an entry with that id and a non-zero flag exists"), so **a single-player save always holds `count = 1`, entry `(1, 1)`**; the engine writes that (`savegame.MISSION_LIST`) and `(time sum, hero kills)` as the tail words (the kill counter is stood in for by the human's monster kills, INFERRED).
object at `client+0x598`). It is a list kept by the same object that holds the hall of fame, read back by `FUN_004a9032`; what the entries mean (INFERRED: a played-missions / medals list, entries = mission id and value) is not decoded.

### 6.11 Round 4: the last three objects, option words, server constructor (CONFIRMED unless noted)

**Server constructor `FUN_004e957b`** (allocates and defaults; `this` = server): `+0x7c` holder = static `DAT_0068e218` (`+0` buildings, `+4` spell effects, `+8` sacks, `+0xc` unit container, `+0x10` embedded virtual-caster
list); globals `DAT_0066832c` (script runner), `DAT_0068d2dc` (unit container), `DAT_00672f64`, `DAT_0068d2c4` (player manager), `DAT_00670e48` (map) start 0; `+0x170` = a 400-byte zeroed block (`FUN_0057a925` =
`memset(this, 0, 400)`); counters `+0`, `+4` = 0; **option word defaults**: `+0x174, +0x17c, +0x180, +0x184, +0x188, +0x18c, +0x190, +0x194, +0x198, +0x19c, +0x1a0` = **0**, `+0x178` = 0 (not saved), `+0x1a4` = 1,
`+0x1a8` = 1, `+0x1ac` = 0 (load switch), `+0xd4` = 0, `+0xd8` = **2** (difficulty), `+0x94` = 0.
`FUN_004eb356` (server start; arg `p`): `+0x74 = (p < 2)`, `+0x70 = (p > 0)`, `+0x1a8 = (+0x74 != 0)`, `+0x8c = 0`, `DAT_006044c4 = this`, then creates the 29 command slots at `+0xf8..`, the **unit container**
(`DAT_0068d2dc`), a second container (`DAT_00672f64`), the `[server+0x7c]+0xc` **unit container**, and the player manager (`FUN_0051628e`). The map loader `FUN_005606aa` (new-game branch) sets `+0x74 = (map+0xd8 > 1)`, `+0x178 = (+0x74 == 0)`,
`+0x1cc = map+0xdc`, `+0x1a4 = (+0x74 == 0)`, then sets unit `+0x1a0 = 1` for units of players whose relation to the local player `& 7 == 0`; **it does not touch the 11 saved option words**.

**`[server+0x7c]+0xc` and `DAT_0068d2dc` = the unit container** (`FUN_0052b19a`, vtable `0x5d1598`, size `0x20`, a list base `FUN_0053c3f0`; the same class as `Player+0x24` / the group list):
slot 0 = `FUN_0052c500` -> `FUN_00546360`: `u32 count`, then `count` MFC **Unit** pointers (MFC back-references to units already written inside the groups, so most are `u16 index`); slot 1 (after load) calls virtual
`+0x24` of every unit (post-load init). Written right after the player list.

**`map+0x54084`** (constructed by `FUN_0055f360(10)`, a `CMap` with 17 buckets, vtable `0x5d1ab8`, slot 2 `Serialize` = `FUN_0055f6b0`): MFC count, then per entry `u16 key` (`FUN_00421390`, 1 element) and a **60-byte value**
(`FUN_0055fff0`, local buffer `0x3c`; raw, its pointers are repaired afterwards, 6.12). Load: for each entry `FUN_0055f430(key, value)` inserts. The map object (`0xa4570`, base = the unit-container class at `+0x5400c`) also embeds lists at `+0x54068` (`CList<u16>`), `+0x54190`, `+0x58d88`,
`+0x92ecc`, `+0xa44f4`, `+0xa4510` that `FUN_00550008` does **not** save (rebuilt from the map file / script).

**`[server+0x170]` (400 bytes)** is a **debug / trace state block**, not the RNG: `+0` = "Turn tracing" flag (Alt+T, `FUN_00578910` case 3), `+4` = "Script tracing" flag (case `0x13`); the rest is the zeroed remainder
(timing and XP statistics for the Alt-keys of the same handler). A writer emits **400 zero bytes** (what the constructor creates); the loader restores whatever was saved (harmless).
**Tolerance of the engine's RNG marker (CONFIRMED by an offset scan of every access through `[server+0x170]`): the block is touched only at `+0` and `+4` (the two trace flags, `0x57000a`, `0x574e45`, `0x578aa7`, ...); the other 392 bytes are never read by constant offset, so the `RNG2` marker in the last 8 bytes is ignored by the original** (an original file's flags are copied through unchanged by `savemerge`).

**The 13 option words.** Saved order: `+0x174, +0x17c, +0x180, +0x184, +0x188, +0x18c, +0x190, +0x194, +0x1a0, +0x19c, +0x198`, then `+0xd4`, `+0xd8`. Defaults 0 (ctor above); the single-player start path
(`FUN_004eb356`, `FUN_004eb715`, map loader) assigns none of the eleven, so **a world built by the engine should write eleven zeros** (CONFIRMED defaults; the words' consumers were not traced: address search shows
`+0x17c` / `+0x1a0` used by dozens of unrelated routines because of field-offset collisions, so no meaning is claimed). `+0xd4` = scenario id (`Scenario\<n>` name; **write the real mission id for a mission save, or 0 for a map without one**) and
`+0xd8` = difficulty (1..3 applied on load; default 2). Not saved but derived at load: `+0x178`, `+0x1a4`, `+0x74`, `+0x1cc`.

**Consumers of the 11 option words (CONFIRMED, whole-listing scan of every `[reg+0x174 / 0x17c .. 0x1a0]` access, then filtered to the server object: base loaded from `ds:0x6044c4`, or the store / load branch of `FUN_004ec732`).**
Writers: only the constructor (`FUN_004e957b`: zeros, `0x4e96ef..0x4e97a5`) and the load branch of `FUN_004ec732`; **no routine of the exe ever assigns them** (the lobby / game-kind code, `FUN_004eb356`, `FUN_004eb715` and the start-game handlers do not).
Readers: **only `+0x174`**, in the map's unit-record loop `FUN_00561bf9` (called from the map loader `0x560b42`, list `map+0x3a4`): `if (server+0x174 != 0 && owner_player+0x2c != 0) skip the record` = "do not create the units of computer players" (a
multiplayer game option, the owner player's `+0x2c` is non-zero for computers, 6.1). **`+0x17c, +0x180, +0x184, +0x188, +0x18c, +0x190, +0x194, +0x198, +0x19c, +0x1a0` have no reader at all** (every other hit of those offsets in the listing is a different object: units `+0x194 / +0x198 / +0x19c / +0x1a0` = the scenario booleans / flag set by `FUN_00560c20`, scene windows, the client's
object tables); they are dead fields kept in the format. **Single player: all eleven are 0 and stay 0** (the engine's eleven zeros are exactly what the exe writes; `+0x174 = 0` = the map's AI units are created). A loaded file with `+0x174 != 0` (multiplayer origin) would skip the computer players' map units; the engine does not model that (the option words are passed through by `savemerge`).

### 6.12 L10e-A: the mission branch and the raw-block layouts (CONFIRMED unless noted; REA this round, code `serverstream.py`, `serverblocks.py`)

**Corrections to 6.5-6.11.**
* **The first `0xc` raw bytes of every object are its Position, not vtable / id / `+8`** (CONFIRMED asm `0x52cfa9`: `FUN_0052cf8d` calls `FUN_0054ffd1` with `ECX = *(object + 0x10)`; that routine is `memcpy 0xc`). Layout (unit-struct "Position"): `+0` cell x u8,
  `+1` cell y u8, `+2` u16 packed `(y << 8) + x`, `+4` / `+5` sub-cell x / y (`0x80` = cell centre; full coordinate = cell * 256 + sub), `+8` u32 stale pointer to the map object (`0x670e48`), `+6 / +7` unnamed. This is where a unit's **position** is saved
  (`Base.pos`, `serverblocks.POSITION`, `position_raw`). An object that was never on a map holds the constructor's value (`0x54fa22`: cell 0 / 0, sub-cell `0x80` / `0x80`, no map = `position_raw(0, 0)`), which the town saves write; the start placement overwrites it (`0x4f2f32`).
* **`group + 0x20` is an embedded `CList<u16>`** (CONFIRMED group ctor `FUN_0052ae43`: `FUN_0053c3f0` list base at `+0`, `FUN_005420f0(10)` at `+0x20`, `0x1c` bytes up to `+0x3c`, GroupAI record at `+0x3c`, `+0x40 / +0x44` = 0, `+0x48 / +0x4c` = 0 and not saved).
* Unit store order of the head (assembly `0x52c618`, CONFIRMED): base, effects, `+0x1c8` list, `+0x1e4` list, then raw `0x18` at **`unit+0xa6`**, `0x16` at **`+0xbe`**, `0x18` at **`+0x114`**, `0x40` at **`+0xd4`**, `0xb4` at `*(unit+0x1c0)` (mover), `0xb8` at `*(unit+0x1c4)` (brain) + its `CList<u16>`.

**Mission branch** (flag 1; `Mission` in `serverstream.py`; store order CONFIRMED `FUN_004ec732`): `u32 count` + `Building` objects (`FUN_0052c3da` -> `FUN_005462b0`), `u32 count` + `SpellEffect` objects (`FUN_0052d5cb` -> `FUN_00546850`), the **map layer**, the **script state**,
`u32 count` + `Sack` objects (`FUN_0052d5b2` -> `FUN_00546750`), `u32 count` + `VirtualCaster` objects (`FUN_0053bbd0`: `FUN_0053bca0` count, `FUN_0053bc80` per object), then the two `0xbadface1` words and the 400-byte block. The loader ignores the two words.
Back-references: a building / effect / sack / caster body only holds raw pointer keys (`Base.ptr`, `link`), no MFC pointers, except the Sack's item list (new `Item` / `Effect` objects) and what the unit lists already wrote.

| Part | Layout (`FUN_00550008`, `FUN_0055fc20`, `FUN_0055f6b0`) |
|---|---|
| map layer | `ucount` (`FUN_005aab4d`: u16, or `0xffff` + u32) + `count` u32 `(index << 16) \| plane2 << 8 \| plane1` (store scans `i = 0x807 .. 0xeded`, plane-2 byte `> 0xf`; load writes `[+0x20000 + i] = plane2`, `[+0x10000 + i] = plane1`); then the `CMap` at `map+0x54084`: `ucount`, per entry u16 key + 60-byte value (`FUN_0055fff0`); then u32 `this` (the map's pointer key, `SetAt`) |
| script state | `4000` + `1000` + `0x30` + `400` + `0x132c` raw bytes, u8, u8, u32 (`FUN_00543570`), u32 x3 (`FUN_0057468d`, below) |

**Cell record** (60-byte CMap value, key = the cell word; **CONFIRMED** field offsets from effects.md 6.4 / unit-struct "Cell record effect"): `+0` saved cost byte, `+1` saved block byte, `+2` used-slot count, `+0x14 + 4k` six carrier slots (Wall of Fire 0, Poison Cloud 2, Wall of Earth 3,
Light 4, Darkness 5; `SpellEffect` pointer keys), `+0x34..+0x39` the 6-byte trap effect (`+0x34` spell id, `0x17` Teleport, `+0x38 / +0x39` destination x / y), `+0x3a` u16 the cell's index word. A fresh-load map has records only where a map record or an
instant made one (traps, area effects); the CMap walk order is hash order (`serverblocks.cmap_order`, INFERRED standard MFC: 17 buckets, `key >> 4`, head insertion), the loader inserts by key so any order loads.
**The record's pointers are repaired after the load (CONFIRMED):** the loader calls `0x5595e5` at `0x4ecfa5` (after the units and lists, loaded flag 1 only); it walks the whole CMap and runs `0x5596ff` on every record, which looks `+4` / `+8` (ground / air occupant), `+0xc` (structure), `+0x10` (pile),
`+0x2c` / `+0x30` (ground / air stamp) and the six slots `+0x14 + 4k` up in the load pointer map (`server+0xdc`, `0x5a11e9`) and stores the record back. 0 is skipped; a value that is not a key stays as saved, i.e. a wild pointer, so a writer must store the object's own pointer key or 0. (`FUN_0055c420` is only the record's empty destructor.)

**Script runner block** (`FUN_0057468d`; the offsets are from the runner / server object): `+0xc784` 1000 x i32 values, `+0xe6c4` 1000 fired flags, `+0xbe0c` mission-complete counter, `+0xbe14` fail cause ([triggers](../engine/triggers.md)); `+0xa8bc` 0x132c bytes = **8 header bytes + 70 x 70 relation matrix**
(`[a * 0x46 + 8 + b]`, bit 1 = at war, ai.md 4: CONFIRMED arithmetic `0x1324 + 8`; the header is INFERRED); the remaining blocks and scalars are named in the next paragraph.

**Runner blocks and scalars (CONFIRMED by REA this round: constructors `FUN_00568c9a` / `FUN_0056811b` / `FUN_005680ba`, the per-pass routines `FUN_0056920c`, `FUN_0056fe4d`, `FUN_0056f2b5`, `FUN_0057aee0`, `FUN_0057998c`).**
* **`+8`, 0x30 bytes = a stopwatch object** (the runner holds four, `+8 / +0x38 / +0x68 / +0x98`, constructor `FUN_0055f290`): `+0` / `+8` u64 `QueryPerformanceCounter` start / now (`FUN_0055f2d0` takes the start, `FUN_0057aee0` the end), `+0x10` u64 `QueryPerformanceFrequency`, `+0x18` elapsed ticks, `+0x1c` elapsed / `+0x20`,
  `+0x20` = frequency / 1000 (ticks per ms), `+0x28` u64 milliseconds. Pure profiling (shown by the Alt-key trace output, 6.11); **but `FUN_0057aee0` does `div [+0x20]`, so a loaded all-zero block divides by zero at the next AI pass** (`FUN_0056920c`, `0x569287`). The engine therefore writes a constructed block (`missionsave.stopwatch_block`: 10 MHz,
  `+0x20` = 10000) instead of zeros; a block taken over from an original file keeps its own machine's values.
* **`+0xa728`, 400 bytes**: `memset 0` at reset (`FUN_0056811b`, `0x568a66`) and no other access by constant offset anywhere in the exe (the next block `+0xbc08` is the same): dead, always zero; written as zeros (exact).
* **`+0xa48` / `+0xa49` (u8)**: reset to 0 (`0x5680e3`, `0x5692b5`); no routine ever sets them non-zero: dead flags, written 0 (exact). **`+0xa4c` (u32)**: the AI pass counter (`+1` per `FUN_0056920c` and `FUN_0056fe4d` call, `0x569275`, `0x5692c5`, `0x56ffa6`; reset 0), used as the divisor of the per-pass averages of the trace output (`0x570023`,
  `0x578f17..`, only while the Turn-tracing flag of the debug block is set): the engine writes `max(1, tick // 16)` (INFERRED cadence; the value only matters for a trace the engine never switches on).
* **`+0xbe10` (u32)** = "a human-owned unit has been seen" latch of `FUN_0056f2b5` (per script pass: it walks the map's unit list `map+0xa456c`, counts the units of players with `+0x2c == 0`; the first pass that finds one sets `+0xbe10 = 1` and calls the one-shot stamp `FUN_00558aab`, simulation.md; once set, a pass that finds none raises the fail cause `+0xbe14`).
  A mission save written after the first pass has it 1 (otherwise the loaded game would stamp the block a second time); a mission-start save (`game9999`, tick 0) has 0. The engine writes `1` when `tick > 0` and a human exists. (`+0xbe08`, the neighbour set when a human stands in the stamp area, is not saved.)
* **`+0xa8bc` header** (the relation matrix object, constructor `FUN_0057998c`: `memset(+8, 0, 0x1324)`, bytes `+0, +1 = 1`, `+2, +3 = 0`; bytes `+4..+7` = a pointer to the runner written by `FUN_00576fb1`, never read): the engine writes `01 01 00 00` + a zero pointer.

**The carrier classes (CONFIRMED this round: `CRuntimeClass` records `0x5f8328` `PointEffect` (size `0x50`), `0x5f8340` `AreaEffect` (`0x54`), `0x5f8e50` `SpellTransport` (`0x54`), all with base `SpellEffect` `0x5f8310`; their vtables `0x5d10a0`, `0x5d10e0`, `0x5d1120` override `Serialize`).**
The earlier "closed class set" (6.10) searched only for classes whose base is the object base `0x5f8240`; these three derive from `SpellEffect` and are what the effect list `[server+0x7c]+4` really holds, tagged with their own class names. After the `SpellEffect` part (base, `+0x40`, `+0x41`) each appends:
**PointEffect** (`FUN_0051c7e5`): MFC object pointer `+0x4c` (the **effect** it applies: read with the class check `Effect` `0x5f8f20` at `0x51ca31`), u32 `+0x48` (the target's pointer key, remapped on load by `FUN_005432c0`, a miss gives 0). **AreaEffect** (`FUN_0051c88e`): u8 `+0x4c`, `+0x4d`, `+0x4e`, `+0x4f`, u16 `+0x50`, MFC object pointer `+0x48`
(CONFIRMED: `+0x4c` = stamped flag, set `0x5184b6`, cleared `0x518657`; `+0x4d` = radius of the square, `0x5185c7`; `+0x4e` direction, `+0x4f` step, `+0x50` = ticks left; the object is the **effect** it applies, called through its slot `+0x3c` at `0x5186de`). **SpellTransport** (`FUN_0051c718`, the missile carrier): MFC pointers `+0x48` and `+0x4c`, u16 `+0x50` (effects 6.1: `+0x50` = the flight ticks left; the pointers are the carrier it delivers, read with a class check: any `SpellEffect` at `+0x48` (`0x5176fd`), an `AreaEffect` at `+0x4c` (`0x517bc4`)).
**The effect object** at a carrier is an `Effect` (6.9) or the derived **`Effect_DirectDamage`** (`CRuntimeClass` `0x5f8f38`, size `0x60`, base `Effect`; vtable `0x5d11d0`, `FUN_0051c68d`: the `Effect` part, then the 0x18-byte attack record at `+0x48`, layout `serverblocks.BLK_A6`: `+0x5b` elemental minimum, `+0x5c` spread, `+0x5d` element) (CONFIRMED). It is a new object at the carrier, so a reader must know the second class: without it a save with a burning Wall of Fire or a flying Fire Ball fails the "unknown class" check.
`allods2.formats.serverstream` now types all four (`SpellEffectObj.kind`, `EFFECT_TAILS`, tests `test_serverstream_mission.py`): **before this an original mid-mission save with any active carrier failed the "unknown class" check of the reader** (`ArchiveError`, the whole mission branch then stayed raw).
The pointer `+0x3c` is the **caster** (`0x518793`: null = no attacker credit and no hit reaction, CONFIRMED) and is **not** serialised; the constructor's 0 stays, so after a load an original wall still burns and expires but credits nobody. `+0xc` = the spell id (`0x5186b0`), so the exe does restore its area carriers. The constructors (CONFIRMED) give the remaining words: `+0xe` = 2 * spell + 8 on the effect and + 9 on the carrier (`0x51ba95`, `0x51bb7a`, `0x51bc9b`), the area's `+8` = mode 0 / 1 / 2 (`0x517c42`, `0x51bd06`, `0x51bd2b`), a point carrier's position = its target's (`0x51792a`), a transport's = the **caster's** (`0x518d77`), its `+0xc` / `+0xe` = 0.
**Write and restore (`missionsave.carrier_object` / `carrier_from_object`):** the engine writes these classes with their effects and rebuilds its carriers, and the cell slots that point to them, from the stream (before, it wrote the inert base `SpellEffect`: its tick `0x5177d5` is empty and never sets the done flag, so in the exe such a wall stayed for the rest of the mission and did nothing). As in the exe the rebuilt carrier has no caster. The level is not in the stream: a damage carrier takes the lowest level whose record has the same minimum and spread (nothing else depends on it; DECISION), the others keep their effect and need none. The start tick of a field is derived from its step (3 ticks each), the length of a flight from start, aim and speed. An inert `SpellEffect` (older engine saves) is skipped, and a slot whose carrier is not in the stream stays empty.

**Building, SpellEffect, VirtualCaster, Sack scalars (CONFIRMED this round: constructors `FUN_0051fd8c` / `FUN_0051ff33`, `FUN_00517719`, `FUN_0050da58`, `FUN_0052a53b`'s class, serialisers `FUN_0052029c`, `FUN_0051c6b5`, `FUN_0052db3e`, `FUN_0052d8de`).**
* **Building** (size `0x6c`): `+0x3c` = pointer to the data.bin structure record (not saved: the loader recomputes it with `FUN_004a65d0(+0x40)` when `+0x40 != 0`, else 0); the object base `+0xe` also holds the type; **`+0x40` u8 = the structure type id** (the index of the structure in `data.bin`,
  looked up by name in the ctor), `+0x42` u16 HP (starts at `+0x44`), `+0x44` u16 max HP (= param 3), `+0x46` u16 flags (not written by the ctor: the engine's `FLAG_DESTROYED` word, INFERRED), **`+0x48` u8 = param 2** (sight / scan range), the 0x16-byte block at **`+0x4a`** (the same stat block as a unit's `+0xbe`, ctor `FUN_005155dd` = `memset 0`; nothing writes it for a structure: zeros),
  **`+0x60` / `+0x61` u8 = footprint W / H** (params 0 / 1; a sized placement (bridges) stores the placed size instead), **`+0x64` / `+0x68` u32 = params 4 / 5** (Passability / BuildingPresent masks; sized placement: `0` and `0xffffffff`). The loader keeps them as stored (no re-derivation: `FUN_0056d22b` reads `+0x60`), so a writer must fill them from `data.bin`:
  the engine does (`missionsave._building_params`). **Correction of the earlier INFERRED mapping:** `+0x40` is the type, not an "intact" flag (a `1 / 0` there made the loader look up structure type 1 or leave `+0x3c` null).
* **SpellEffect** (size `0x48`, ctor `FUN_00517719`): `+0x3c` pointer (not saved), **`+0x40` u8 = "finished" flag** (ctor 0, set to 1 at five completion points `0x517a98`, `0x517e64`, `0x5182ad`, `0x5189ad`, `0x518f7a`), **`+0x41` u8 = 1 at construction** (a gate read by the carrier tick `0x5179db`, never changed). The engine writes the ctor values `0, 1`
  (a live carrier); the earlier "spell id / point-area bits" mapping was INFERRED and is dropped (the spell is `+0xc`, the rest is in the derived class and its effect, see above).
* **VirtualCaster** (size `0x44`, ctor `FUN_0050da58`): `+0x3c` u8 = 0 at construction (INFERRED: the caster's state byte, the engine writes `0xd` / `0xe`), `+0x40` = pointer to a 6-byte heap object (`FUN_0055b95f`) whose bytes are saved raw = the `effect6` of a cell record (spell id, power, target / destination).
* **Sack** (size `0x50`): **`+0x3c` u32 = the pile's gold** (CONFIRMED by combat.md / items.md: `pile+0x3c += gold`), `+0x44` (the "main hero's pile" flag) is not saved; then the pack list, `+0x1c`, `+0x20` (`FUN_0052da4d`).

**Unit blocks and head words (CONFIRMED names from [unit-struct](../engine/unit-struct.md) 3 / 11, applied this round in `serverblocks.BLK_A6` / `BLK_BE` / `BLK_D4` and written by `missionsave.unit_object` from the unit's `CombatStats`):**
* `r50` / `r54` / `r58` are `u32` (not byte quads): `+0x50` current **order id**, `+0x54` **state** (the tick routine `FUN_0050f12c` switch: 0 idle, 1 step, 2 pick up, 3 melee, 0xd cast / shoot at an object, 0xe cast at a cell, 0xf use, 0x10 dead), `+0x58` **attack sub-phase** (0 start, 5 wind-up, 7 recovery).
  `d5c` = `+0x5c` target object (state `0xd`; a pointer key remapped on load), `b60 / b61` = target cell (state `0xe`). `d64` = `+0x64`: the carrier / Spell object pointer of a cast or, for an armed melee swing, the weapon's `castSpell` number copied at the end of the wind-up (`0x50f41e`, together with `+0x68` = the weapon and state := `0xd`);
  the engine writes 0 (INFERRED harmless: a swing in progress with a weapon spell resumes as a plain swing). `d40` = last attacker, `d44`: no reader decoded (the engine's wrapper word, DECISION).
* **Attack block `+0xa6` (0x18):** `+0` s16 to-hit, `+2 + 2k` six skills, `+0xe` / `+0xf` physical min / spread (`+0xb4` / `+0xb5`), `+0x10` kind, `+0x11` / `+0x12` second part, `+0x13` / `+0x14` / `+0x15` elemental min / spread / element (`+0xb9..+0xbb`).
  **Armour block `+0xbe` (0x16):** s16 defence, s16 absorption, six s16 protections (`+0xc2 + 2k`, phys never read), six u8 resistances (`+0xce + k`). **Bonus accumulators `+0xd4` (0x40):** s8 x4 attribute bonuses, s16 speed `+0xd8`, max HP `+0xdc`, HP regen % `+0xde`, max mana `+0xe0`, mana regen % `+0xe2`, scan x 256 `+0xe4`, to-hit `+0xe6`, six skill words `+0xe8`,
  u8 damage min / max `+0xf4 / +0xf5`, elemental min / max / element `+0xf9..+0xfb`, a second armour block `+0xfe` (the equipped items' sum). The loader keeps all of them as stored (it recomputes nothing: the original reads the block for combat), so the engine writes the numbers its combat code uses (a zero armour block would give every loaded unit no defence).
  **The unit's words are the effective values, the bonuses included (CONFIRMED):** the merge `0x5113e7` adds `+0xd8` to the speed `+0x8c`, `+0xda` to the capacity `+0x92`, `+0xdc` to max HP `+0x96`, `+0xe0` to max mana `+0x9c`, `+0xe4` to the sight word `+0xa4`, the block `+0xe6` to the attack block `+0xa6` and the block `+0xfe` to the armour block `+0xbe`;
  the recompute `0x51366b` leaves in `+0x84..+0x8a` the attributes with their signed bonus bytes, and in `+0xa8 + 2k` (k = 1..5, `0x513c48`-`0x513da1`) `clamp(+0x116 + 2k, 0..100) + bonus +0xe8 + 2k`: `+0x116 + 2k` holds the base skill, and the general skill (k = 0) gets no bonus.
  The engine writes them all (`missionsave.unit_object`, `savegame.hero_unit`) and takes the base values back as word - bonus byte and from `+0x116` (`savegame.base_attributes`, `base_skills`), so the equipment counts once after loading an original save. A monster's spell protections sit in its `+0xfe` block only (never merged).

**Load fix-ups of raw pointers (CONFIRMED vtable slot 9, `Unit` `0x52cef7`, `Humanoid` `0x52cf7a`, called through the unit container's slot 1 after the load).** The raw mover / brain blocks hold process pointers, remapped through the old-pointer map (`FUN_005a11e9`; a missing key keeps the old value):
mover `+0x7c` (`FUN_00559681`); brain `+0xc, +0x10, +0x18, +0x20, +0x28, +0x30, +0x68` (`FUN_00576d00`); unit `+0x40, +0x44, +0x5c, +0x64, +0x68` (`FUN_005432c0` / `FUN_00546550` / `FUN_00546590`). A writer therefore stores a unit's `Base.ptr` key (any unique non-zero value) in each pointer that must survive and 0 otherwise.

**Raw unit blocks, named fields** (`serverblocks.py`, one `Layout` per block with offset / size / tag per field; unnamed bytes stay raw so write-back is exact; the tables are the single record, only the headline is repeated here):

| Block | Size | Fields the engine needs for resume |
|---|---|---|
| Position (object base) | 0xc | cell x / y, packed cell word, sub-cell x / y, world pointer (C) |
| Mover `*(unit+0x1c0)` | 0xb4 | facing `+0` and target facing `+1`, step target `+6`, waypoint counter `+9`, turn rate `+0xa`, step origin `+0x70`, path dest `+0x74` / tail `+0x76`, wait ticks `+0x78`, follow pointer `+0x7c`, stamp cell `+0x80`, arrived `+0x90`, new-path flag `+0x98`, turn state `+0x9d / +0xa0 / +0xa4`, step length / ticks / tick / dir8 `+0xa8..+0xae`, dx / dy `+0xb0 / +0xb1` (all C, unit-struct 7.1) |
| Brain `*(unit+0x1c4)` | 0xb8 | anchor `+0`, patrol waypoint `+2`, mode `+8`, order `+9`, destination `+0xa`, target / leader / approach / pool / cast-target / spell / structure pointers (`+0xc, +0x10, +0x18, +0x20, +0x28, +0x30, +0x68`, remapped on load), range `+0x14`, retry `+0x15`, cast cell `+0x3c`, withdraw / wimpy `+0x40 / +0x44`, stopped `+0x50`, cast kind / valid `+0x5c / +0x60`, follow distance `+0x70`, auto-spell `+0x78`, teleport `+0xb0` (C, unit-struct 8.1); `+0xb4` = stale pointer of the patrol list (INFERRED replaced by the stream's `CList<u16>`) |
| `unit+0xa6` / `+0x114` | 0x18 | six skill words at block `+2 + 2k` (`+0xa8..` and its copy `+0x116..`; C copy ctor / `FUN_00514ea1`) |
| `unit+0xbe` | 0x16 | defence `+0`, absorption `+2`, protections `+4..`, resistances `+0x10..` (6.12, written from `CombatStats`) |
| `unit+0xd4` | 0x40 | the bonus accumulators, fields in 6.12 (CONFIRMED unit-struct 11) |
| group AI `*(group+0x3c)` | 0x50 | group order `+0x20`, centroid `+0x24 / +0x28`, reach `+0x2a..+0x2c`, pool radius `+0x2d` / base `+0x38`, seen-once `+0x30`, passes `+0x34`, speed `+0x44`, active `+0x45`, awake `+0x48` (C, ai.md 2) |

Fields of the unit's own store (6.8) that the engine resumes, by name: HP / max HP / mana / max mana = `words[8], [9], [11], [12]` (`+0x94 / +0x96 / +0x9a / +0x9c`), regeneration words `[10]`, `[13]`, accumulators `b_a2 / b_a3`, orders `r50` (order) / `r54` (state) / `r58` (attack phase), `b60 / b61` (cast cell),
`b6c` tick timer, `d5c` (target id), `d64` (carrier / weapon attack id), `d138` rest clock (absolute tick), `b13c` death-handled flag, `d144` effect mask, `d40` last attacker pointer, effects = the Effect list, `list1c8` / `list1e4` = the two path lists (packed cells, front first), `d130` XP sum,
group order and anchors = `GROUP_AI.order` + `Brain.anchor`. **Engine mapping for L10e-B**: `serverblocks.UNIT_MAP` lists stream field -> engine `Unit` / `Mover` attribute; building HP / state (`BuildingObj`) is not named yet (see open questions), sack contents = `SackObj.pack` items + the pile cell in `base.raw12`.

## 7. Code

`allods2.formats.saves`: `parse_a2c / build_a2c / load_a2c` (`Character`, `Identity`, `Stats`, `ItemPacket`, `Item`, `encode_item / decode_item`), `parse_famehall / build_famehall`, the byte layer (`checksum`, `xor_stream`,
`rle_encode / rle_decode`). `Character.layout` keeps the header flags and junk bytes, so a parsed `.a2c` rebuilds byte for byte.

**Saved game (L10b, tests `tests/test_saves_l10b.py`, `tests/test_saves.py`).**
* `parse_save(data)` / `SaveGame.pack()`: byte-exact round trip. Errors: `ValueError("Invalid save file")` (bad magic, or fewer than 16 bytes), `ValueError("Outdated save file")` (version below `0x0BAD0002`; a higher version
  loads and is written back as stored), `ValueError` for a truncated file, a server block whose end disagrees with the header, or trailing bytes after the client block. **Multiplayer**: the 0x100 bytes after the server block
  start with `"Server Multiplayer save file."` (§6.1) -> `MultiplayerSave` (a `ValueError` subclass, message says single player only). INFERRED: the exact text is the one named in §6.1 and the check is a prefix match at the server block end.
* `SaveGame.stream` = the decompressed server stream, padded to an even length; `ServerHead` types the head (§6.2 items 1-6) and keeps everything after it raw in `rest` (players, objects, script state, the 400-byte tail:
  unknown bytes are never dropped); `SaveGame.archive()` is an `MfcReader` over `rest` for the later steps.
* `allods2.formats.mfc`: `MfcWriter` / `MfcReader` (u8 / u16 / u32 / raw / counted-list u32 / CString) and the object-pointer scheme of §6.10: null `u16 0`; back-reference `u16 index`, `0x7fff` + `u32 index` from `0x7fff`; new class
  `0xffff, schema, nameLen, name`; known class `0x8000 | classIndex`, `0x7fff` + `u32 0x80000000 | classIndex` from `0x7fff`; one counter for classes and objects, the object's index taken before its body (a child can refer to its parent).
  The reader registers the (created, still empty) object before `load`. `MfcClass(name, schema=1, create, load)` is the class table entry. **Decision (INFERRED)**: the first index is 1 (`first_index` parameter to change it when a real save disagrees);
  the class record is `u16 schema, u16 nameLen, name` (CString-free, MFC `CRuntimeClass::Store`); a class whose schema differs from the table's is refused; an unknown class name or an index outside the map raises `ArchiveError` (the exe's errors 5 / 6).
* `ClientTail` (§6.3): `description`, `reg` / `reg_bytes`, `missions`, `mission_tail`, `scenario` (`ScenarioState`: 1024 `variables`, the `0x140` `shops` with `shop_block(town, block)`, `locations` of `Location(index, type, name16)` with `.text`,
  `current`), `hotkeys` (nine `Hotkey(a, b, data)`). `reg_bytes` is the stored image (so a loaded file writes back exactly); `ClientTail.state` is the typed `ClientState` view of the tree (`CurrentState/InBattle`, `Character/Name`
  (default `"No name"`), `GameOptions/{Wimpy, ShowHP, FlyingHP, Formation, Speed, ShowTimeFlow}`, `View/{X, Y}`, `SpellBook/{IsOpen, Pressed, Shortcuts}`, `Objects/Selection`, `Objects/Group<n>`, `Inventory/IsOpen`, and for a battle
  save `Projectiles/{FreeIndex, IDs}`, sections `Prj<id>` (16 fields `PRJ_FIELDS`), `Fog/{FirstState, Data}`; battle keys are read only when `InBattle & 1`). `ClientTail.with_state` / `ClientTail.new` build the tree with
  `allods2.reg.build_reg`. INFERRED: the leaf kinds (ints, int arrays for the id lists, shortcuts and `Fog/Data`), and that a tree built by `build_reg` is equivalent to, not necessarily byte-identical with, one the exe wrote
  (the exe's incremental writer leaves a 32-byte initial blob and spare room, [reg](reg.md)); a loaded file is never re-encoded, so this only matters for newly written saves.

**Typed server stream (L10c, `allods2/formats/serverstream.py`, tests `tests/test_savegame_town.py`).** `ServerStream.parse(stream)` / `.pack()` = the whole stream of §6.2 / §6.5 as typed objects
(`Player`, `Group`, `Unit` / `Humanoid`, `Item`, `Effect`, `Spell`, `Spellbook`, `Pack`, and `SackObj`, `SpellEffectObj`, `VirtualCasterObj`, `BuildingObj` in the class table): head, `server+0x20` word,
player list, unit container, loaded flag, the two `0xbadface1`, the 400-byte block, the even pad (`pad`, not compared). Everything unmodelled is raw bytes or a plain integer (`Base.raw12`, the `blk_*` /
`mover` / `brain` blocks, `r50..r58`, `d5c`..), so `parse -> pack` is byte-exact on any stream built from the layout, and Python identity follows MFC back-references (a hero is one `Unit` in its group and in the
container; the weapon is one `Item` in `+0x74` and slot 1). Loaded flag 1: the bytes between the flag and the `0xbadface1` pair stay `mission_raw` (the pair is searched at 408 / 409 bytes from the end).
Facts settled while building it (REA this round):
* **Groups are inline (CONFIRMED `FUN_0052c3f3`)**: `u32 count`, then `FUN_0052d932` bodies back to back, no class tag (store walks the list and writes the count first; load allocates `0x50` bytes per group).
* **Object base (CONFIRMED `FUN_0052cf8d`, `FUN_0054ffd1`)**: the first `0xc` raw bytes are the object's **Position** (6.12), then the listed fields.
* **Item (CONFIRMED `FUN_0052d65a`, `FUN_005241bf`, `FUN_00544160`)**: `+0x40` is the 16-bit item code (the `.a2c` code), `+0x42` the stack count, `+0x1c` the price, `+8 != 0` the "new" mark
  (the net writer sets flag `0x40` and clears it), the effects list at `+0x20` (Effect: kind `+0x3c` = the data.bin stat id, flags `+0x3d`, `+0x40` u32 = `a | b << 8` for kinds 44-48, `a | charges << 16` for castSpell 41,
  as the wire bytes `+0x40 / +0x41 / +0x42`). `+0xc` is an index into a table of `0x44`-byte records (`FUN_00439e30`): the class record index, written `code & 31` / special `code & 0xff`. `+0x45` = quality, `+0x46` = material (CONFIRMED `FUN_00544120`: code = `+0x46 << 12 | class << 8 | +0x45 << 5 | +0xc`). `+0x47`: only the serialiser touches it (whole listing searched), written 0.
* **Spell book (CONFIRMED `FUN_0051c29e`)**: a CArray indexed by the spell number (`SetAt(n, spell)`); the stream writes `GetSize` and the elements `1 .. GetSize-1`, null for an unknown spell, so the
  `.a2c` spell mask is the set of non-null elements (`Spellbook.mask`, `from_mask`). Spell object: u8 spell number (`+8`), u8 `+9`, u8 `+0xa`, u16 `+0xc`, u32 `this`.
* **Unit order re-checked (CONFIRMED `FUN_0052c618`)**: the 14 u16 are `+0x84 .. +0x9e` in offset order (body, reaction, mind, spirit, speed, `+0x8e`, `+0x90`, `+0x92`, HP, max HP, `+0x98`, mana, max mana, `+0x9e`),
  then u8 `+0xa2`, `+0xa3`, u16 `+0xa0`, i16 `+0xa4`; the table of 6.8 stands. `+0x8e` / `+0x90` / `+0x92` = equipped weight, load (`+ pack weight / 2`), capacity (human `Body * 10 + 1`, monster 300 from the constructor `0x50ecf6`). **They must be right in the file**:
  the load does not recompute them, and `FUN_0050f065` (every pickup / equip / pack change) divides by the capacity (`0x50f083`), so a 0 there is a division by zero in the exe (CONFIRMED; `savegame.load_words`).
* **Town-save values (CONFIRMED `FUN_004ebd5f` step 7)**: the end of a mission resets `+0xd4` (scenario id) := 0, `+0x94` (loaded flag) := 0 and both tick counters := 0, so a town save writes tick 0, block 0,
  scenario 0, loaded 0.
* **Scenario.dll block (CONFIRMED by disassembling `ScenarioSave` `0x10003585` / `ScenarioLoad` `0x10003686`, `Scenario.dll`)**: the saved list is the **available list** (`0x10035f90`; `ScenarioLoad` re-adds it
  by id with `0x1000192f` / `0x1000199f`); a location object is `{u32 type, u32 id, CRect}` written as id, type, then the rectangle (16 bytes): the constructor `0x100038e0(type, id, x, y, w, h)` stores the rectangle
  `(x, y, x + w, y + h)` with `w = h = 0`, so the "name" is `(x, y, x, y)` of the world-map point (`worldmap.load_locations`). The position written is the index of the current location in the list, **0 when there is none**,
  and `ScenarioLoad` sets the current location to the entry at that position: a loaded game cannot tell "on the map" from "at list entry 0".
* **Mission list object `client+0x598` (CONFIRMED `FUN_00493b40`)**: `+4` is the running **sum** of the mission times (`tick >> 4` per finished mission), written as the first of the two trailing words; `+8` and the
  `n` entry pairs are unknown (written 0 / empty).

**Engine mapping (L10c, `engine/savegame.py`, `CampaignGame.to_save(description)` / `CampaignGame.from_save(save)`).** `to_save` -> `saves.SaveGame` (`.pack()` = the file); `from_save(SaveGame | bytes)`.
* Stream: one human `Player` (number 1, sight bit 2, next number 2; the only one the exe keeps, section 4 step 6; one group is a valid set: `FUN_004f2c83` drops the empty ones; name = main hero, `+0xa44` = difficulty, gold / kills / hero deaths with the xor / clamp rules, `+0x38` = the main hero's id, `+0x44` table = `CampaignGame.knowledge` (the kill counts per unit type), the `0x24`
  block = the constructor's: formation 2, party-AI byte `0xff`; the client sends its own options again at the game start), one `Group` holding the roster in list order, the unit container naming the same units. A human hero is a `Humanoid`: items as Item objects (equipment slots 1..12 = `Unit.equipment`, `+0x74` / `+0x78` =
  slots 1 / 2, the pack = `Unit.pack` + `pack_index`, `+0x1c`), spell book from `Unit.spellbook`, XP pools / best school in the `+0x23c` block, `+0x130` = pool sum, name `+0x80` (the template name when `Unit.name` is empty),
  `+0x14c` = hero number (low word of the packed field), `+0xc` = data.bin index of the template (`UnitType.index`), `+0xe` = unit type, `+0x4a` movement type, `+0x4b` = face | gender << 7.
* Derived values written (INFERRED, the engine recomputes them): HP / mana = the maxima (CONFIRMED rule, `FUN_004ebd5f` step 6), speed `+0x8c` = `gear_speed` or the Reaction rule, regeneration `100` / `50`
  (`FUN_0050ec60`), sight word `((mind + reaction) / 25 + 4) * 256`, windup / recovery 8 / 4, attack-done flag 1, orders / state / target all 0, effect list = the timed potions used in the shop (usually empty; their bonus words `+0xde` / `+0xe2` / `+0x100` go with them), empty path lists; skills `+0xa8 + 2k` = `skills + skill_bonus`
  (bonus words at `+0xe8 + 2k`, attribute bonus bytes at `+0xd4..+0xd7`), the copy at `+0x118`; mover `0x40` facing, `+5 = 0x41`, `+8 = 5`, `+9 = 0xff`, `+0xa` = speed byte; brain `+0x16 = 0xffdc`, `+0x71 = 1`, `+0x78` =
  `auto_spell`, `+0x40 / +0x44` = withdraw / wimpy thresholds (None = both 0), group AI block `0x50` zeros with `+0x45 = 1`.
* `hero_state(game, entry)` **materialises** a hero that was never in a world (`RosterEntry.state` None) or that has the template's equipment strings (`equipment == ()`) through `party.place_party` in a one-player scratch world,
  so the file always holds explicit items; the loaded roster therefore has explicit loadouts (same combat stats, tested; the world dump differs only by the `gear` entry).
* L10d additions (`engine/savegame.py`, [save-ui](../engine/save-ui.md)): `from_save(.., resume_location=True)` sets `camp.location` to the saved list position (the shell's load into the saved town's scene); `kind(save)` = "mission" iff `CurrentState/InBattle & 1` (CONFIRMED `FUN_0048c214`); `MissionSaveCodec` = the codec for mission-kind saves (L10e-B, 7.1).
* Not kept (nothing in the stream names them): `kill_list`, `speed_mod`, the explicit-zero script variables, the list of mission times (only their sum, `times = [sum]`), `camp.location` (`None`; see above).
  Not modelled by `CampaignGame`, kept raw / default: the 11 option words and the debug block (zeros), the client tree (`CampaignGame.client_state`), the nine hotkeys (`hotkeys`), the slot text.
* Scenario block: variables <-> `Campaign.vars` (non-zero only), shop table row `town * 4 + block` <-> `Campaign.shop[town]` (towns with any non-zero value), available list <-> `Campaign.available` in order with the
  `(x, y, x, y)` rectangles from `Scenario.dll` (zeros without the install).
* INFERRED (needs a real save to confirm): map name empty; the item `+0xc` choice; the group's `+0x20` object = `CList<u16>`; the mover / brain defaults above; that the loader accepts a hero without the `+0x1a8` kill list (it is not in the serialiser).

**L10f additions** ([save](../engine/save.md) 6-8): `saves.damaged` (decorator: damaged values -> `ValueError`), `ClientState.extra` (unknown `.reg` keys survive), `engine/savemerge.py` (what the engine does not model survives a load -> save of an original file), `engine/saveinfo.py` (`save-info` / `save-diff`), `engine/famehall.py`.

### 7.1 L10e-B: the mission-save mapping (engine/missionsave.py; tests `test_engine_missionsave.py`, `test_engine_missionsave_shell.py`)

`world_to_save(world, campaign, client_state, description)` / `world_from_save(save, assets, ...)` (-> `LoadedMission`: `world`, `campaign`, `client_state`, `mission`, `exact`). Two layers in one file:

1. **The exe's view (the stream, loaded flag 1).** Players (name, gold, statistics, main hero id, the 0xa00 table, the `0x24` block = formation `+0x1f` and party-AI byte `+0x20`, of the computer players too (script instant 7 sets theirs), `b10` = map flags + money), groups, units, `Mission` branch. Mapping (INFERRED = our choice where the exe's meaning is open):
   * **Units** (`unit_object` / `unit_from_object`, table `serverblocks.UNIT_MAP`): Position = cell + sub-cell, facing in the mover block; `+0xc` = template index, `+0xe` = units.reg type, `+8` = scenario uid (engine id = `0x6000 + uid`, CONFIRMED map.md part 5; summoned / carried units too), `+4` = `net_id`; HP / max HP / mana / max mana = words 8, 9, 11, 12 (s16); `r50 / r54 / r58` = order / state / phase, `b6c` timer, `d138` rest clock, `b13c` death flag, `d130` XP sum, hero number = low word of `packed`, summoned = bit 24 of `packed` (`behaviour & 8`); effects = the Effect list (`+0xc` = id, `+0x3c` kind, `+0x3d` flags, `+0x40` u32 = value (low 16) | **ticks << 16**, INFERRED from `+0x42` = ticks; the caster id `+0x44` is not in the serialiser); the two path lists = static / dynamic path (packed cells, front first), the patrol list = the brain's `CList`; items = Item objects (`savegame.item_object`), equipment slots 1..12 for humans, the pack with `+0x1c` = insertion index, a monster's carried loot as its pack; **a unit the engine still keeps on its template's equipment strings is written with the items those strings make** (`gear.template_loadout`: the exe has the objects from the constructor on, humans `FUN_005145d1`, monsters `FUN_00511959` into `+0x74` / `+0x78`; CONFIRMED), displaced items in front of the carried ones, and their weight in the load words (every equip calls `FUN_0050f065`, a monster's too); a dead unit has no items (they are in the pile, `FUN_00510a70`) except a monster's weapon with class parameter 15 = 0; the reader always gives a human 12 explicit slots, so an undressed hero stays undressed; the book = `Spellbook.from_mask`; skills in the `+0xa6` / `+0x114` blocks, XP pools + best school in the Humanoid block.
   * **Mover** block: every named field of `serverblocks.MOVER` (`goal` = brain `+0xa`). **Brain** block: mode byte from the engine's flags (attack 5, cast 8, cell 9, go 1, follow 4, loot 12, pick 7, use 15, look `0xb`, waiting 10), order, range, retry (= swing count), anchor, patrol, withdraw / wimpy, stopped, auto-spell, teleport target, pointers (target `+0xc`, leader `+0x10`, approach `+0x18`, group-pass pool `+0x20`, cast target `+0x28`, wrapper `+0x30`, structure `+0x68`) as per-unit raw pointer keys remapped on load (CONFIRMED rule, 6.12), the AI bookkeeping `+0x16 / +0x54 / +0x58 / +0x5a / +0x94 / +0x98 / +0x9c / +0xa4 / +0xa8 / +0xac` (the offsets `ai.md` gives for the hit reaction and the spell mark; the last three raw, not in `BRAIN`). The cast wrapper's number (and an item cast's count) rides in the unknown dword `+0x44` (`0x80000000 | number | (count + 1) << 8`, DECISION) and the book's Spell pointer in brain `+0x30`.
   * **Groups**: one `Group` per engine command group (`OrderGroup`: `d1c = 0x8000 + id`, record `+0x20` order, `+0x0a` target, `+0x28 ..` the AI fields) and per AI squad (`AiGroup`: `d1c` = squad number, `+0x45` awake, `+0x48` keep-awake, centroid / reach / passes ...), remaining units in a squad group of their owner (DECISION: the convention that lets the loader tell the two kinds apart). Corpses (state `0x10`, kept in `World.corpses`) are ordinary list members (the object is never deleted, combat.md 12.3); **phased-out units** (script instants 16 / 32) carry flag 8 of `+0x4c` ("off the map", unit-struct) so the loader does not place them (`FUN_0052b22a` is skipped for such units, 6.2).
   * **Mission branch**: `Building` per structure (`d08` = uid, `b40` = type id, `w42` = HP, `w44` = max HP, `w46` = flags (INFERRED), `b48` / `b60` / `b61` / `d64` / `d68` from `data.bin`, 6.12), `Sack` per pile (`d3c` = gold, position in `raw12`, items with their effect lists), `PointEffect` / `AreaEffect` / `SpellTransport` per carrier with its effect object (6.12), `VirtualCaster` per hidden caster (`b3c` = state, effect6 = spell), the map layer (`cells` = block bytes with bit `0x10` set, none in practice; the CMap = the cell records: slot pointers = the carriers' pointer keys, 0 when the carrier is gone, trap effect6, saved cost byte), script state (`values`, `fired`, `+0xa8bc` relation matrix `[id * 70 + 8 + other]` = the relation word's low byte, mission-complete counter, fail cause; the other blocks 0).
   * **RNG (DECISION, flagged for the real-game check):** the stream has no RNG word (6.11). The engine's CRT LCG state (one u32) is written into the **last 8 bytes of the 400-byte debug block** as `u32 0x32474E52 ("RNG2")`, `u32 state`; the original reads the block into `[server+0x170]` where only `+0` / `+4` (trace flags) are used (6.11), so the bytes are harmless. A save without the marker (the original's) is **reseeded deterministically** from `tick * 2654435761 + block`.
2. **The engine extension** (`Engine/Size`, `Engine/Blob` in the client tail's `.reg` tree, `ClientState.engine`; DECISION): a zlib-compressed canonical JSON of the engine state (`missionsave.capture`: every `World` field the exe does not store or stores only in blocks we do not model, written by a generic dataclass codec that keeps shared objects shared). It makes **save -> load -> N ticks == N ticks without a save** hold for *every* field (tested by comparing the full state, not only the dump hash) and save -> load -> save byte-identical. The original ignores the key (**CONFIRMED**: the exe loads the whole tree with `FUN_004e488c` - the directory and blob sizes are in the file, so it consumes exactly the bytes we wrote - and `FUN_0048c2e9` then reads only named keys with `FUN_004e6f9f` / `FUN_004e69c2` / `FUN_004e748d` through the path lookup `FUN_004e918e`, saves.md 6.3; an unknown key is never visited); a save the original wrote has no blob and loads through layer 1.

**Loading without the extension (the original's saves) -- state derived the way the exe does** (`world_from_stream`): the static map (`World.from_map(populate=False)`: terrain, structures, trees, players' map records); units registered in the cell slots (`FUN_0052b22a` -> `FUN_0055020a`, plus the stamp of a step in progress); effect lists re-applied (mask `1 << id`, the stat changes through the effect switch); `stats` from the template index (a hero with other attributes gets his own copy, as `hero_entry`); `gear.sync_carried`; groups, squads and the AI map from the group records, the script **recompiled** (`FUN_00562745(map, 0)`, 6.2) against all units (the dead and the phased-out included) and its values / fired flags / counters restored; the fog: `vision.enable` + the explored bits from `Fog/Data`, the seen bits recomputed; the AI wake map at the next group pass. What the exe never stores takes the constructor value: the script's stage / stage2 / pass counters (`+0xc710 / +0xd59c / +0xd720` lie in an unsaved gap of the runner, triggers.md), the animation start tick (`action_start_tick` 0), the effects' caster ids, the carriers' casters and levels (6.12), the cell-slot stamps of units not mid-step, the build report. Such a load plays on (tested: units, effects, orders, items, script values, piles, structures equal; the objective oracle wins) but is not bit-identical to an uninterrupted run.

Client state: `ClientState` with `in_battle = 1`, selection (`Objects/Selection`), `GameOptions/Formation`, view X / Y, groups, spell book / pack window flags, and `Fog/FirstState` + `Fog/Data` = run lengths of tile bit 15 (explored) over the cells row by row (`missionsave.fog_runs`). The seen bit `0x4000` is recomputed (`FUN_0040c129`); the engine extension keeps the exact tile words. The campaign (`campaign_of`): the Scenario.dll block gives variables / shops / the available list / the current location (`ScenarioLoad`), the human's gold and statistics, the roster = the party's current heroes (`CampaignGame._entry`), the mission number = the stream's scenario id; `script.scenario_vars` is bound to `camp.vars` as `start_mission` does.

Auto-saves (shell): `game9999.sav` = `Shell.mission_start_save` after the session of a campaign mission is built (never after a load, `FUN_0048c8a3(1)`; description patch `0x37`), `game9998.sav` = `Shell.autosave(9998)` at the town scene's leave click: the campaign is still in the town, so it is a **town** save (`InBattle` 0; loading it stands in that town); patch `0x5f`.

## Open questions

* **L10e-B, VERIFY IN GAME:** (a) the group `+0x1c` tags and the unit `+0x44` wrapper word (DECISIONs the exe never reads as such). The engine side is settled headlessly: `tests/test_engine_missionsave.py` (`test_resume_equals_no_save_in_a_fight`, `test_every_campaign_map_resumes_exactly`) compares save -> load -> N ticks with an uninterrupted run on the full state, and the words do no harm there; only the exe reading them is open; (b) a mission save made by the original loads here (the derived path) and resumes plausibly (party, map, script values, fog).
* No original `game%d.sav` exists in the install (`samples/allods2_en_gog` holds only `famehall.dat`), so the INFERRED parts of 7 / 7.1 can be settled only against a save the user makes in the original.
* L10c INFERRED items (7, "Engine mapping"): the derived unit blocks (mover, brain); VERIFY IN GAME: save a town in the original, parse it with `parse_save` + `ServerStream.parse`, compare with `to_save`.

