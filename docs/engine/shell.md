# The shell (L0: startup, main menu, options, new game, quit)

Code: `engine/shell/` (pure: the state machine and the screens), `engine/backend_pygame/shell.py` (window, painter, services, loop),
`engine/__main__.py` (`PlaySession`, `shell_cmd`). Tests: `tests/test_engine_shell.py`, `test_engine_shell_options.py`, `test_engine_shell_loop.py`,
goldens `tests/golden.json["shell"]` (`tools/update_golden.py --only shell`).
Facts are marked **CONFIRMED** (read in `allods2.exe`, routine address given; GOG build 1.01, sha256 in [formats/README](../formats/README.md)) or **INFERRED**;
engine choices are **DECISION**. Message ids of the exe double as screen-state ids (`FUN_0041e3f0(msg)` posts one to the game window; handler
`FUN_004852d8`, child-closed handler `FUN_004891d8` on message `0x44c`).

## 1. Corrections to earlier notes (CONFIRMED)

- `game+0x404` is a **bit mask of open screens**, not a single mode: `1` mission, `0x80` main menu shown, `0x100` slide window, `0x10` cut-scene list, `0x40` hall of fame /
  credits, `0x200` / `0x400` / `0x800` the new-game panels (`+0x36c`, `+0x370`, `+0x374`), `0x2000` a video is playing (`0x48f919`, `0x48fb2a`), `8` any modal dialog, `4` the hero panels.
  Message `0x421` (back to the menu, `FUN_0048b569`) acts only when the mask is exactly 0, then sets `|= 0x80`. `game+0x5d8 == 2` = single player.
- State `0x438` index 6..9 (window `game+0x134`, bitmaps `graphics\interface\logo\*.bmp`: `SSS256`, `Buka256`, `Nival256`, `Allods`, `Intro`, `Web`, `splash1..4`) is a **dead
  splash chain**: nothing posts `0x427` or `0x438(0)`. It is not the way into `0x425`; that was the open question in ui-layout / open-questions. **The way into `0x425` is main-menu
  button 0, NEW GAME** (§3.3).

## 2. Startup (CONFIRMED, `InitInstance` `0x480cf2-0x4818d1`)

1. Switches `-latency -timeout -nomusic -trace -safevideo -cfg -window -startserver -saveonserver -internetserver -640 -800 -1024`; registry (HKLM `SOFTWARE\Rage of Mages 2`)
   `CDSPEED`, `RESOLUTION` (string `-640` / `-800` / `-1024`, default 640x480), `INSTALLDIR`, `CD`.
2. Archives in order `cs main patch world music video sfx movies scenario speech` `.res` (+ `update.lst`); no `video.res` = no videos (`0x5f17e4 := 0`).
3. DirectDraw full screen, **16 bpp** (`0x452978`), mode W x H (`0x453036`); text tables; `famehall.dat`; `scenario.dll`.
4. **Screen geometry** (`0x48205b-0x4821c3`): W x H is 640x480, 800x600 or 1024x768. `0x621420 = (W - 640) / 2`, `0x621424 = (H - 480) / 2`: every shell screen is a **640x480 picture centred on
   a black screen** (the screen is cleared to colour 0 first; `0x456348`). Videos: 640x480 at the same origin, 640x360 at `+0x3c` (letterbox).
5. **Videos** (`0x48fb2a`, `0x4818a0`): `video\logos\publisher.smk`, and only if it ran to the end `video\logos\nival.smk`, then `video\intro\01.smk` (`0x48f919(0)`), then post `0x421` = the main
   menu (posted even when the chain was interrupted). Publisher comes first. The player `0x48fc2e` aborts on a key press or a mouse button (either), `WM_QUIT` / `WM_CLOSE`; the callers treat
   an abort as "stop the chain". The music player is stopped first. Skipped with `-startserver`, `-cfg`, `.asl`.
6. Music: `music\menu.wav` through the `menu` playlist when music is enabled ([audio §4](audio.md)).

**Engine (DECISION, step 2 of the L0 prompt):** videos are placeholders. `Startup` logs `video skipped: video/logos/publisher.smk`, `video skipped: video/logos/nival.smk`,
`video skipped: video/intro/01.smk` and shows the menu at once. The decoder (Smacker, §6) is the `cutscenes` step.

## 3. The original's screens

### 3.1 Main menu (CONFIRMED: class `0x5cec48`, ctor `0x4a71d6`, loader `0x4a7657`, paint `0x4a7b3f`, mouse `0x4a7d0d` / `0x4a813c` / `0x4a81a3`)

Resources (`main\graphics\MainMenu\`, all 24-bit, 640x480 unless stated): `menu_.bmp` the background (a stone tablet with eight carved buttons), `MenuMask.bmp` the hit
mask (never drawn; red channel = value), `button<n>p.bmp` (hover image), `button<n>.bmp` (held image), `text<n>.bmp` (180x80 caption), n = 1..8. Click sound `SFX\ChrGen\Ok.wav` (`0x4a840e`,
`0x4a815f`). `graphics\interface\sprites.16a` is also drawn at (480, 360) on every paint (`0x4a7c85-0x4a7cb5`: slot `+0x18` = `FUN_00427ef0` alpha, args `(x, y, 0, 0, 0)` = frame 0, the sprite's own table, not mirrored). **CONFIRMED: it draws nothing.** The file (1,042 bytes) holds one 160x120 frame whose data is the single word `0x4078` = "skip 120 rows" ([sprites](../formats/sprites.md)), so no pixel is covered; the engine's omission is exact (a leftover slot for a corner decoration at the bottom right, 160x120 ending at (640, 480)).

| n | button | image rect (x, y, w, h) | mask value | message | opens |
|---|---|---|---|---|---|
| 0 | NEW GAME | 204, 52, 104, 96 | `0x80` | `0x425` | the new-game chain (§3.3) |
| 1 | MULTI PLAYER | 124, 156, 108, 76 | `0x90` | `0x426` | network lobby (out of scope) |
| 2 | CUT SCENES | 124, 252, 96, 88 | `0xa0` | `0x43b` | the list of seen videos (`cutscene.txt` titles, mask in registry `Using VxD`); OK plays one and re-opens the list |
| 3 | CREDITS | 208, 340, 100, 100 | `0xb0` | `0x428` | `credits.txt`, music `credit.wav`; on close `0x421` (or `0x429` hall of fame when `FUN_00493da0` is set) |
| 4 | LOAD GAME | 340, 52, 88, 100 | `0xc0` | `0x418` | the save list (600x450 at (100, 30)); OK `0x419` loads. **Built (L10d, [save-ui](save-ui.md)):** enabled when the slot folder holds any `game*.sav`; screen `load` = the menu picture under the Load window |
| 5 | SERVER | 424, 152, 84, 88 | `0xd0` | `0x487` | dedicated-server dialog (out of scope) |
| 6 | HALL OF FAME | 412, 260, 96, 84 | `0xe0` | `0x429` | `famehall\hall.bmp` + the table of `famehall.dat`, OK returns to `0x421` |
| 7 | EXIT | 344, 348, 72, 80 | `0xf0` | `0x10` = WM_CLOSE | no confirmation |

Mask values `0x10..0x1e` (even) are outline pixels and 0 the background: no action. The caption `text<n>.bmp` is drawn at **(232, 200)** (the empty middle tablet) for the index under the
pointer. Behaviour (`0x4a7d0d`, `0x4a813c`, `0x4a81a3`): fields `+0xec` index under the pointer, `+0xf4` index pressed, `+0xf0` highlight = under the pointer unless another button is held,
`+0xf8` disabled bit mask. Hover draws `button<n>p` at the image rect; a held button `button<n>`; a **disabled button gets no highlight and no action** (its caption still shows). The sound plays on the
**mouse press** of an enabled button only (no hover sound); the action runs on the **release over the same button**. The window has no child widgets and no key handling (**CONFIRMED**, key slot `0x6c` of the class vtable `0x5cec48` is `FUN_004dc326`: Tab / arrows only, nothing to focus; see 3.5).
Enabled state: LOAD GAME is disabled when no `game*.sav` exists (`0x43ff4a`, mask bit `0x10`, `0x48b66f`); if the CD / registry check fails (`0x62282c`) four buttons are disabled
(mask `0x35`, `0x4872ef-0x4873b5`; the GOG build is expected to pass, INFERRED).

### 3.2 No options entry in the main menu (CONFIRMED)

The eight buttons are all there is. The options windows are reached **in a mission** through the in-game menu (ESC, message `0x416`): Game Options `0x41b`, Sound Options `0x422` ([ui-layout 11.4](ui-layout.md)).
Settings live in the registry, read at start-up (`0x4415d4`, `0x43c978`) and written at exit (`0x440cd2`); the options dialogs only edit memory. See §5.

### 3.3 The screen-state graph of the original (single player)

```
(start) -> videos -> 0x421 MAIN MENU
MAIN MENU -- NEW GAME 0x425 --> PreCreate (+0x374, music chrgen) -- Cancel 0x446 --> 0x421
                                       \-- OK 0x445 --> confirm panel (+0x36c, 0x48f3f0) -- Back 0x446 --> PreCreate
                                                          \-- OK --> hero from the choices (0x49183e), scenario vars 0x308 / 0x30d, difficulty 0x493d80(sel + 1) --> town 0x42e
MAIN MENU -- LOAD 0x418 --> list -- OK --> 0x419 (load, `0x48db37`) / Cancel --> 0x421
MAIN MENU -- CREDITS 0x428 --> 0x421 | 0x429 ;  HALL OF FAME 0x429 --> 0x421 ;  CUT SCENES 0x43b <-> video ;  EXIT 0x10 -> destructor
in a mission: ESC 0x416 menu -> Game Options 0x41b / Sound Options 0x422 / End Quest 0x41c -> Exit to Main Menu 0x41e (end game 0x48f2e5) + 0x421 | Exit to Windows 0x10
```
CONFIRMED in `FUN_004891d8` (cases `+0x374`, `+0x36c`, `+0x13c`, `+0x11c`, `+0x130`, `+0x3c0`). The NEW GAME handler (case `0x425` of `FUN_004852d8`) loads `main\text\town.txt`, sets `+0x5d4 := 1`, the server
kind 2 (`0x48c0e2`) and shows the PreCreate panel with music `chrgen` (`0x48f4e2`).

**PreCreate screen** (ctor `0x43270d`, 0x220 bytes, resource `0x466`, class vtable `0x5cb998`: paint `0x43541e`, message `0x436c1d`, mouse move `0x436d10`, mouse down `0x436d48`, key `0x436cc3`, show `0x4334df` /
reset routine `0x433520-0x43389d`; bitmaps in `graphics.res`, `graphics\interface\chrgen\PreCreate\`). **CONFIRMED rects (ctor `0x432cd5-0x433174`):** levels 48x72 at (8, 0), (296, 0), (580, 0); heroes 64x244 at
(116, 44), (180, 44), (392, 44), (456, 44); Cancel (16, 400); OK (548, 400). Bitmaps: `MainArea.bmp` (640x480 stained-glass hall), the hit mask `Mask.bmp` (24-bit, red channel): `0x14` / `0x28` / `0x3c` = level 0 / 1 / 2
(boxes (9,2)-(51,68), (298,5)-(340,71), (583,4)-(625,70)), `0x50` / `0x64` / `0x78` / `0x8c` = hero 0..3 ((118,59), (183,67), (398,67), (458,59) ...), `0xa0` Cancel, `0xb4` OK, `0xc8` the name plate; `Heroes\h<1..4>on.bmp`
(64x244), `h<n>sel.bmp` / `h1sel2`, `h2sel1`, `h3sel4`, `h4sel3` (268x340), `Levels\level<0..2>{on,l,lon}.bmp` (48x72), `torch1\t1%04d.bmp` / `torch2\t2%04d.bmp` (15 frames each), `cancell.bmp` 64x76, `Okl.bmp` 80x76,
`tablol.bmp` 312x84; music `chrgen`.

- **Acts on the mouse PRESS** (`0x436d48`): a press selects a level or hero, presses Cancel or OK; a move with the button held selects too (`0x434f15`). Flag arrays: heroes `this+0x134`, levels `+0x148`; bit 1 selected, bit 2 hovered
  (`0x434df5-0x434ecd`). Sounds: `SFX\ChrGen\Level1/2/3.wav` per level, `Char.wav` per hero, `Ok.wav` for OK and for Cancel (the loader `0x437690` lists nine sounds; the second `ChrGen\Ok.wav` is the Cancel sound).
- **Heroes (CONFIRMED)**: value 0 **Aldor** = male fighter (`h1`, x 116), 1 **Sagita** = female fighter (`h2`), 2 **Galinel** = female mage (`h3`), 3 **Gildarius** = male mage (`h4`) (pixel match of `h<n>on` against `MainArea.bmp`); table `0x5cdd60`
  `{0, 2, 3, 1}`, `window+0x484 = code << 6`: bit `0x40` = mage, bit `0x80` = female. The show routine selects **hero 0** (`+0x208 := 0`, `0x4335d6-0x4335fb`). Big portrait of the selected hero: `h<n>sel`, or
  `h<n>sel<partner>` while the partner pane is lit (pairs (h1, h2) and (h4, h3)); the small `h<n>on` window highlight draws for a hovered hero. Names (`npcnames.txt` 0x17..0x1a: Aldor, Sagita, Gildarius, Galinel; the exe's
  file order puts Gildarius before Galinel, the engine pairs the names with the hero identities above, INFERRED).
- **Levels**: `+0x20c` 0 / 1 / 2 = Easy / Medium / Hard; paint (`0x43541e`, `0x435650-0x43584c`): state 1 selected -> `level<n>on`, 2 hover -> `level<n>l`, 3 both -> `level<n>lon`, 0 nothing extra. The window's `+0x20c` is set by the re-show `0x48f4e2` (`0x493c80`: `+0x20c := game+0x598`) before the show routine `0x4334df` marks `flags[+0x20c]`; the state-0x425 handler stores 1 there first (`0x48631b`), so the initial tablet is **Medium** (CONFIRMED); OK stores the window's level back into `game+0x598` (`0x4899ef`), so Back from the generator keeps it, a fresh entry resets to Medium
  before the first show (the exe's own selector `game+0x598 := 1` = Medium, `0x493b60` at `0x48631b`, is overwritten by the window's level at OK): **INFERRED default highlight level 0 (Easy)**, so an OK without a click starts Easy.
- **Name field** (edit class vtable `0x5cb920`, ctor `0x4320b0`, draw `0x43240a`): single player adds only `+0x1ec`, rect (300, 433)-(464, 449); font4 text at (left, bottom - glyph height), a `|` appended while focused and blinking **DECISION (user report, the exe draws it left aligned at x 300, which sits right of the plate): the engine centres the name on the plate `tablol.bmp` (312 wide at (172, 396): centre x 328, text flag 2); the blink `|` is a separate Text right after the name, so it never shifts the text (the exe appends it to the string).** Y stays 433.
  every 500 ms (restarted by a typed key). Text in the widget CString (`+0x60`), committed to `this+0x1fc` (`0x493ca0`). WM_CHAR `0x4323cf`: accepted when the length is **< 10** and the character >= 0x20 (`0x4321e9`; punctuation and
  spaces allowed; `0x474c85` remaps >= 0x80 when the char map is on); Backspace (`0x432397` -> `0x432234`) deletes the last character; no Delete / arrows, the caret stays at the end; each accepted key plays `Letter<n>.wav`
  (`0x437985`, object `+0x1dc + 4 * +0x1e8`; `+0x1e8` is never written, so INFERRED always `SFX\Letter2.wav`). **Enter** (`0x437829`) = OK when the name is non-empty (plays Ok.wav, sends `0x445`), **ESC** (`0x437955`) = Cancel (sends `0x446`);
  **an empty name does nothing**; the mouse OK / Cancel call the same two routines. Initial text "Master Oberic" (`0x5efba8`, 13 characters: the field accepts nothing more until it is shortened). `0x437d90(name)`: true when the name equals one
  of the four hero names or "Unnamed" (`_stricmp`); the show routine resets a default name to `npcnames` 0x14 "Aldor" (`0x433628-0x433650`); clicking another hero replaces the name by that hero's default only while the field holds a
  default name (`0x436ebb-0x4371a0`). Tooltip of the name edit: main `0x100` (its own slot 5 `0x432555`); the other tooltips of the panel (slot 5 `0x4374bf`, by the mask value) are in 5.1.
- **Paint tick and animations (CONFIRMED `0x43541e`, `0x4364f7`)**: the panel paints when `now - last > 0x43` (67 ms). Torches: one frame per tick (`+0x1b0 + 1`, `% 15`; the second torch is offset by 8). **Sparkle** (the second animation): `+0x70` = `PreCreate\Blind\sprites.16a` (`0x433c58`; 15 frames of 28x28, alpha, slot `0x18`), state `+0x74` (0 idle), position `+0x78 / +0x7c`; idle until `now - t0 > delay` (`delay = rand() / 0x41 + 500`, set at the first paint and at every start), then the rect `i = rand() / (0x7fff / 5)` of the vector `+0x80` (five rects, built at `0x4331c5-0x43330a`: the three level rects 48x72 at (8 / 296 / 580, 0), Cancel (16, 400) 64x76, OK (548, 400) 80x76), the offset `(rand() / (0x7fff / w), rand() / (0x7fff / h))` from its top-left, frame := 1; a running frame is drawn, then `now - t0 > 0x3f` (63 ms) advances `(f + 1) % 15` and sets `t0 := now` (the idle clock restarts when it wraps to 0). The statics (`0x61adac..0x61ade4`) are set once per process. **Hint pulse** (`0x4364f7`; not a cross-fade): called from the paint only while TipsMode `0x622774` is on and the tips window `+0x1f8` exists, with the mask value under the pointer (`0x434d74`); quiet while `now - 0x61adbc < 500`; the tip step `+0x218` picks the group (0 heroes mask `0x50 / 0x64 / 0x78 / 0x8c`, 1 levels `0x14 / 0x28 / 0x3c`, 2 Cancel / OK `0xa0 / 0xb4`, others none): a hover of the group restarts the quiet time and remembers the mask (phase resumes at its index + 1: `0x14`->1 .. `0x8c`->4, `0xa0`->1, `0xb4`->2), otherwise the phase `% count` (4 / 3 / 2) is drawn and advances every 300 ms. Draws: step 0 `h1sel` (phase 1: `h1sel2`) at (112, 44) plus `h3on` / `h4on` at the hero rects in phases 2 / 3; step 1 `level<p>l` (`lon` while level p is selected) at its rect; step 2 `cancell` (phase 0) or `okl` (phase 1). The hero vectors `+0x94` (on), `+0xa8` (sel), `+0xbc` (sel + partner) and the level vectors `+0xd0 / 0xe4 / 0xf8` (on / l / lon) are indexed in screen order (CONFIRMED at `0x432c01-0x433c40`: h1, h4, h2, h3 are loaded to indices 0, 3, 1, 2). **Built** in `engine/shell/newgame.py` (`update(dt_ms)`, seeded `rng`, tests `test_newgame_sparkle_*`, `test_newgame_hint_pulse_*`).
- **Tips** (TipsMode `0x622774` on, the default): the tips window `0x4dec24(id 0x467, 0xe8, 0x30, 0x280, 0xb8, text)` = SetRect (l, t, r, b) = (232, 48)-(640, 184) relative to the PreCreate panel, 408 x 136, with `town.txt` `#tips8` "Select the class and the sex of your character by clicking on the
  appropriate portrait.", stored in `+0x1f8`, removed by message `0x45a` (Close) and at close. **Built** in L2: `engine/shell/tipswin.py` (frame, text box, Close, the "Show tips next time" check box that writes TipsMode, layout CONFIRMED in [chargen.md 1.5](chargen.md)); the mission's `tips:` message `0x45b` has a window of the same class (built, [ui-layout 11.5](ui-layout.md)).
- **Torches**: `torch1` / `torch2` = 15-frame flame animations of 48x72 (opaque BMPs that include the wall behind) on the two braziers, **at (4, 200) and (589, 200)** (CONFIRMED by pixel identity: the pixels that never change over the 15
  frames equal `MainArea.bmp` there, mean error < 0.001; the right brazier is `torch2`); a global frame timer advances them every 67 ms (`GetTickCount - last > 0x43`, `0x61adcc`). The exe starts the torches at random frames (`rand`,
  `0x436222-0x43632d`; the engine uses 0 and 7). **Built.** The same paint function runs a second effect (`0x4361ae-0x43632d`): an animation that idles for 500 + rand % 65 ms (`0x61adc0`), then appears at a random point inside a
  random one of five rects (the three level rects, OK and Cancel: list `+0x80`, built `0x4331d3-0x4332f2`) and plays its frames at 63 ms (`0x61ade4`, `+0x70` / `+0x74`); it is the Sparkle described above (`PreCreate\Blind\sprites.16a`). **Built** (`newgame.py`).
- **After OK** (`FUN_004891d8`, case `+0x374`): the name -> `game+0x460`, `game+0x598 := level`, `game+0x484 := code << 6`, `strncpy(client+0x3f6c+0xec, name, 12)`, then **`0x48f3f0` shows the panel `+0x36c`**.
- **Panel `+0x36c` is the real character generator** (class ctor `0x42d39d`, resource `0x456`; children `0x457..0x45a`; not a confirm dialog and not `0x49183e`): decoded in [chargen.md](chargen.md) (L2 step 1): layout and rects, **Accept / Reset / Back** buttons (no dice; `chrgen\cube` is the loading screen), the +/- attribute rules (15..45, marginal `FUN_004f250e` cost, pool 0 at start, Reset = 25 x4 + pool 100), the four clickable classes, the `#tips5` / `#tips6` hint, sounds, and the message `0x48` that Accept sends. **OK**, single player: `0x40d480` (**CONFIRMED, REA**: the *network session* reset and join handshake, not a game-state reset; see below), **`0x49183e` = a creation call only, no window** (it waits for the server object, builds message `0x48` from the generator's request `game+0x450`: attributes, school, code `window+0x484`: `0x00` `Start_MF`, `0x40` `Start_MM`, `0x80` `Start_FF`, `0xc0` `Start_FM`, creates the unit with `0x5143e4(name, 1, 0)`, then Scenario `SetVar(0x308, is_mage)`, `SetVar(0x30d, is_female)`, difficulty `0x493d80(selector + 1)`, post `0x42e` (town)). **`0x40d480` in detail (CONFIRMED, REA)**: clears the result code `0x622824`; for game kind `+0x5d8` 1 or 2 it re-initialises the two session hubs `0x670e50` (client, flag 0) and `0x6831a8` (server, flag 1): `0x500a72` sets hub `+8`, destroys the connection object `+0x18b4` (`0x500ad9`) and creates a fresh one (`0x500f0e`: 0x2a4-byte object under the hub's critical section `+0x60`), then `0x540030(1)` / `0x540010(0)` (id / mode scratch); `0x50101e` (three times in all) drains each hub: `0x500cc0` dispatches every queued receive message through the hub's handler (vtable slot 0) and `0x500bd0` releases the queued entries (slot 1), `0x508618` pumps the connection when `+4` is set. Other kinds (network) first check the player slot (`0x5081b9`) and show error `0x9a`. Then `0x40d791` is the **join handshake**: it fills the message `0x670e10` (type 2: the player name `game+0x460`, 8 bytes `game+0x458`, flags), posts it (`0x50164f`), runs the server pump `0x4f84f8` when `game+0x5d4` is set, and loops `0x501913` (joined?) with `PeekMessage` until the timeout `0x5f2d94`; failure codes `0x1007` / `0x1009` open the message window `0x49226d`. So the queues are the local client/server message hubs (transport), and the call touches no campaign state: no Scenario.dll call, gold, statistics, hero list, id table or flags (those belong to `0x49183e` / the server creation, which come after it, and to the Scenario `NewGame` of the state `0x425` chain). Order: server creation (`0x48ab76` at state `0x425`, before the generator) -> `0x40d480` -> `0x49183e` -> difficulty `0x493d80` -> `0x42e`. **Engine (CONFIRMED, nothing missing)**: `CampaignGame.new_game` already resets everything the campaign owns (Scenario variables, free ids, roster, gold, counters, log); the hubs have no counterpart (in-process sim, no transport).

**Back (`0x446`)** returns to PreCreate (`0x48f4e2`, chrgen music restarts).
- **Engine (DECISION)**: `engine/shell/newgame.py` builds all of the above that is CONFIRMED; OK goes on to the character generator `engine/shell/chargen.py` (L2, [chargen.md](chargen.md)) with `difficulty = level + 1`, the hero value and code and the name. The hover pictures of Cancel / OK (`cancell`, `okl`) and the portrait placement (x 112 for heroes 0-1, 260 for 2-3, y 44) are INFERRED by template matching.

**Credits and the hall of fame (CONFIRMED `FUN_00493da0`, `0x493da3-0x493db9`):** it returns `Scenario.GetVar(0x300) >= 0x78`, the "campaign finished" test (the chapter counter reaches 120 when mission 110 is completed;
only Scenario.dll writes it, [triggers §11](triggers.md)); users: closing the credits (`0x493da0() == 0` -> `0x421`, else `0x429` the hall of fame) and the ending path of message `0x41d` (`>= 0x78` -> `0x428` credits). So the credits
lead on to the hall of fame only after the campaign has been finished in this session or a loaded save.

### 3.4 Between the missions (L2 stand-in, DECISION)

The original shows its town / world map here (the `town` step builds them). `engine/shell/locations.py` is a plain framed dialog: the party's heroes (`CampaignGame.summary()`), the gold, one text button per mission of the
available list in unlock order (`Mission N: <map name>`, up to 8) and **Main Menu** (ESC; Enter = the first mission). A dialog text button acts on the release over the pressed one (ui-layout 11.4). The campaign flow:
`GameScreen` with `params["campaign"]` asks `services.start_game` for a session whose World is `CampaignGame.start_mission(n)` (carried roster, the script on the campaign's variables; the backend's `PlaySession` takes it as
`a.prebuilt`); the mission loop returns `victory` -> `leave_mission(world, "won")` (carry-over, Scenario.dll completion, recruit, the town stand-in `visit_towns`) -> `locations`; `defeat`, End Quest / Exit to Main Menu -> `leave_mission`
without carry-over -> `menu` (the original ends the game: `0x41e`, `0x431`); the last mission's ending (`Outcome.kind == "ending"`) -> `credits` -> `menu` (m2, [credits](credits.md)). The session files of a campaign mission hold `campaign.pkl` (`CampaignGame.snapshot()` before the mission starts: variables, location lists, roster with its carried states, gold, free ids, seed; a pickle, own sessions only) and `"campaign": true` in session.json, so `replay --verify` rebuilds the carried party (`session.replay_session` -> `CampaignGame.from_snapshot().start_mission`). The death hook runs once at the mission end (`CampaignGame.death_hook`), not per tick.

### 3.5 Keys in the shell, Esc (CONFIRMED)

Path: WM_KEYDOWN reaches `FUN_00484a76` (the game object); with `game+0x448 == 0` ESC (`0x1b`) acts only by the screen mask `game+0x404`: **1 (mission)** posts `0x416` (in-game menu); **0 (no screen open)** posts `0x41f` (the scene menu, [town-scenes 2.2](town-scenes.md)) when the CString `game+0x3d4` is **empty** (`FUN_0043a170` is `CString::IsEmpty`; the earlier text had it inverted) and the game is single player, otherwise
forwards the key; **any other mask (every shell screen: `0x80` menu, `0x200..0x800` the new-game panels)** forwards `(0x100, 0x1b)` to the window manager `game+0xcc` (`FUN_004852d8` itself does nothing for `0x100` and only forwards `0x101`). The container dispatch `FUN_004d4769` gives it to the focused child (`+0x38`), then to every child
in add order (`0x4d460b`) until one returns non-zero, and last to the window's own key slot `0x6c`. Per state:

| state | slot `0x6c` | Esc |
|---|---|---|
| main menu (class `0x5cec48`) | `FUN_004dc326` (Tab / arrows) | nothing |
| PreCreate (`+0x374`, `0x5cb998`) | `0x436cc3`: Enter -> `0x437829` (OK), `0x1b` -> `0x437955` (Cancel `0x446`) | Cancel = back to the menu, plays `Ok.wav`; the name edit maps the same two keys |
| character generator (`+0x36c`, `0x5cb6a8`) | `0x42e113`: Enter -> `0x42e250` (Accept), else `0x4dc326` | **nothing** (does not become `0x446` Back; Back is only the button) |
| tips window (class `0x5d0568`, slot `0x48` = `0x4df278`, slot `0x6c` = `0x4df316`) | returns 0 | the message `0x100` is not forwarded to its children (returns 0 at once), so Esc and Enter go on to the owning panel: **a shown tips window never takes keys** |

The engine matches: `NewGame` Esc = Cancel and Enter = OK with or without the tips window, `Chargen` ignores Esc (Enter = Accept), the main menu has no key handling.

## 4. The engine's state machine (`engine/shell/`)

```
startup -> menu
             \-> newgame <-> chargen -> locations <-> game     every screen -> quit (the window's close box; the menu's EXIT)
             \                    \-> menu               locations -> menu (Main Menu); game -> menu (defeat, End Quest, the last mission's ending)
             \-> load -> game | menu              (load is in the graph, its button is disabled)
```
`chargen` = the character generator panel `+0x36c` (chargen.md; Accept builds the `CampaignGame` and stores it as `Shell.campaign`, Back = `newgame`); `locations` = the **stand-in for the town / world
map** (3.4); `game` with `params["campaign"]` / `params["mission"]` plays a campaign mission (below).
`machine.GRAPH` is the spec: `Shell.go(name)` raises `ShellError` for an edge outside it and runs `exit()` / `enter(**params)` / the screen's music request around every move. A screen is a
`Screen` (UI layer object): `enter`, `exit`, `event(ev)` (a shell input event: `Move`, `Press`, `Release`, `Key`, `Wheel`; positions in screen pixels), `update(dt_ms)`, `scene()` (a list of draw ops:
`Image`, `Text`, `Fill`, `Frame`, `Button`, `Sprite`), `music`; `event` / `update` return the next screen (`"menu"` or `("game", {params})`) or None. Screens never import pygame, the world, the simulation or
the view (`tests/test_engine_boundaries.py`); they reach the outside through `Services` (sound, music, log, `apply_settings`, `save_settings`, `start_game`) that the backend fills.

**World ownership.** Only `GameScreen` has a world: `enter(params)` calls `services.start_game(params)`, the backend builds a `PlaySession` (World, simulation inputs, session files) and returns it; the screen is
`driven`, so the backend loop hands over to `session.run()` (the existing `window.run` with `in_shell=True`: the display and the audio device stay open, the reason is `sim.ui.quit`), which returns `menu` (End Quest ->
Exit to Main Menu, victory, defeat, a crash) or `quit` (Exit to Windows, the window closed). `exit()` drops the session: after it no World exists. Every menu screen runs without one (tested: `World.__init__`
is never called before the game screen).

**Screens (L0).**

| screen | what | music | notes |
|---|---|---|---|
| `startup` | the three video placeholders (§2), then `menu` | - | black |
| `menu` | §3.1, from `MenuMask.bmp`, hover / held / disabled, click on release; no key handling, no options entry (as the original) | `menu` | DECISION: MULTI PLAYER, CUT SCENES, CREDITS, SERVER, HALL OF FAME and LOAD GAME are disabled in the original's own way (no highlight, no action) until their step; only NEW GAME and EXIT act |
| `newgame` | §3.3 PreCreate: heroes (hero 0 selected), levels, the name field, Cancel, OK; acts on the press | `chrgen` | OK (a non-empty name) starts the first campaign map (`10`) with the difficulty (`level + 1`, `ai.md 10.1`); L2 replaces this by the character generator panel and the campaign chain |
| `load` | in the graph, bounces to `menu` | - | the button is disabled until the Save / load step |
| `game` | the in-game screen | the mission's | the loop of J1-J3 |

Sounds: the click of the menu and PreCreate presses is the literal file `sfx/chrgen/ok.wav` (`Director.path_of` accepts a literal game path); the options buttons use the dialog click (sound id 2, [audio 2.4](audio.md)).

## 5. Options

### 5.1 The original's windows (CONFIRMED unless marked)

**Where they open (CONFIRMED `FUN_004852d8`):** message `0x41b` builds Game Options only while `game+0x404 == 1` (a mission, `0x485cc4`); `0x422` builds Sound Options in a mission or, with a running game (`0x6044c4 != 0`), in a town screen (`0x485bf3`); the main menu (`0x80`) has no way to either, and the in-game menu's entries close the menu first (bit 8 clear). Both are common-dialog windows (`FUN_004dc48e`): the size rule of [ui-layout 11.4](ui-layout.md) (`w' = ((w - 8) / 0x60) * 0x60 + 8`, `h' = ((h - 0x68) / 0x40) * 0x40 + 0x68`, centred on the real screen, the 8 px shadow inside), children
relative to the dialog, widgets: label `0x4d4b56`, slider `0x4da54d`, check box `0x44ee70`, radio group `0x44efe0`, text button `0x4d5470`, dialog button `0x4d55cb`, list box `0x4d82f8`.

**Game Options** (message `0x41b`, `0x4417c3(1, 0x14, 0, 0x26c, 0x1e0)` = 600x480 -> **584x424**, builder `FUN_004417fa`, handler `FUN_00442e8b`). Title `dialogs[0x96]` at (0x28, 0x14), centred. Widgets (dialog-relative; `dialogs.txt`
unless `patch`):

| widget | rect (l, t)-(r, b) | text | stores |
|---|---|---|---|
| label + slider | (0x28, 0x38) / (0x28, 0x54)-(0xe8, 0x6c) | `[0x32]` Game Speed | GameSpeed 0..8 (`game+0x41c`; disabled when `+0x5d8 == 0`) |
| check | (0x28, 0x78)-(0xe8, 0x90) | `[0x37]` Day/Night changes | ShowTimeFlow `0x622770` |
| check | (0x28, 0x94) | `[0x35]` Smoothing | `0x622768` |
| check | (0x28, 0xb0) | `patch[0x34]` Shadows | `0x5f17e8` |
| check | (0x28, 0xcc) | `patch[0x35]` Dynamic lighting | `0x5f17f0` |
| check | (0x28, 0xe8) | `patch[0x36]` Object animations | `0x5f17ec` |
| check | (0x118, 0x29)-(0x1f0, 0x41) | `[0x39]` Show Health | ShowAllHitPoints (client `+0xab8`) |
| check | (0x118, 0x45) | `[0x4e]` Display damage points | ShowFlyingHP (client `+0xabc`) |
| check | (0x118, 0x61) | `[0x9c]` Tips when `game+0x5d8 == 2`, else `[0xaf]` Names & Clans on `0x62278c` (`0x442100`; 2 = single player, INFERRED: only Tips built) | TipsMode `0x622774` |
| check | (0x118, 0x7d) | `patch[0x57]` "Alt. message colors" (**CONFIRMED** `0x442227`, string object `0x621878` = `patch.txt`; registry name MessageColors) | `0x622818` |
| label + 3 checks | (0x118, 0x9a), (0x118, 0xb0 / 0xcc / 0xe8) | `[0xa6]` AutoCast for units: `[0xa7..0xa9]` Own / Allies / Neutral | bits 1 / 2 / 4 of `0x62277c` |
| 3 radio groups | (0x28, 0x120)-(0xd0, 0x168), (0xd0, ..)-(0x178, ..), (0x178, ..)-(0x220, ..) | Formation Mode `[0x3a]` Off / Auto / On (items `[0x3c..0x3e]`); Retreat Mode `[0x3f]` Never / Low / Medium (`[0x41..0x43]`); AutoCast mode `[0xaa]` Minimum / Average / Maximum (`[0xab..0xad]`): the radio's value = the item index 0 / 1 / 2 (class `0x44efe0`, vtable `0x5ccd78`, paint `0x4d7e04`; caption labels (l, 0x108, w, 0x18) above each group rect; **CONFIRMED**) | Formation = view `+0xab0` (default 1 = Auto), Retreat = view `+0xab4` (default 0 = Never) (`0x44153a` points `0x62275c` / `0x622760` at them, ctor `0x402db0`), AutoCast mode = bits `0x10` / `0x20` of `0x62277c` |
| buttons | **CONFIRMED `0x442c7e-0x442d18`**: top = bottom of the last widget (the AutoCast-mode radio, id `0x8d`: `0x168`) + 8 = `0x170`, height `0x18`; OK x `W/7 .. 3W/7`, Cancel `4W/7 .. 6W/7`, W = the dialog width (584: 83..250, 333..500); `0x4d55cb` buttons, font1, ids `0xa` / `0xb` | `[0]` Ok (`0x445`, flag `0x10` = default, `0x442db6`), `[1]` Cancel (`0x446`) | |

**Apply on OK only** (`0x442e8b`): each widget is read (`+0x3c`) into its variable, GameSpeed through `0x48bfaa`; **Animation off forces Lighting off** (`0x442fb7`); AutoCasting is rebuilt as
`8 | mode | 1 / 2 / 4` with mode = radio 0 -> `0`, 1 -> `0x10`, 2 -> `0x30` (**CONFIRMED** `0x442e8b`: start 8, `|= 0x18` / `|= 0x38`; the dialog reads it back as `0x20` set -> 2, else `0x10` set -> 1, else 0; the U key's `0x08 -> 0x18 -> 0x38` is the same three levels); then `0x41a617(Formation)`, `0x41a4ef(Retreat)`, `0x41a5b9(AutoCast)` push to the client. **Cancel closes without applying.** **ESC = Cancel (CONFIRMED):** the class vtable `0x5cc200` has `FUN_004dc595` in slot `0x6c` (the same key handler as the pause / failed windows: ESC sends message `0x446` to slot `0x48`) and `FUN_00442e8b` in slot `0x48`. Defaults: Smoothing 1, ShowTimeFlow 1, TipsMode 1,
AutoCasting `0x19`, Shadows / Lighting / Animation 1, GameSpeed 4. The window is opened by `0x48b33b` (modal).

**Sound Options** (message `0x422`, `0x43cacb(1, 100, 0x1e, 0x280, 0x1c2, ...)` = 540x420 -> **488x360** at (76, 60), handler `0x43d8a7`, opens only when a sound device exists): title `[7]`; label `[0x8f]` Tracks (0x28, 0x3c), left aligned; track list (id 3,
(0x28, 0x50)-(`w' - 0x40`, 0xaa), font1, 4 rows of 19) = the current playlist with the titles of `main/text/tunes.txt` (`<file>=<title>`, map `0x622618`; a missing title is empty, INFERRED), its scroll bar on the right; row 0 is selected at the start, a press only selects (a double click `0x444` has no case); check `[0xa5]` Acknowledgments (0x28, 0xbe)-(0xfc, 0xd6), registry `Acknowledgement`, default 1: 0 silences the order and selection voices (`0x41da50`); buttons Play `[0xc]` (0x28, 0x100)-(0x8c, 0x118) = message `0x477` (`MusicEnabled := 1`, plays the
selected track; the current track goes on), Stop `[0xe]` (0x96, 0x100)-(0xfc, 0x118) = `0x478` (fades, a second press during the fade cuts it; `MusicEnabled := 0`), Return `[0]` (0x28, 0x122)-(0xfc, 0x13a) = `0x476`; right column x 0x102 .. `w' - 0x28`: label `[0x10]` Music volume (y 0xaf) +
slider id 6 (y 0xbe..0xd6), `[0x11]` SFX volume (0xe0) + slider 7 (0xf0..0x108), `[0x12]` Speech volume (0x113) + slider 8 (0x122..0x13a); the three labels are centred (flag 2). Tooltips: below. Play, Stop and the music slider are disabled when there is no music device or the playlist is empty.
**Keyboard:** the first focus is Return, then in Tab order Acknowledgments, the list, Play, Stop, the three sliders; links: Play / Stop Up - Acknowledgments, Play / Stop Down - Return, Play Right - Stop, slider to slider vertically, Speech Left - Return; a focused slider takes Left / Right as steps (`0x4db76a`). The "Random Order" widget `[9]` is handled but never built.
**Sliders act live** (message `0x46e`: id 6 sets the music volume, 7 `0x622698`, 8 `0x6226a0`) and **Cancel does not revert them** (there is no Cancel button); releasing a slider sends `0x474`: id 7 selects `sfx[100]` (`0x420eb0(100)`) and plays it at the SFX volume (`0x45aa2f`, priority `0xdc`), id 8 plays **whatever sample is current** at the speech volume without selecting one
(CONFIRMED `0x43d8a4`; so after an SFX test it is the same sword sample, INFERRED; the engine plays nothing for the speech release). **ESC** (slot `0x6c` `FUN_004dc595`, vtable `0x5cbcb0`, handler `0x43d8a4`) falls to the default `FUN_004dc2b0(0x446)` = close; the Return button (`0x476`) first stores the Acknowledgments check and then closes with `0x445`; Play (`0x477`) sets `MusicEnabled`, plays the selected track and Stop (`0x478`) stops (fade 2000 / 8000 on device kind 1). Slider position -> mB: `mB = trunc(-R * ((pos - R) / R)^2)` (`0x45b3a3`), inverse `pos = trunc(R - R * sqrt(-mB / R))` (`0x45b36e`); the engine keeps the K11
percent scale ([audio §6](audio.md)).

**Tooltips of both windows (CONFIRMED, builders `0x4417fa` / `0x43cb0d`).** Both classes and all their widgets use the generic slot 5 `0x4d43b5` (the widget's own string `+0x3c`), set by the last constructor argument (button `0x4d5470`, slider `0x4da54d`, list `0x4d82f8`, check `0x44ee70`, radio `0x44efe0`). `dialogs.txt` lines:

| Sound Options widget | line | Game Options widget | line |
|---|---|---|---|
| Return | `0x08` "Return to Game" | Game Speed slider | `0x33` |
| Acknowledgments check | `0xa5` (= its caption) | Formation Mode group | `0x3b` |
| track list (not its scroll bar) | `0x0b` "Select track" | Retreat Mode group | `0x40` |
| Play / Stop | `0x0d` / `0x0f` | AutoCast mode group | `0xae`, four lines (`#` breaks) |
| Music / SFX / Speech slider | `0x13` / `0x14` / `0x15` | every check box, the labels | none (0 passed) |
| title, labels | none | Ok / Cancel | none (`0x61b25c` / `0x61b260`: zero-filled data without a writer) |

A radio group is one widget (one text for its three rows). The hook ignores the enabled flag, so a disabled widget answers too: with no music device Play, Stop and the Music slider get `0x17` "Music is not available.", then with an empty playlist `0x4b` "Music options are not available now" (set last, so it wins). Delay, box, font and colours are the shared ones ([ui-layout 11.6b](ui-layout.md)); nothing turns them off here (enable flag, same section). The box goes with a pointer move, after 25.5 s, and **with every mouse button or key message** (`FUN_00427ea5` at the end of the main window's handlers: `0x484a76` WM_KEYDOWN, `0x48521c` WM_KEYUP, `0x48509b` / `0x485291` the SYSKEY pair, `0x4852d8` cases `0x201`-`0x206`); that does not reset the clock, so it comes back only after a move. Engine: `OptionsPages.tooltip_text` / `update(dt_ms)`, driven by `optionsview.run_options` and the town scene; DECISIONs: the clock starts at the opening of the window, a missing music device counts as an empty playlist (`0x4b`), key releases are not seen. A held button follows the mission's rule ([ui-layout 11.6b](ui-layout.md), `TooltipTimer.update(left, right)`): left held, no box at the crossing (DECISION: the exe's flash of at most 66 ms is dropped); right held, moves are not looked at and the clock runs on at the old place until the release. The shell keeps the buttons down in `Shell.held`, so a window opened by a press starts with them (`Tips.tips_open(held)`).

**Tooltips of the other shell windows (CONFIRMED slot 5 routines; `main.txt` lines).** One mixin serves them all, `engine/shell/tips.py` (`Tips`: `tips_open`, `tips_event`, `tips_update`, `tooltip_op`; `DollTips` adds the items worn on a paper doll):

| Window | Slot 5 | Texts |
|---|---|---|
| Save / Load | [save-ui 2](save-ui.md) | `dialogs.txt` |
| New game | `0x4374bf` | mask 20 / 40 / 60 (difficulty) -> `0xf7` / `0xf8` / `0xf9`; heroes 80 / 100 / 120 / 140 -> `0xfa` / `0xfc` / `0xfd` / `0xfb`; Cancel 160 -> `0xff`; OK 180 -> `0xfe`; name edit `0x100` |
| Character panel | `0x429b01`, `0x42d292` | [chargen 1.6](chargen.md) |
| Town scenes | `0x4cddc3`, `0x4d31bd` | [town-scenes](town-scenes.md) |
| Inn | `0x4ae232`, `0x495bfd` | [town-inn 3f](town-inn.md) |
| Shop | | [shop-tooltips-rea](shop-tooltips-rea.md) |

None: main menu, hall of fame, credits, the cut-scene list, the text windows and the Yes / No question. The open "tips" window is a child above its panel without a text of its own, so the panel is silent under it. The hero statistics rows (the info panel in text mode, in mission, shop and inn, and the inn's left sheet) have the texts of [ui-layout 11.1b](ui-layout.md). The inn's centre panel answers only over the reward cells of a network game (`0x4995da`, unreachable in the campaign: [town-inn 3f](town-inn.md)). Tests `tests/test_engine_shell_tips.py`.

**Game speed** (`0x48bfaa`, jump table `0x48c0be`): 0..8, default 4; ticks per second `{8, 10, 12, 14, 16, 20, 24, 28, 32}`, period `1000 / rate` integer ms `{125, 100, 83, 71, 62, 50, 41, 35, 31}` (the table of
[simulation](simulation.md) section 2); the change re-bases the tick clock.

**Look and behaviour (CONFIRMED: slider `0x4da80f` draw, `0x4da324` thumb rect, `0x4da4a1` x -> value, `0x4dade4` mouse down, vtable `0x5d00e8`; check group `0x4d757c`).**
- **Slider** (`graphics\interface\scrlbars.256`, 26 frames of 24x24; horizontal when the rect is wider than high): the left end **frame 0** (pressed **3**) at the rect's left, the rail **frame 7** tiled every 24 px from the second tile to
  `width / 24 - 1`, the right end **frame 8** (pressed **11**) at `right - 24`, the thumb **frame 10** (the eye) last; each frame is preceded by its own darkened silhouette at (+4, +4) (the thumb at (+5, +4), drawn 1 px right of its
  rect), darken level **4** (`dst * 12 / 16`). The vertical bar uses frames `0x12` / `0x15` (top, pressed), `0x13` (rail), `0x14` / `0x17` (bottom, pressed), `0x16` (thumb). Thumb rect: left `= l - 4 + 24 + usable * value / max`,
  16 wide, `usable = width - (2 * 24 - 8) - 12 = width - 52` (`max == 0`: `l - 4 + 24`). **Press** (`0x4dade4`): left of the thumb `value -= max(1, max >> 4)` (clamped at 0), right of it `+=` (clamped at `max`), on the thumb the drag starts and
  the value follows the pointer by `0x4da4a1`: `value = clamp(max * (x - (l + 2 + 24)) / usable)` (truncated toward zero); every change posts `0x46e` (id, value); the pressed end frame shows while the side region is held. The end frames are not buttons of their own.
- **Check box** (`radiob.256`: frame **2** off / **3** on, 24x24; frames 0 / 1 are the radio button, 4 / 5 the 16x16 variants): darkened silhouette (level 4) at (left + 5, row + 4), the frame at (left + 1, row); the caption at
  (left + 6 + 24, row + 5) in font1, shadow 1, **gold table `0x620d90` while the widget has the focus bit 4** (the pointer-over rule of the buttons), else the normal table `0x620928`.
- **Radio group** (`0x44efe0` = the check class `0x44ee70`'s sibling over the base `0x4d72af`; paint `0x4d7e04`, press `0x4d806b` / `0x4d8280`, row test `0x4d7405`): one widget per group, rect = 3 rows of **24** (the height of `radiob` frame 0; Formation (0x28, 0x120)-(0xd0, 0x168), Retreat (0xd0, ..)-(0x178, ..), AutoCast (0x178, ..)-(0x220, ..)), value at `+0x80`; row i at top + 24 i: darkened silhouette (level 4) of the picture at (left + 5, row + 4), the picture at (left + 1, row), **frame 1 selected / 0 not** (24x24), caption at (left + 6 + 24, row + 5) in font1, shadow 1, gold `0x620d90` **only on the selected row and only while the group has focus bit 4**, every other row the normal table `0x620928`. The group caption is a separate label (left aligned, (l, 0x108)-(r, 0x120)). **Press** (not release; the check group `0x4d77e6` too) with focus: row = (y - top) / 24, over the full group width, sets the value and posts `0x46e` (id, value); Up / Down (`0x26` / `0x28`) step the value (clamped), Space restores the stored one. The radio value is the item index: Retreat 0 Never / 1 Low Health / 2 Medium Health; the exe's percent per value is 0 / 10 / 30 of max HP ([unit-struct](unit-struct.md), `0x41a4ef`).
- **Disabled look (CONFIRMED, every widget of the family)**: when the flag bit 1 is clear the rect expanded by 1 px is darkened by `FUN_004564df(rect, level 3)` (`dst * 13 / 16`), the same as the dialog buttons; no other change.
- Check boxes, radios and sliders play **no sound**; the text buttons do (`0x4d5c86`, priority `0xdc`; which of the sound indices 1 / 2 / 4 each mouse event uses is open: the engine plays the dialog click, id 2, on the press).

### 5.2 Registry names (CONFIRMED `0x441372` writer, `0x4415d4` reader; HKLM `SOFTWARE\Rage of Mages 2`, DWORDs, written at exit `0x440cd2`)

GameSpeed, FormationMode, WimpyMode, ShowAllHitPoints, Smoothing, ShowFlyingHP, ShowTimeFlow, TipsMode, AutoCasting, Acknowledgement, Shadows, Lighting, Animation, ClanNames, MessageColors; sound:
SoundMusPos, SoundSfxPos, SoundSpeechPos, MusicEnabled, SoundRandom ([sound §5](../formats/sound.md)); video: `RESOLUTION` (string); videos seen: `Using VxD` (a bit per cut-scene code, forced >= 1).

### 5.3 The engine's options (DECISION: the file, the subset, the reach)

The settings file is the K11 file (`~/.config/allods2-engine/settings.json`, `$ALLODS2_SETTINGS`; [audio §6](audio.md)), now with the options the engine applies. The windows open **from the in-game menu** (ESC ->
Game Options / Sound Options, enabled since L0; `GameUi.options_request`, then `window.run` runs `backend_pygame/optionsview.run_options` as a modal sub-loop over the frozen frame; one-to-one with the exe, so the shell has no
options screen and no key for them). `engine/shell/options.py` `OptionsPages` is the component: the original's rects for the widgets built; frames 584x424 and 488x360 (L2 built every widget of the original's Game Options).
The radio look is CONFIRMED (above). Game Options OK also takes effect in the running game at once (draw options, day / night, a changed speed re-bases the tick clock `0x48bfaa`); the sound sliders are live.

| field | widget | reaches |
|---|---|---|
| `game_speed` 0..8 (4) | Game Speed slider | `window.run(speed=)` (`play` / shell games; `--speed N` overrides for a run) |
| `day_night` (on) | Day/Night changes | `TerrainView.set_time_flow` at the start of a `PlaySession` |
| `smoothing`, `shadows`, `animation`, `lighting`, `show_health`, `flying_damage` | the checks | `DrawOptions` (`engine.__main__.game_options`; Animation off forces Lighting off, as `0x442fb7`) |
| `sfx`, `music`, `speech` 0..100 | the three sliders, **live**, the file is written when the page is left; the SFX release plays `sfx[100]` | the buses (`Audio.apply_settings`) |
| `music_enabled` | Play / Stop | `Audio.music_track`: Play opens the selected track of the current playlist. DECISION: pygame cannot undo a fade, so Play after Stop restarts the track from its beginning |
| `acknowledgement` (on) | Acknowledgments | the order voices (`AudioDirector.command`); stored by Return / Enter only, ESC leaves it |
| `formation` 0..2 (1), `retreat` 0..2 (0), `autocasting` (`0x19`) | the three radio groups (Formation Off / Auto / On, Retreat Never / Low / Medium, AutoCast mode Minimum / Average / Maximum = `0` / `0x10` / `0x30`, CONFIRMED) and the three AutoCast checks (bits 1 / 2 / 4) | `window.run` sends `SetFormation` / `SetRetreatMode` / `SetAutoCast` (messages `0x46` sub 2 / 1 / 3) at the start for the values that differ from the game's and after Game Options OK; Ctrl+W / Ctrl+U now send theirs too |
| `tips` (on), `message_colours` (off) | Tips, Alt. message colors (MessageColors) | the shell's tips windows (`tipswin.py`) and the one of a mission dialogue (`tips:`); the alternative colour tables of the message list (`MessageLine.alternative`) |

Game Options **apply on OK** (the draft is a copy; Cancel, ESC and leaving discard it), OK saves the file. Both windows have the original's tooltips (5.1). A game started from the shell reads the file at its start; a change
made later affects the next game.

## 6. Videos (CONFIRMED: headers read from `video.res`; `movies.res` holds only shop / inn bitmap animations)

All eight files are **Smacker 2** (`SMK2`, standard, played with `smackw32.dll`): flags 0 (no ring frame, no Y-interlace), frame time -6666 = 66.66 ms = **15 fps**, **one audio track, 22,050 Hz, 16-bit stereo,
compressed** (6,272 bytes of decoded audio per frame, 94,080 uncompressed bytes in the header's size field).

| file | size | frames | length | fades (`.reg`) |
|---|---|---|---|---|
| `video\logos\publisher.smk` | 640x480 | 368 | 24.5 s | none |
| `video\logos\nival.smk` | 640x480 | 165 | 11.0 s | Fading1 frames 159-164 1.0 -> 0.0 |
| `video\intro\01.smk` | 640x360 | 773 | 51.5 s | in 0-5 (0.0 -> 1.0), out 767-772 |
| `video\teleport\01.smk` | 640x360 | 167 | 11.1 s | in 0-5, out 161-166 |
| `video\stars\01.smk` | 640x360 | 186 | 12.4 s | in 0-5, out 180-185 |
| `video\crown\01.smk` | 640x360 | 234 | 15.6 s | in 0-5, out 228-233 |
| `video\knights\01.smk` | 640x360 | 542 | 36.1 s | none |
| `video\druids\01.smk` | 640x360 | 542 | 36.1 s | in 0-5, out 536-541 |

The `.reg` next to each file (`Common/startx`, `starty` = 0, `nFadings`, `Fading<n>/startframe, endframe, startfade, endfade` floats; the reader knows `nPanaramings` / `Panaraming<n>` too, none installed) is parsed by
`0x4c4147-0x4c4467`; the fade engine is **CONFIRMED** (per-frame step `0x4c399a`, order at `0x4c39d1-0x4c3a5a`): after `SmackWait` succeeds, `0x4c4561` starts a record when its `startframe` equals the current frame (`smk+0x374`): `0x4c4840(len = endframe - startframe, startfade, endfade)` stores `fade = startfade` (`+0x33c`), `step = (endfade - startfade) / len` (float32, `+0x340`), the remaining frame count `len` (`+0x344`) and the active flag (`+0x34`); then `0x4c38d1` runs on the same frame: **`fade += step`, every byte of the 768-byte Smacker palette (`smk+0x6c`, 256 x RGB) -> `trunc(byte * fade)`** into a copy at `+0x38`, `len` -= 1, and at 0 the fade deactivates (`0x4c4890`); while active the copy is set with `SmackBlitSetPalette` (`0x6cf0f4`), otherwise the raw palette is set only when the Smacker palette changed (`smk+0x68`). So a fade-in record (0 -> 1, start 0, end 5) shows factors 0.2, 0.4, 0.6, 0.8, 1.0 on frames 0-4; a fade-out (1 -> 0, start 161, end 166) 0.8, 0.6, 0.4, 0.2, 0.0 on frames 161-165, and the last frame (166) keeps that black palette (nothing re-sets it); the 8-bit pixels are untouched, only the palette is scaled (a decoder does the same on the palette it passes to the blit). The panning records (`0x4c4618`) set the scroll steps `+0x360` / `+0x364`; none is installed. API: `SmackOpen(buffer,
0xff000, -1)` on the open file (`0x4c3bee`; CONFIRMED in `smackw32.dll`: `0x1000` = the first argument is a file handle, `0xfe000` = the seven audio tracks, the never-drop flag `0x400` is not set, so late pictures are dropped, [cutscenes-rea 8](cutscenes-rea.md#8-the-timing-inside-smackw32dll); `-1` = the extra buffer is sized by the library, INFERRED; neither changes what is decoded, the files have one audio track), `SmackUseMMX`, `SmackSoundUseDirectSound`, per frame `SmackWait` / `SmackDoFrame` / `SmackBlit`; the surface must be 565 or 555 (else "Unsupported pixel format").
Chapter videos: `0x48f919(code)` plays `video\<cutpaths.txt line code>\NN.smk` for NN = 1, 2, ... while the file exists (only `01` is installed) and sets bit `code` of the seen mask; codes 0 intro, 1 teleport, 2 stars,
3 crown, 4 knights, 5 druids. Triggers: start-up (0), mission victory (`0x486cc8`, `ScenarioLeaveLocation`: after missions 10 -> 1, 30 -> 2, 70 / 80 -> 3, 110 -> 4 or 5, [triggers §11](triggers.md)), world-map entry (`0x487daf`), the
Cut Scenes list (`0x48a7fb`). Built in m1 ([cutscenes](cutscenes.md); REA corrections: [cutscenes-rea 7](cutscenes-rea.md#7-corrections-to-the-earlier-notes): the loop skips missing `NN` and only an abort stops it, `0x487daf` is leaving a town, the seen bit is set and saved before the first frame, the list passes the row index). Without a video backend the engine still only logs `video skipped: <name>`.

## 7. Tests

`test_engine_shell_saveload.py` (L10d): the Save / Load / Delete windows' rules over synthetic slots, the main menu's LOAD enable, and a scripted run (new game, missions, save in a town, Exit to Main Menu, LOAD, continue through the inn / map / next mission); goldens `save_dialog`, `save_dialog_typed`, `load_dialog`, `delete_confirm`.

`test_engine_shell.py`: the graph (every legal edge works, every other raises, the close box quits from every screen), the main menu (mask -> button, hover / held / disabled drawing, sound on the press, action on the
release over the same button, a release elsewhere does nothing, centring at 800x600), a scripted run menu -> new game -> cancel -> options -> back -> exit that follows the graph, new game needing a hero, **no `World`
before the game screen** (`World.__init__` counted) and the game screen dropping it on exit, the golden screenshots per screen (`golden.json["shell"]`: startup, menu idle / hover / held / disabled / exit, new game idle /
hero hover / chosen / OK hover, the options pages game / hover / sound over black, the menu at 800x600). `test_engine_shell_options.py` (`OptionsPages` driven by events): frame sizes, OK / Cancel / ESC / Enter, Animation forcing Lighting, the slider range, live sound sliders, the SFX test
sound, Play / Stop, **persistence across a restart** through the real file, the options reaching `DrawOptions`, checked vs unchecked boxes. `test_engine_shell_loop.py`: the real pygame loop headless with scripted events
through the whole shell (new game -> character generator Accept -> locations -> a real campaign mission: ESC -> Game Options OK, Sound Options Stop, End Quest) and back (display, fonts and loop survive the hand-over; the session files are written). The game screen's own goldens are `golden.json["interface"]` and `["ui"]`.

`test_engine_shell_campaign.py` (L2): the character generator's rules (cost table, template start values, the worked example of chargen.md 2.6, limits, free steps, the unpickable fifth class, point conservation), its screen (stat buttons and classes
act on the press with their sounds, text buttons on the release over the same button, Esc ignored, Enter = Accept, Accept without changes = school 1, the hint and `#tips7`, TipsMode off), `locations`, a scripted menu -> three missions run with the
objective oracle as the player (history `newgame, chargen, locations, (game, locations) x3`), a defeat = menu without carry-over, the ending = menu. Goldens `chargen`, `chargen_changed`, `chargen_mage_air`.

## Open questions

- (`0x40d480` is decoded, see 3.3: a session reset, no game-state clear.)
- Game Options / Sound Options: the sound index of each text-button event (the slider and check-box looks, the OK / Cancel rects and ESC are answered).
- Whether the GOG build passes the CD check `0x62282c` (the menu would then have four disabled buttons), and the keyboard behaviour of the menu (INFERRED from the absent key handling, never run).
