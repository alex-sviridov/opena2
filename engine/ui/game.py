"""`GameUi`: the J1 interface state that is neither the world nor the sim (docs/engine/ui-layout.md 11): the info panel mode, the modal
stack (menu, End Quest, pause, story, mission result), the message line and its sources, key / click routing for the panels.

It reads the world and produces only commands (through `OrderInput`) or UI actions; it never changes the simulation.  The backend loop
asks `frozen` before stepping (a modal window stops the server step, the message drain and the edge scroll, 11.4) and routes keys and
mouse buttons here first.  No pygame: keys arrive as names ('escape', 'pause', 'tab', 'return', a lower-case letter)."""

from allods2.formats.itemdefs import int_prefix
from engine.sim import campaign as campaign_mod, spells as spells_mod
from engine.sim.commands import Cheat, DropGold
from engine.world import CheatReply

from . import bar, documents, info, messages as messages_mod, modal, story
from .book import SpellBookWindow
from .chat import CHANNEL_COLOURS, CHAT_MS, CHEAT_LEVEL, HIDE_MAP, PRIVATE, SHOW_MAP, ChatLine, split_channel
from .pack import PackWindow
from .messages import PickupWatch
from .knowledge import Knowledge
from .orders import MainText, MessageLine
from .widgets import info_button_rect

QUIT_REASONS = ("menu", "windows", "victory", "defeat", "load")

# UI sound ids (sfx.reg, docs/engine/audio.md 2.5) and priorities: the UI always gets a voice (`0xdc`), the message line plays at 100
S_CLICK00, S_CLICK01, S_IBOOK, S_CLICK04, S_MESSAGE, S_COMPLETE, S_FAILED = 1, 2, 7, 8, 15, 14, 16
UI_PRIORITY, MESSAGE_PRIORITY = 0xDC, 0x64
TIPS_RECT = (0xA, 0x14, 0x172, 0xBC)         # (l, t, r, b) in the view, `0x487fda`-`0x487fe6`
CHAPTER_VAR, CHAPTER_END = 0x300, 0x78       # the scenario chapter variable and the value from which a won mission skips the complete window (`FUN_00493da0`)
CHEAT_CODE_PREFIX, CHEAT_ON_LEVEL, CHEAT_ON_TEXT = "##Cowar", 0x6A, 0xDD     # the activation code (ctor `0x5674dc`, check `FUN_00567618`), `FUN_0053ddb0(0x6a)`, sub 5 lines 0xdd / 0xde
CHEAT_FAIL_TEXT = 0xDF                 # sub 6, lines 0xdf / 0xe0: only a `#create` that failed (sim/cheats.py)
CHEAT_TEXT, CHEAT_MS = 0xE1, 5000      # sub 7: "Player" / "has succesfully entered a cheat code!" (main.txt lines 0xe1, 0xe2), `push 0x1388` at 0x40ea03


class GameUi:
    """`main` / `dialogs` / `unit_names`: `MainText` objects (`.line(i)`, `.lines`); `mission_text`: the whole `mission<id>.txt` or None."""

    def __init__(self, layout, world, player_id, main, dialogs, unit_names, mission_text=None, trace=False, hero_name="Hero",
                 messages=None, know_all=False, knowledge=None, camp=None, wrap=None, patch=None, building_names=None,
                 panel=None):
        self.layout, self.world, self.player_id = layout, world, player_id
        self.main, self.dialogs, self.unit_names = main, dialogs, unit_names
        self.building_names = building_names if building_names is not None else MainText()      # building.txt (structure names)
        self.patch = patch if patch is not None else MainText()      # patch.txt (the network / system messages)
        self.toggles = messages_mod.OptionToggles()
        self.mission_text = mission_text
        self.wrap = wrap or modal.plain_wrap           # `wrap(text, width_px) -> lines` in font1 (the backend passes the real one)
        self.trace, self.hero_name, self.know_all = trace, hero_name, know_all
        self.knowledge = knowledge if knowledge is not None else Knowledge()     # the viewer's kill counts per type (info panel detail level)
        self.messages = messages if messages is not None else MessageLine()
        self.modals = modal.ModalStack()
        self.camp = camp or campaign_mod.Campaign()
        self.panel = panel if panel is not None else info.PanelMode()        # the info panel's mode flag; the shell's one outlives the mission
        if layout.text_in_extra:
            self.panel.mode = info.MODE_PICTURE     # 1024x768: the mission's draw writes the flag (`0x4af46d`), so the picture stays afterwards too
        self.book = SpellBookWindow(layout)        # the spell book window (bottom bar id 3), closed at the start (ui-layout 11.12)
        self.chat = ChatLine(layout)               # the chat input line (strip 0x4b0), closed at the start (ui-layout 11.5)
        self.cheat_level = 0                       # the player's `+0xa78` byte; `#show map` needs > 0x32 (origin: a typed cheat-code line, ui-layout 11.5; the engine default is off)
        self.pack = PackWindow(layout)             # the backpack window (bottom bar id 2), closed at the start (ui-layout 11.13)
        self.documents = []                        # the wrapped lines of each quest document; the backend supplies them (ui-layout 11.14)
        self.pack.on_documents = self.open_documents
        self.pack.on_money = self.open_gold
        self.gold_dialog = None                    # the amount dialog of the money cell, built at its first opening
        self.measure = lambda text: 6 * len(text)  # the pixel width of a text in font1 (the backend passes the real one)
        self.capture_release = None                # () -> None: the left release of a world press still held, run after a bar toggle (`0x40c2d4`, `0x40c34d`); the loop supplies it
        self.commands = []                         # commands of the dialogs; the loop takes them (`take_commands`)
        self.doll_mask = None                      # (unit) -> the 240x160 hit mask of its paper doll (ids slot + 1, 0 none); the backend supplies it
        self.quit = None                        # a QUIT_REASONS value once the player left the mission
        self.options_request = None             # "game" / "sound": the menu asked for an options window (the backend runs it, `0x41b` / `0x422`)
        self.files = False                      # the Save / Load entries of the menu: False, True or (save, load) enable flags; the backend sets it when the shell has a slot folder (L10e-B)
        self.file_request = None                # "save" / "load": the menu asked for the Save / Load window (the backend runs it, `0x41a` / `0x418`)
        self.load_file = None                   # the file the Load window chose (quit reason "load")
        self.load_result = None                 # what `saveload.load_file` made of it (the next screen), loaded while the window was open
        self.tips_on = True                     # TipsMode `0x622774` (the option "Tips"); the backend copies it from / to the settings
        self.make_tips = None                   # (x, y, w, h) -> the tips window object (`shell/tipswin.py`); the backend supplies it
        self.tips = None                        # the open tips window of a dialogue (child 0x10 of the view, message `0x45b`), its text and the armed part
        self.tips_text, self.tips_pressed = "", None
        self.queue = []                         # story numbers waiting for the modal stack to empty (exe list 0x627170)
        self.bar = bar.BarWindow()              # the command bar's highlight state and press rules (11.2)
        self.pressed = None                     # (dialog, button index) under a held left button
        self.watch = PickupWatch(world, player_id)
        self._complete_shown = self._failed_shown = False
        self.sounds = []                        # [(sfx id, priority)] the backend plays and clears each frame (audio.md 2.5); the UI never plays anything itself

    def sound(self, sid, priority=UI_PRIORITY):
        """Queue a flat UI sound (the exe's `FUN_0045aa2f(id, 0, 0, 0xdc)`)."""
        self.sounds.append((sid, priority))

    def take_sounds(self):
        out, self.sounds = self.sounds, []
        return out

    # -- state the loop reads ------------------------------------------------------------------------------------------------------
    @property
    def frozen(self):
        """A modal window is open: no sim step, no scroll, no world input (11.4)."""
        return self.modals.frozen

    def main_text(self, i):
        return self.main.line(i)

    def dialog_text(self, i):
        return self.dialogs.line(i)

    def patch_text(self, i):
        return self.patch.line(i)

    def option_key(self, name, now_ms):
        """A Ctrl+<name> option key with no other owner (W, N, C, U; `messages.OptionToggles`): shows its 2000 ms system line.  True when handled."""
        line = self.toggles.press(name, self.main, self.patch)
        if line is None:
            return False
        self.messages.alternative = bool(self.toggles.colours)          # `FUN_004756c3` runs before the line is shown
        self.messages.show(line, now_ms, messages_mod.OPTION_MS)
        return True

    # -- opening dialogs -----------------------------------------------------------------------------------------------------------
    def open_menu(self):
        """ESC / the disk button (window message `0x416`): only while no modal is open (mode 1)."""
        if not self.frozen:
            self.modals.push(modal.menu_dialog(self.layout, self.dialog_text, self.files))
            return True
        return False

    def open_documents(self):
        """Message `0x463` (`0x48784e`: only with no modal open): the Quest Documents window, at its first page (11.14)."""
        if self.frozen:
            return False
        self.modals.push(documents.DocumentsWindow(self.layout.size, self.documents))
        return True

    def open_gold(self):
        """The double click on the money cell (`0x4a387f`): the amount dialog, with "0" in its field."""
        if self.frozen:
            return False
        if self.gold_dialog is None:
            from .golddialog import GoldDialog
            self.gold_dialog = GoldDialog(self.layout.size, self.dialog_text, self.measure)
        self.gold_dialog.show()
        self.modals.push(self.gold_dialog)
        return True

    def drop_amount(self):
        """Ok of the amount dialog (`0x4411a2`): the gold leaves the client's cell and message `0x23` names the main hero's own cell; the server refuses an amount of 0."""
        self.modals.pop()
        w, pk = self.world, self.pack
        hero = w.units.get(w.players[self.player_id].main_hero)
        n = self.gold_dialog.amount(pk.shown_gold(w))
        if hero is not None and n > 0:
            pk.taken += n
            self.commands.append(DropGold(self.player_id, (hero.id,), n, (hero.x, hero.y)))

    def take_commands(self):
        out, self.commands = self.commands, []
        return out

    def modal_tip(self, pos):
        """The tooltip text of the open modal's button: only the amount dialog's buttons have one here."""
        top = self.modals.top
        return top.tip_at(pos) if top is not None and top.kind == "gold" else ""

    def toggle_pause(self):
        """The Pause key: the notice window, closed again by the key, ESC or OK; ignored inside other dialogs (mode != 1)."""
        top = self.modals.top
        if top is None:
            self.modals.push(modal.pause_dialog(self.layout, self.main_text, self.wrap))
        elif top.kind == "pause":
            self.modals.pop()
        else:
            return False
        return True

    @property
    def panel_mode(self):
        return self.panel.mode

    @property
    def shown_mode(self):
        """The info panel's mode as drawn: forced to the picture when window 8 holds the text (1024x768: `FUN_004af3bf` sets `+0x70 = 1`)."""
        return info.MODE_PICTURE if self.layout.text_in_extra else self.panel_mode

    def toggle_mode(self):
        """The panel's mode button / TAB (message `0x412`; ignored while window 8 holds the text, `FUN_004ae89e`)."""
        if self.layout.text_in_extra:
            return
        self.panel.toggle()

    def show_story(self, sec):
        """Open the story window for the section text `sec` (11.5): the hero flags and the unit tests come from the world."""
        hero = self.world.units.get(self.world.players[self.player_id].main_hero)
        flags = story.hero_flags(info.is_female(hero), info.is_mage(hero)) if hero is not None else 0
        self.modals.push(modal.story_dialog(self.layout, self.main_text, sec, flags, self._npc_alive, self.wrap, self._npc_picture))

    @staticmethod
    def npc_id(u):
        """The exe's `+0x1dc` of a unit = its server id, reduced for humans above 10000 (`(v / 10) % 1000`: the four starting heroes are all 21)."""
        v = u.server_id
        return (v // 10) % 1000 if u.human and v > 10000 else v

    def _npc_unit(self, npc):
        for u in self.world.units.values():
            if u.hp > 0 and self.npc_id(u) == npc:
                return u
        return None

    def _npc_alive(self, npc):
        return self._npc_unit(npc) is not None

    def _npc_picture(self, npc):
        u = self._npc_unit(npc)
        return None if u is None else u.id

    # -- actions -------------------------------------------------------------------------------------------------------------------
    def apply(self, action):
        """Run a dialog action; returns the action for the caller's information."""
        if action is None or action == modal.NOOP:
            return action
        kind = action[0]
        if kind == "close":
            self.modals.pop()
        elif kind == "gold":
            self.drop_amount()
        elif kind == "return":
            self.modals.clear()
        elif kind == "story_next":
            top = self.modals.top
            if top is not None and top.story is not None and not modal.advance(top):
                self.modals.pop()                   # no more pages: message 0x445 closes it, after message 0x45b with the last `tips:` value
                if top.story.tips:
                    self.open_tips(top.story.tips)
        elif kind == "open":
            if action[1] == "endquest":
                self.modals.push(modal.endquest_dialog(self.layout, self.dialog_text, self.world.mission_complete))
            elif action[1] == "objectives":
                self.modals.clear()                         # the message arrives with bit 8 clear, as the options windows' (`0x486164` needs `+0x404 == 1`)
                state = self.world.script.scenario_vars if self.world.script is not None else {}
                self.modals.push(modal.objectives_dialog(self.layout, self.main_text, self.dialog_text, self.mission_text,
                                                         lambda n: state.get(campaign_mod.SUBOBJECTIVE_BASE + n, 0), self.wrap))
            elif action[1] in ("save", "load"):
                self.file_request = action[1]               # the menu closes; the backend runs the window over the frozen frame
                self.modals.clear()
            elif action[1] in ("gameoptions", "soundoptions"):
                self.options_request = action[1][:-7]       # the menu closes (the message arrives with bit 8 clear: `0x485cc4` needs `+0x404 == 1`)
                self.modals.clear()
        elif kind == "quit":
            self.quit = action[1]
            self.modals.clear()
        if not self.modals.frozen and self.queue:               # the queued story windows follow the last dialog
            self.show_queued()
        return action

    # -- the tips window of a dialogue (message `0x45b`, `0x487f05`) -----------------------------------------------------------------
    def open_tips(self, n):
        """The section `#tips<n>` of the mission text in a tips window at (10, 20) of the view, in place of an older one; nothing with the option off.  The game runs on under it."""
        if not self.tips_on or self.make_tips is None:
            return
        v = self.layout.viewport
        l, t, r, b = TIPS_RECT
        self.tips = self.make_tips((v.x + l, v.y + t, r - l, b - t))
        self.tips_text, self.tips_pressed = story.section(self.mission_text or "", "tips%d" % n).strip("\r\n"), None

    def tips_press(self, pos):
        """A left press: True when it is on Close or the check box (the rest of the window leaves the mouse to the view)."""
        self.tips_pressed = self.tips.hit(*pos) if self.tips is not None and not self.frozen else None
        if self.tips_pressed is not None:
            self.sound(S_CLICK01)
        return self.tips_pressed is not None

    def tips_release(self, pos):
        """The release of such a press: Close removes the window (message `0x45a`, `0x48816e`), the check box writes TipsMode at once (`0x4df278`)."""
        armed, self.tips_pressed = self.tips_pressed, None
        if armed is None:
            return False
        if self.tips is not None and self.tips.hit(*pos) == armed:
            if armed == "close":
                self.tips = None
            else:
                self.tips_on = self.tips.toggle()
        return True

    def show_queued(self):
        while self.queue and not self.frozen:
            self._story(self.queue.pop(0))

    # -- keys ----------------------------------------------------------------------------------------------------------------------
    def key(self, name, char="", shift=False):
        """Route a key.  Returns True when the UI consumed it (a modal open: always; ESC / Pause / TAB otherwise).  In mission mode 1 (no modal) the other
        keys are left to `OrderInput` and the loop."""
        top = self.modals.top
        if top is None and self.chat.open:
            return True                         # while the line is open every key goes to it (`0x40c8db`); `chat_key` carries the character
        if top is not None:
            if name == "pause" and top.kind == "pause":
                self.modals.pop()
            elif top.kind == "gold":
                self.apply(top.key(name, char, shift))
            else:
                self.apply(top.key(name))
            return True
        if name == "return":
            self.open_chat()                    # `FUN_0040c8a0` key 0x0d -> `FUN_0048f36e` (mission mode, no network test)
            return True
        if name == "escape":
            return self.open_menu()
        if name == "pause":
            return self.toggle_pause()
        if name in ("b", "q"):
            self.toggle_book()                  # `0x40cd29` (B / Q): message 0x40f, mission mode only
            return True
        if name in ("i", "`", "~"):
            self.toggle_pack()                  # `0x40ccb6` (I, the backquote key): message 0x40e
            return True
        if name == " ":
            self.space()                        # `0x40cd6e`: neither bar open -> both open, else the open ones close
            return True
        if name == "tab":
            self.toggle_mode()
            return True
        return False

    # -- the chat input line ---------------------------------------------------------------------------------------------------------
    def open_chat(self):
        """Enter: the rect sits above the open bottom windows (`FUN_0043b548`: the heights of window 3 = the book and window 2 = the pack, when present)."""
        bars = (self.book.rect.h if self.book.open else 0) + (self.pack.rect.h if self.pack.open else 0)
        self.chat.activate(bars)

    def chat_key(self, name, char, now_ms):
        """A key while the line is open (`FUN_0043b495`); Enter submits, Esc cancels.  Returns the action of the chat line."""
        act = self.chat.key(name, char)
        if act is not None and act[0] == "send" and act[1]:
            self.send_chat(act[1], now_ms)
        return act

    def send_chat(self, text, now_ms):
        """The single-player path of message `0x91` (`FUN_0041ace5` -> local channel -> server `FUN_004f515d`): `#` = command, else the echo line.
        Every channel reaches the sender, the only player who is not a computer: say = in range of itself, allies = the diplomacy diagonal, shout = no delay (`shoutdelay` is 0
        without a `server.cfg` entry); a private line posts one copy to the sender and one to the addressee, so a line to oneself shows twice (`0x4f6d96`-`0x4f6e34`)."""
        channel, text, to = split_channel(text, {pid: p.name for pid, p in self.world.players.items()})
        if not text:
            return                                                                    # the server drops an empty text (`0x4f6c00`)
        if text.startswith("#"):
            self._command(text, now_ms)
            return
        p = self.world.players[self.player_id]
        colour = CHANNEL_COLOURS[channel] if self.messages.alternative else ("player", p.colour)     # `0x41385d`: with `MessageColors` on in a mission the channel's slot is used
        for _ in range(2 if channel == PRIVATE and to == self.player_id else 1):
            self.messages.show("%s: %s" % (p.name, text), now_ms, CHAT_MS, colour)
            self.sound(S_MESSAGE, MESSAGE_PRIORITY)     # message `0x91` posts a text line: sfx `message`, priority 0x64

    def _command(self, text, now_ms):
        """`FUN_004f3d68`: a `#` line.  The commands are prefix tests (`CString::Find == 0`); the ones that change the world go to the simulation as a `Cheat`
        command (sim/cheats.py), whose answer comes back as a `CheatReply` event (`poll`)."""
        name = self.world.players[self.player_id].name
        if self.cheat_level <= CHEAT_LEVEL:
            # `FUN_0053dd90` false: the only thing a '#' line can do is the cipher code (`FUN_00567618` == 1: the first 7 characters equal);
            # it sets the cheat byte to 0x6a and posts sub 5 (line 0xdd + name + line 0xde, 5000 ms, `message` sound); anything else is silent
            if text.startswith(CHEAT_CODE_PREFIX):
                self.cheat_level = CHEAT_ON_LEVEL
                self._cheat_line(CHEAT_ON_TEXT, name, now_ms)
        elif text.startswith((SHOW_MAP, HIDE_MAP)):
            if self.world.fog is not None:
                from engine.sim import vision
                (vision.reveal_all if text.startswith(SHOW_MAP) else vision.hide_all)(self.world)
                self._cheat_line(CHEAT_TEXT, name, now_ms)          # `0x4f4f1e` / `0x4f4f81`: `FUN_005052d2(7)`
        elif text.startswith("#victory"):
            self._open_complete()                                   # `0x4f4f8b`: window message `0x430`; no answer
        elif text.startswith("#event "):
            self._script_message(int_prefix(text[7:]), now_ms)      # `0x4f4fd8`: window message `0x433`; no answer
        else:
            self.commands.append(Cheat(self.player_id, text))

    def _cheat_line(self, line, name, now_ms):
        """Client message `0x92` sub 5 / 6 / 7 (`0x40e8f0`-`0x40ea41`): main.txt[line] + player name + main.txt[line + 1] in the message list (5000 ms) and the
        `message` sound at priority 0x64 (the exe tests the mission bit `client+0x404 & 1`, always set here)."""
        self.messages.show(" ".join((self.main_text(line).strip(), name, self.main_text(line + 1).strip())), now_ms, CHEAT_MS)
        self.sound(S_MESSAGE, MESSAGE_PRIORITY)

    def toggle_pack(self):
        """Message `0x40e` (`FUN_0041adc2` open / `FUN_0041ae4f` close): the book window stacks above an open inventory."""
        self.pack.toggle()
        self.book.inventory_open = self.pack.open
        self.sound(S_IBOOK)                     # `0x41adc2` / `0x41ae4f`
        self._release_capture()

    def toggle_book(self):
        """Message `0x40f` (`FUN_0041af4a` open / `FUN_0041b077` close)."""
        self.book.toggle()
        self.sound(S_IBOOK)
        self._release_capture()

    def _release_capture(self):
        """The tail of both messages (`0x40c2f2`, `0x40c36b`, CONFIRMED; ui-layout 5.1): with a left capture of the world open (`mgr+0x9c`) the toggle, once done, ends it
        like the button would: selection or order at the pointer, seen with the bar in its new state."""
        if self.capture_release is not None:
            self.capture_release()

    DEAD_HERO_HP = -0x28                        # `0x40cdaa`: `cmp word [hero+0x104], -0x28; jg`

    def space(self):
        """Space (`0x40cd6e`).  CONFIRMED: with the local main hero (`view+0x3f6c`) at HP <= -40 the key runs `FUN_0041ab96` instead of toggling the bars: it posts
        server message `0x4b` (player id), whose handler (`0x4f73bf`) sets `player+0xa64` that only the multiplayer respawn pass (`FUN_004f856a`, needs
        `game+0x74 != 0`) reads.  In single player that is nothing visible: the key is swallowed, the bars stay as they are."""
        hero = self.world.units.get(self.world.players[self.player_id].main_hero)
        if hero is not None and hero.hp <= self.DEAD_HERO_HP:
            return
        if not self.pack.open and not self.book.open:
            self.toggle_pack()                  # a held world press is released here, before the book opens
            self.toggle_book()
            return
        if self.pack.open:
            self.toggle_pack()
        if self.book.open:                      # asked again after the first message: its release may have cast, which closed the book
            self.toggle_book()

    # -- the pack, the carried item ----------------------------------------------------------------------------------------------------
    def sync_pack(self):
        """Per frame (`FUN_004167c2`): the pack window shows the single selected hero."""
        self.pack.set_unit(self.world, self.world.players[self.player_id].selection, self.player_id)

    def doll_slot_at(self, pos):
        """The equipment slot (0-based) whose paper-doll layer covers `pos` in the info panel's picture mode, -1 for none (`FUN_004aeabb`: the byte of the hit
        mask at `((y - P.y - 2) * 160 + x - P.x)`)."""
        u = self.pack.unit_obj(self.world)
        if u is None or self.doll_mask is None or self.shown_mode != info.MODE_PICTURE or not self.layout.info_panel.rect.contains(*pos):
            return -1
        mask = self.doll_mask(u)
        p = self.layout.info_panel.rect
        x, y = pos[0] - p.x, pos[1] - p.y - 2
        if mask is None or not (0 <= y < mask.shape[0] and 0 <= x < mask.shape[1]):
            return -1
        return int(mask[y, x]) - 1

    def item_release(self, pos, ordering=None):
        """The left release while an item is carried: over the pack window it is filed there, over the info panel it goes to the hero (worn / used / the scroll
        selected, `FUN_004aebc8`), over the open book or the command bar it returns / is dropped (`FUN_004c76bc`, `FUN_004adace`), over the map it falls at the
        hero's feet (`FUN_0040c5d1`).  Returns (handled, commands)."""
        pk = self.pack
        if pk.carried is None or self.frozen:
            return False, ()
        self.sync_pack()
        w, pid = self.world, self.player_id
        if pk.contains(pos):
            return True, pk.left_up(pos, w, pid)
        if self.book.contains(pos):
            c = pk.carried
            return True, pk.drop_in_pack(w, pid, c.index if c.kind == 2 else -1)
        if self.layout.info_panel.rect.contains(*pos):
            return True, pk.equip_carried(w, pid, ordering)
        if self.layout.bar_panel.rect.contains(*pos) or self.layout.minimap.contains(*pos):
            pk.cancel_carry()                       # the minimap's release `0x4ad506` (vtable `0x5cee10` +0x58): default cursor `0x47b8f5` + the cancel `FUN_0048ae1e`
            return True, ()
        ep = self.layout.extra_panel
        if ep is not None and ep.rect.contains(*pos):
            return True, ()                         # window 8 (vtable `0x5cef88`): +0x58 is the empty stub `0x437f10`, the item stays on the cursor (INFERRED)
        if self.layout.viewport.contains(*pos):
            u = pk.unit_obj(w)
            return True, pk.drop_on_ground(w, pid, (u.x, u.y)) if u is not None else (pk.cancel_carry(), ())[1]
        return False, ()

    def pack_mouse_move(self, pos, left, shift=False):
        """A move with the left button held: over the pack window a cell is picked up (`0x4a3a1d`), over a paper-doll layer the equipped item (`0x4af120`)."""
        if not left or self.frozen or self.pack.carried is not None:
            return False
        self.sync_pack()
        if self.pack.open and self.pack.mouse_move(pos, True, self.world, self.player_id, shift):
            return True
        slot = self.doll_slot_at(pos)
        return slot >= 0 and self.pack.pick_equipped(self.world, self.player_id, slot)

    def doll_double_click(self, pos):
        """`0x4aeabb`: the double click on an equipped item takes it off into the pack."""
        slot = self.doll_slot_at(pos)
        return self.pack.unequip(self.world, self.player_id, slot) if slot >= 0 else ()

    # -- mouse ---------------------------------------------------------------------------------------------------------------------
    def knows(self, uid, spell):
        """Whether unit `uid` has spell number `spell` in its book (the double click's cast needs it per unit)."""
        u = self.world.units.get(uid)
        return u is not None and u.hp > 0 and bool((spells_mod.known_mask(u) >> spell) & 1)

    def mouse_down(self, pos, ordering=None, cast_enabled=False, clicks=1):
        """Left press.  Returns (consumed, command); the spell book's double click returns a tuple of commands.  A modal takes every click (a dialog button
        arms, the action runs on release); otherwise the spell book (when open), the info panel's buttons and the command bar's cells."""
        self.sync_pack()
        top = self.modals.top
        if top is not None:
            if top.kind == "documents":
                top.point(pos, True)
            elif top.kind == "gold":
                top.press(pos)
            i = top.button_at(pos)
            self.pressed = (top, i) if i is not None and top.buttons[i].enabled else None
            if self.pressed is not None:
                self.sound(S_CLICK01)               # `0x4d5c41`: the generic button class, on press
            return True, None
        if self.pack.contains(pos):
            if clicks >= 2:
                return True, self.pack.double_click(pos, self.world, self.player_id, ordering)
            self.pack.left_down(pos, self.world)
            return True, None
        if self.book.contains(pos):
            if ordering is None:
                return True, None
            if clicks >= 2:
                return True, self.book.double_click(pos, ordering, self.knows)       # the double-click message replaces the second press (0x203)
            self.book.left_down(pos, ordering)
            return True, None
        if clicks >= 2 and self.pack.unit is not None:
            cmds = self.doll_double_click(pos)
            if cmds:
                return True, cmds
        if self.layout.bar_panel.rect.contains(*pos):
            return True, self.bar_press(pos, ordering, cast_enabled)
        return False, None

    def bar_press(self, pos, ordering, cast_enabled):
        """The command bar's press (`FUN_004ad8fd`, also run by a move with the left button held, `FUN_004adb35`): acts at once, never on the release.
        Nothing while an item is carried (`client+0x3f4`)."""
        if ordering is None or self.pack.carried is not None or self.frozen:
            return None
        self.bar.clicked = False
        cmd, close = self.bar.press(bar.cell_at(self.layout, pos), ordering, cast_enabled, self.book.open)
        if self.bar.clicked:
            self.sound(S_CLICK04)               # `0x40c295`: the view runs a command-bar button
        if close:
            self.book.close()
        return cmd

    def info_release(self, pos):
        """The info panel's buttons act on the left RELEASE (`FUN_004aebc8`, vtable slot 0x58; the press `FUN_004aea97` only returns 1): the release
        must be over the button, wherever the press was; there is no armed / pressed look and no cancel.  Returns True when a button took it."""
        if self.frozen or self.pack.carried is not None:
            return False
        for name in ("mode", "menu", "pack", "book"):
            if name == "mode" and self.layout.text_in_extra:
                continue                        # no mode button while window 8 shows the text
            if info_button_rect(self.layout, name).contains(*pos):
                self.sound(S_CLICK00)           # `0x4aebc8`: every info panel button, on the release
                if name == "mode":
                    self.toggle_mode()
                elif name == "menu":
                    self.open_menu()
                elif name == "book":
                    self.toggle_book()          # message 0x40f
                elif name == "pack":
                    self.toggle_pack()          # message 0x40e
                return True
        return False

    def book_mouse_move(self, pos, left, right, ordering):
        """A move with a button held over the spell book (`0x4c77a2`)."""
        if ordering is not None:
            self.book.mouse_move(pos, left, right, ordering)

    def book_right_down(self, pos, ordering):
        """Right press: True when the open spell book took it (it clears the selected slot and keeps the view's right-button handling out)."""
        return self.book.contains(pos) and ordering is not None and self.book.right_down(pos, ordering)

    def modal_move(self, pos, held):
        """A pointer move over the open modal: the documents window keeps pictures of its own (`0x4aae4e`), the amount dialog has a focus and a text field."""
        if self.modals.top is not None and self.modals.top.kind in ("documents", "gold"):
            self.modals.top.point(pos, held)

    def mouse_up(self, pos):
        """Left release over a dialog: the armed button's action when the pointer is still on it.  Returns True when a modal consumed it."""
        top = self.modals.top
        armed, self.pressed = self.pressed, None
        self.book.left_up()                      # the press that began in the spell book ends
        self.pack.left_held = False
        if top is None:
            return False
        if top.kind == "documents":
            self.apply(top.release(pos))            # acts wherever the press was (`0x4aafa7`)
            return True
        if top.kind == "gold":
            top.release()
        if armed is not None and armed[0] is top and top.button_at(pos) == armed[1]:
            self.apply(top.buttons[armed[1]].action)
        return True

    def world_state(self):
        sel = self.world.players[self.player_id].selection
        if not sel:
            return "none"
        return "foreign" if self.world.selection_is_foreign(self.player_id) else "own"

    # -- per frame -----------------------------------------------------------------------------------------------------------------
    def _story(self, n):
        """Script message `n`: the story window of the section `#event<n>` (an absent section gives the window with "Nothing to say")."""
        if self.mission_text is None:
            return
        self.show_story(story.section(self.mission_text, "event%d" % n))

    def poll(self, now_ms):
        """After a frame's sim steps: script messages (story windows, `message_action`), the mission-result dialogs, pickup lines.  Does not touch
        the sim.  Returns the number of new dialogs."""
        w, opened = self.world, 0
        keep = []
        from engine.sim.triggers import ScriptMessage
        for ev in w.events:
            if isinstance(ev, ScriptMessage):
                opened += self._script_message(ev.number, now_ms)
            elif isinstance(ev, CheatReply):
                self._cheat_line(CHEAT_FAIL_TEXT if ev.sub == 6 else CHEAT_TEXT, ev.name, now_ms)
            else:
                keep.append(ev)
        w.events[:] = keep
        dlg = campaign_mod.poll(w, self.camp) if (w.mission_complete or any(p.defeat_dialog for p in w.players.values())) else None
        if dlg is not None:
            if dlg.kind == "complete" and not self._complete_shown:
                if not self._open_complete():
                    return opened
                opened += 1
            elif dlg.kind == "defeat":
                opened += self._open_failed()
        for text, colour, ms in self.watch.poll(w, self.main):
            self.messages.show(text, now_ms, ms, colour)
        return opened

    def _script_message(self, number, now_ms):
        """Window message `0x433`: what script message `number` does (`campaign.message_action`).  Returns the number of dialogs opened."""
        opened = 0
        for act in campaign_mod.message_action(number, modal=self.frozen):
            if act[0] == "sound":
                self.sound(act[1], act[2])      # `0x485ff7` ...: sound `0xdc` on UI slot act[1] (campaign.message_action)
            elif act[0] == "text":
                self._story(int(act[1][5:]))
                opened += 1
            elif act[0] == "queue":
                self.queue.append(act[1])
            elif act[0] == "line":
                self.messages.show(self.patch_text(act[1]), now_ms, act[2])       # patch.txt, not main.txt (CONFIRMED 0x4860b0: table 0x621878)
            elif act[0] == "defeat":
                opened += self._open_failed()
        return opened

    def _open_complete(self):
        """Window message `0x430`: the mission complete dialog (also the `#victory` cheat).  Returns the number of dialogs opened."""
        self._complete_shown = True
        self._close_book_for_result()
        script = self.world.script
        if script is not None and script.scenario_vars.get(CHAPTER_VAR, 0) >= CHAPTER_END:
            self.quit = "victory"               # `0x486ddb`: chapter var (`FUN_00493da0`) >= 0x78 posts `0x41d` at once: no dialog, no sound (the jump skips `0x486f74`)
            return 0
        self.modals.push(modal.complete_dialog(self.layout, self.main_text, self.dialog_text))
        self.sound(S_COMPLETE)                  # `0x486f74`
        return 1

    def _close_book_for_result(self):
        """Messages `0x42a` (mission won, `FUN_0048aea8`) / `0x42b` (lost, `FUN_0048b885`): an open spell book is closed (`FUN_0041b077`) before the result
        dialog; the inventory window is not touched by either routine (ui-layout 11.12)."""
        if self.book.open:
            self.book.toggle()

    def _open_failed(self):
        if self._failed_shown:
            return 0
        self._failed_shown = True
        self._close_book_for_result()
        cause = self.world.players[self.player_id].death_code      # message 0xb4's cause (2 = the hero died, 3.. = the script's fail code)
        reason = story.failure_text(self.mission_text, self.main_text, cause)
        self.modals.push(modal.failed_dialog(self.layout, self.main_text, self.dialog_text, reason, self.wrap))
        self.sound(S_FAILED)                        # `0x48707e`
        return 1

    def after_step(self):
        """Story windows queued while a dialog was open (called once the stack may have emptied)."""
        if not self.frozen and self.queue:
            self.show_queued()
