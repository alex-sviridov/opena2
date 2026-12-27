"""The Save / Load / Delete windows (docs/engine/save-ui.md; L10d).  Components over a screen (the town scene's menu, the main menu's `load` screen), not screens of their own.

* `SaveDialog` = `FUN_0043ebf6` (class `0x5cbe50`, build slot `FUN_0043ece0`, message handler `0x43f8da`): caption "Save Game", the edit field for the description, the label "Saved Games",
  the list (row 0 = the new file, empty), Ok / Delete / Cancel.  Selecting a row copies its description into the field; Ok is disabled while the field is empty; Ok saves to the
  selected row's file (the typed text equal to a listed description selects that row: `saveslots.choose_target`); Delete asks a Yes / No window and removes the file.
* `LoadDialog` = `FUN_0043deaf` (class `0x5cbdc8`, build slot `0x43df48`, handler `0x43e7f0`): caption "Load Saved Game", the label "Load Game", the list (newest first, the two
  auto-saves included), Ok / Delete / Cancel; Ok and Delete are disabled while the list is empty.
* `Notice` / `Confirm` = the text window family `FUN_00444243` (case 4: Yes / No `main 0x4b / 0x4c`, results `0x447` / `0x448`; one Ok button for a notice), geometry `widgets.text_window`.

Every window is 488x360 (500x420 snapped, `FUN_004dc4fc`) centred on the screen; the rects are relative to its top-left (CONFIRMED from the build slots, listed in save-ui.md).  The list,
the edit field and the scroll bar are drawn on the dialog's own texture, without a background (save-ui 6)."""

import struct
import time

from engine import saveslots as SS
from engine.ui import widgets as W

from .editfield import KEYS as EDIT_KEYS, EditField
from .events import Key, Move, Press, Release, Wheel
from .listbox import FONT, LISTED, ROW, ROW_DARK, ROW_LIGHT, Focus, Fonts, SlotList, in_rect, list_key, list_ops
from .options import UI_SOUND, load_texts
from .scene import Button, Fill, Frame, Image, Scene, Shade, Text
from .tips import Tips

SIZE = (488, 360)                           # the snapped size of the constructor rect (100, 0x1e, 600, 0x1c2)
LEFT = 0x28                                 # every child starts here and ends `0x28` from the right edge (list `0x40`: the scroll bar takes the rest)
CARET_RGB = (255, 255, 255)
DOUBLE_MS, DOUBLE_PX = 500, 2               # the double-click defaults of Windows: 500 ms, a 4x4 box
EDIT_MAX = 0xFF                             # a guard: the description buffer is 256 bytes (`0x43f8da`); the exe's own limit is the field's width (`editfield`)
SELECTION_SHADE = 12                        # the selected text of the edit field (`0x4d61a9`)

FALLBACK = {("d", 0): "Ok", ("d", 1): "Cancel", ("d", 0x9D): "Delete", ("d", 0x1D): "Save Game", ("d", 0x90): "Saved Games", ("d", 0x97): "Load Saved Game", ("d", 0x18): "Load Game",
            ("d", 0x1A): "Confirm selection", ("d", 0x1B): "Cancel", ("d", 0x1E): "Enter a name for the saved game", ("d", 0x20): "Confirm selection", ("d", 0x21): "Cancel",
            ("d", 0x9E): "Delete selected#saved game",
            ("m", 0x4B): "Yes", ("m", 0x4C): "No", ("p", 0x32): "Are you sure you want to delete game '", ("p", 0x33): "' ?",
            ("p", 0x37): "Restart last mission", ("p", 0x5F): "Abort mission and return to town"}
NOT_SUPPORTED = "Loading a saved mission is not supported yet."          # only a `Shell` without a `mission_codec` (L10e-B sets it)


class Texts:
    """`dialogs.txt` ("d"), `main.txt` ("m") and `patch.txt` ("p") lines with the exe's English text as the fallback (no install)."""

    def __init__(self, fs):
        from engine.ui.orders import MainText
        t = load_texts(fs)
        self.t = {"d": t["dialogs"], "p": t["patch"], "m": MainText.load(fs) if fs is not None else MainText()}
        self.tip_measure = t["tip_measure"]

    def __call__(self, table, i):
        return self.t[table].line(i) or FALLBACK.get((table, i), "")


def frame_origin(size):
    return (size[0] - SIZE[0]) >> 1, (size[1] - SIZE[1]) >> 1


class TextBox:
    """The text window family on the screen: `kind` "notice" (one Ok, `0x445`) or "confirm" (Yes / No: result `0x447` / `0x448`).  `event` returns True (Yes / Ok), False (No / ESC) or None."""

    def __init__(self, texts, fonts, size, message, kind):
        self.message, self.kind, self.fonts, self.texts = message, kind, fonts, texts
        raw = (316, 494) if kind == "confirm" else (576, 384)           # the delete confirmation's constructor rect (0x40, 100, 0x17c, 0x252); the pause window's for a notice
        n = 2 if kind == "confirm" else 1
        self.geo = W.text_window(raw, lambda w: len(fonts.wrap(message, w)), False, n)
        self.x, self.y = (size[0] - self.geo.w) >> 1, (size[1] - self.geo.h) >> 1
        self.labels = [texts("m", 0x4B), texts("m", 0x4C)] if kind == "confirm" else [texts("d", 0)]
        self.hot = self.pressed = None

    def rects(self):
        return [(self.x + r[0], self.y + r[1], r[2], r[3]) for r in self.geo.buttons]

    def _at(self, x, y):
        for i, r in enumerate(self.rects()):
            if in_rect(r, x, y):
                return i
        return None

    def event(self, ev):
        if isinstance(ev, Move):
            self.hot = self._at(ev.x, ev.y)
        elif isinstance(ev, Press) and ev.button == 1:
            self.hot = self.pressed = self._at(ev.x, ev.y)
        elif isinstance(ev, Release) and ev.button == 1:
            hit, down, self.pressed = self._at(ev.x, ev.y), self.pressed, None
            self.hot = hit
            if hit is not None and hit == down:
                return hit == 0
        elif isinstance(ev, Key) and not ev.ctrl:
            if ev.name == "escape":
                return False                                  # `FUN_004dc595`: ESC = message `0x446`
            if ev.name == "return":
                return True if self.kind == "notice" else None    # Enter acts on the focused button only (`FUN_004d5f0f`); the first button has the initial focus (shell.md)
        return None

    def ops(self):
        g = self.geo
        ops = [Frame(self.x, self.y, g.w, g.h)]
        tx, ty, tw, _ = g.text
        for n, line in enumerate(self.fonts.wrap(self.message, tw)):
            ops.append(Text(line, self.x + tx, self.y + ty + W.FONT1_PITCH * n, FONT, LISTED, 0, 1))
        for i, (r, label) in enumerate(zip(self.rects(), self.labels)):
            ops.append(Button(*r, label, True, self.hot == i, self.pressed == i))
        return ops


def edit_ops(edit, fonts, x, y, w, h, focused):
    """The edit field (`0x4d61a9`): a box, the selection darkened, the text on the middle line, the caret (focused, in the blink-on phase) a white bar 2 px wide."""
    shown = fonts.fit(edit.text, w - 8)
    ops = [Fill(x + 1, y, w - 1, 1, ROW_DARK), Fill(x, y + 1, 1, h - 1, ROW_DARK), Fill(x + w, y + 1, 1, h - 1, ROW_LIGHT), Fill(x + 1, y + h, w - 1, 1, ROW_LIGHT)]
    if edit.hi != edit.lo:
        a, b = fonts.measure(shown[:edit.lo]), fonts.measure(shown[:max(0, edit.hi)])
        if b > a:
            ops.append(Shade(x + 4 + a, y + 2, b - a, h - 4, SELECTION_SHADE))
    ops.append(Text(shown, x + 4, y + h // 2, FONT, "normal", 8, 1))
    if focused and edit.blink_on:
        ops.append(Fill(x + 4 + fonts.measure(shown[:edit.caret]), y + 2, 2, h - 4, CARET_RGB))
    return ops


class SlotDialog(Tips, Focus):
    """What the two dialogs share: geometry, the list, the buttons (Ok / Delete / Cancel at 3W/20..7W/20, 8W/20..12W/20, 13W/20..17W/20), the nested Yes / No window.  Subclasses give
    `rows()`, `select`, `ok()`, `delete_text()` and the draw of their header, and `TIPS` = the `dialogs.txt` lines of the button tooltips."""

    def __init__(self, shell, slots, hidden):
        self.shell, self.slots_dir, self.hidden = shell, slots, hidden
        self.texts, self.fonts = Texts(shell.fs), Fonts(shell.fs)
        self.fx, self.fy = frame_origin(shell.size)
        self.slots = []
        self.box = None                                   # the open Yes / No / notice window
        self.confirm_file = None
        self.hot = self.pressed = None
        self.dragging = False
        self.clock, self.last_press = 0, None             # (time, x, y) of the last press on the list: the double click
        self.list = SlotList(self.list_rect())
        self.refresh()
        self.focus = self.focus_children()[0][0]
        self.tips_open(shell.size, self.texts.tip_measure, getattr(shell, "mouse", None), getattr(shell, "held", ()))

    # -- geometry (relative to the dialog) ------------------------------------------------------------------------------------------------
    list_y, list_h, button_y = 0, 0, 0
    button_order = (0, 1, 2)
    links = {(0, "right"): 2, (0, "left"): 1, (1, "right"): 0, (2, "left"): 0, (0, "up"): "list", (2, "up"): "list"}       # `0x43e786`.., `0x43f865`..: Delete has no Up

    def list_rect(self):
        return (LEFT, self.list_y, SIZE[0] - 0x68, self.list_h)

    def button_rects(self):
        w = SIZE[0]
        return [(3 * w // 20, self.button_y, 7 * w // 20 - 3 * w // 20, 24), (8 * w // 20, self.button_y, 12 * w // 20 - 8 * w // 20, 24),
                (13 * w // 20, self.button_y, 17 * w // 20 - 13 * w // 20, 24)]

    def abs(self, r):
        return (self.fx + r[0], self.fy + r[1], r[2], r[3])

    def focus_children(self):
        flags = self.enabled()
        return [("list", self.abs(self.list.rect), True)] + [(i, self.abs(self.button_rects()[i]), flags[i]) for i in self.button_order]

    # -- model ------------------------------------------------------------------------------------------------------------------------
    def refresh(self, sel=None):
        self.slots = self.slots_dir.scan(include_hidden=not self.hidden) if self.slots_dir is not None else []
        self.list.set_rows(self.rows(), sel)

    def rows(self):
        return [s.description for s in self.slots]        # the rows hold the description only (`0x43e21b`, `0x43f0a8`); the date is in the row's tooltip

    first = 0                                             # the list row of the first file

    # -- tooltips (save-ui.md 2; slot 5 of the buttons `0x4d43b5`: a disabled button answers too) --------------------------------------------
    TIPS = ()

    def tooltip_text(self, pos):
        """The text under the screen point `pos`; a row of the list shows its file with the date (`0x43de1b`), labels, the scroll bar and the nested Yes / No window have none."""
        if self.box is not None:
            return ""
        b = self._button_at(*pos)
        if b is not None:
            return self.texts("d", self.TIPS[b])
        row = self.list.tip_row(pos[0] - self.fx, pos[1] - self.fy)
        return SS.entry_text(self.slots[row - self.first]) if row is not None and row >= self.first else ""

    def enabled(self):
        """(Ok, Delete, Cancel) enable flags."""
        raise NotImplementedError

    def delete_file(self):
        """The slot the Delete button acts on (None = nothing)."""
        raise NotImplementedError

    def ok(self):
        raise NotImplementedError

    def selected(self, i):
        self.list.sel = i
        self.list.show()

    def start_delete(self):
        s = self.delete_file()
        if s is None:
            return
        msg = self.texts("p", 0x32) + s.description + self.texts("p", 0x33)
        self.confirm_file = s.name
        self.box = TextBox(self.texts, self.fonts, self.shell.size, msg, "confirm")

    def finish_delete(self):
        name, self.confirm_file = self.confirm_file, None
        if name is not None:
            try:
                self.slots_dir.delete(name)
            except OSError as e:
                self.box = TextBox(self.texts, self.fonts, self.shell.size, "%s: %s" % (name, e.strerror or e), "notice")
        self.refresh(self.list.sel)
        self.after_delete()

    def after_delete(self):
        pass

    def notice(self, text):
        self.box = TextBox(self.texts, self.fonts, self.shell.size, text, "notice")

    # -- input --------------------------------------------------------------------------------------------------------------------------
    def _button_at(self, x, y):
        for i, r in enumerate(self.button_rects()):
            if in_rect(self.abs(r), x, y):
                return i
        return None

    def _double(self, ev):
        """Whether this press on the list is the second of a double click."""
        last, now = self.last_press, (self.clock, ev.x, ev.y)
        hit = last is not None and now[0] - last[0] <= DOUBLE_MS and abs(ev.x - last[1]) <= DOUBLE_PX and abs(ev.y - last[2]) <= DOUBLE_PX
        self.last_press = None if hit else now
        return hit

    def _act(self, i):
        ok, delete, cancel = self.enabled()
        if i == 0 and ok:
            return self.ok()
        if i == 1 and delete:
            self.start_delete()
        elif i == 2:
            return ("close",)
        return None

    def event(self, ev):
        """None, or ("close",) / ("save", file, description) / ("load", file)."""
        self.tips_event(ev)
        if self.box is not None:
            r = self.box.event(ev)
            if r is None:
                return None
            kind, self.box = self.box.kind, None
            if kind == "confirm" and r:
                self.finish_delete()
            return None
        if isinstance(ev, Move):
            self.hot = self._button_at(ev.x, ev.y)
            self.focus_move(ev.x, ev.y)
            if self.dragging:
                self._press_list(ev)
        elif isinstance(ev, Press) and ev.button == 1:
            self.hot = self.pressed = self._button_at(ev.x, ev.y)
            self.focus_move(ev.x, ev.y)
            if self.pressed is not None and self.enabled()[self.pressed]:
                self.shell.play(UI_SOUND)
            self.dragging = self.pressed is None                    # with the button held the list selects under the pointer (`0x4d8f89`)
            if in_rect(self.abs(self.list.rect), ev.x, ev.y) and self._double(ev):
                return self._act(0)                               # `0x4d8f50` posts `0x444`
            self._press_list(ev)
        elif isinstance(ev, Release) and ev.button == 1:
            hit, down, self.pressed = self._button_at(ev.x, ev.y), self.pressed, None
            self.hot, self.dragging = hit, False
            if hit is not None and hit == down:
                return self._act(hit)
        elif isinstance(ev, Wheel):
            self.list.scroll(-1 if ev.dy > 0 else 1)
        elif isinstance(ev, Key) and not ev.ctrl:
            if ev.name == "escape":
                return ("close",)                              # message `0x446`
            if ev.name == "return":
                return self._act(self.focus if isinstance(self.focus, int) and self.enabled()[self.focus] else 0)     # a focused enabled button acts (`0x4d5f0f`); else `0x444` = the same case as Ok (`0x43f8da`)
            self.key(ev)
        return None

    def _press_list(self, ev):
        row = self.list.row_at(ev.x - self.fx, ev.y - self.fy)
        if row is not None:
            self.select(row)

    def key(self, ev):
        if self.focus == "list" and list_key(self.list, ev.name):
            if self.list.rows:
                self.select(self.list.sel)
        else:
            self.focus_key(ev)

    def select(self, i):
        self.selected(i)

    def update(self, dt_ms):
        self.clock += dt_ms
        self.tips_update(dt_ms)

    # -- drawing ------------------------------------------------------------------------------------------------------------------------
    def head_ops(self):
        return []

    def ops(self):
        ox, oy = self.fx, self.fy
        ops = [Frame(ox, oy, *SIZE)]
        ops += self.head_ops()
        ops += list_ops(self.list, self.fonts, *self.abs(self.list.rect), self.focus == "list")
        flags = self.enabled()
        for i, (r, label) in enumerate(zip(self.button_rects(), (self.texts("d", 0), self.texts("d", 0x9D), self.texts("d", 1)))):
            ops.append(Button(*self.abs(r), label, flags[i], i in (self.hot, self.focus) and flags[i], self.pressed == i and flags[i]))
        if self.box is not None:
            ops += self.box.ops()
        return ops + self.tooltip_op()

    def scene_ops(self):
        return self.ops()


class SaveDialog(SlotDialog):
    list_y, list_h, button_y = 0x80, 0x90, 0x110 + 0x18

    first = 1
    TIPS, EDIT_TIP = (0x20, 0x9E, 0x21), 0x1E          # build slot `0x43ece0`

    links = {**SlotDialog.links, ("edit", "down"): "list"}

    def __init__(self, shell, slots):
        self.edit = EditField(lambda t: self.fonts.measure(t), SIZE[0] - 0x50, EDIT_MAX, SS.ENCODING)
        super().__init__(shell, slots, hidden=True)

    @property
    def text(self):
        return self.edit.text

    def update(self, dt_ms):
        super().update(dt_ms)
        self.edit.update(dt_ms)

    def edit_rect(self):
        return self.abs((LEFT, 0x44, SIZE[0] - 0x50, 0x18))

    def focus_children(self):
        return [("edit", self.edit_rect(), True)] + super().focus_children()

    def rows(self):
        return [""] + super().rows()                      # row 0 = the new file (`Add(&DAT_0061b1fc)`: the empty entry, no tooltip)

    def tooltip_text(self, pos):
        if self.box is None and in_rect(self.edit_rect(), *pos):
            return self.texts("d", self.EDIT_TIP)
        return super().tooltip_text(pos)

    def enabled(self):
        return bool(self.text), len(self.slots) > 0 and self.list.sel > 0, True

    def delete_file(self):
        return self.slots[self.list.sel - 1] if self.list.sel > 0 else None          # `0x43f8da`: `if (sel != 0)` (row 0 cannot be deleted)

    def selected(self, i):
        """`0x46e` (list selection): the description of the row goes into the field (row 0 clears it)."""
        super().selected(i)
        self.edit.text = self.slots[i - 1].description if i > 0 else ""        # the caret stays where it is (`0x44ed80`)

    def after_delete(self):
        self.selected(self.list.sel)                      # the exe re-sends the selection message for the new selected row (`0x46e`)

    def target(self):
        return SS.choose_target(self.text, self.list.sel, self.slots)

    def ok(self):
        t = self.target()
        if t is None:
            return None
        row, name, description = t
        self.list.sel = row
        return ("save", name, description)

    def event(self, ev):
        if self.box is None and isinstance(ev, (Move, Press)) and in_rect(self.edit_rect(), ev.x, ev.y):
            x = ev.x - self.edit_rect()[0]
            if isinstance(ev, Press) and ev.button == 1:
                self.edit.press(x)
            elif isinstance(ev, Move) and self.dragging:
                self.edit.drag(x)
            else:
                self.edit.touch()
        return super().event(ev)

    def key(self, ev):
        """A letter or a digit takes the focus for the field, every other key and character needs it there (`0x4d70f0`, `0x4d6b73`)."""
        if ev.char.isalnum():
            self.focus = "edit"
        if self.focus == "edit" and ev.char and ev.name not in EDIT_KEYS:
            self.edit.type(ev.char)
        elif self.focus != "edit" or not self.edit.key(ev.name, ev.shift):
            super().key(ev)

    def head_ops(self):
        w = SIZE[0]
        ox, oy = self.fx, self.fy
        ops = [Text(self.texts("d", 0x1D), ox + w // 2, oy + 0x20 + 3, FONT, "normal", 2, 1)]
        ops += edit_ops(self.edit, self.fonts, *self.edit_rect(), self.focus == "edit")
        ops.append(Text(self.texts("d", 0x90), ox + LEFT, oy + 0x68 + 3, FONT, "normal", 0, 1))
        return ops


class LoadDialog(SlotDialog):
    list_y, list_h, button_y = 0x5C, 0xC0, 0x11C + 0x18
    TIPS = (0x1A, 0x9E, 0x1B)                             # build slot `0x43df48`

    def __init__(self, shell, slots):
        super().__init__(shell, slots, hidden=False)

    def enabled(self):
        has = bool(self.slots)
        return has, has, True                              # `0x43df48`: Ok and Delete off when the list is empty

    def delete_file(self):
        return self.slots[self.list.sel] if self.slots else None

    def ok(self):
        """`0x444` / `0x479`: a selection below 0 closes as a cancel; else the file of the selected row."""
        if not self.slots:
            return ("close",)
        return ("load", self.slots[self.list.sel].name)

    def head_ops(self):
        w = SIZE[0]
        ox, oy = self.fx, self.fy
        return [Text(self.texts("d", 0x97), ox + w // 2, oy + 0x20 + 3, FONT, "normal", 2, 1), Text(self.texts("d", 0x18), ox + LEFT, oy + 0x44 + 3, FONT, "normal", 0, 1)]


# -- the main menu's LOAD screen ---------------------------------------------------------------------------------------------------------------------------------------------------

REFUSED = (Exception,)                  # a damaged file may fail anywhere inside the typed readers / the world rebuild: every failure is a notice, never a crash


def refusal(e):
    """The notice text of a load failure: the reader's own message ("Invalid save file", "Outdated save file", the multiplayer text), else "Invalid save file (detail)"."""
    from engine import savegame
    text = str(e) or type(e).__name__
    if not isinstance(e, savegame.S.MultiplayerSave) and not text.startswith(("Invalid save file", "Outdated save file")):
        text = "Invalid save file (%s)" % text[:160]
    return text


def load_file(shell, name):
    """Load a slot into the shell (the exe's `0x419` -> `FUN_0048db37`).  Returns `("ok", screen)` (the screen the shell goes to) or `("error", text)` for a notice: an unreadable / refused
    file (the reader's own messages: "Invalid save file", "Outdated save file", multiplayer saves), a damaged one (any failure of the readers, no matter its kind), a mission-kind file
    without a `MissionSaveCodec`.  **Nothing of the shell changes unless the load succeeded**, so a refused file leaves the running game / the dialog as it was (DECISION: the exe goes to the
    main menu, `FUN_0040d480` failing posts `0x421`; the engine parses before it replaces anything, so staying is safe: save-ui 3)."""
    from engine import savegame
    try:
        save = savegame.S.parse_save(shell.slots.read(name))
        mission = savegame.kind(save) == "mission"
        if mission:
            codec = shell.mission_codec
            if codec is None:
                return "error", NOT_SUPPORTED
            params = codec.load(save, install=shell.fs)
        else:
            game = savegame.from_save(save, install=shell.fs, seed=time.time_ns() & 0xFFFFFFFF, resume_location=True)
        return "ok", (shell.resume_mission(params) if mission else shell.resume(game))
    except RecursionError:
        return "error", "Invalid save file (nested too deeply)"
    except MemoryError:
        return "error", "Invalid save file (too large)"
    except REFUSED as e:
        return "error", refusal(e)


from .screen import Screen  # noqa: E402


class LoadGame(Screen):
    """The main menu's LOAD button (message `0x418` with no game running): the main menu picture under the Load window; Cancel goes back to the menu (`0x421`), Ok loads."""
    name = "load"
    music = None

    def __init__(self, shell):
        super().__init__(shell)
        self.dialog = None

    def enter(self, **params):
        self.dialog = LoadDialog(self.shell, self.shell.slots)

    def exit(self):
        self.dialog = None

    def event(self, ev):
        d = self.dialog
        if d is None:
            return "menu"
        out = d.event(ev)
        if out is None:
            return None
        if out[0] == "close":
            return "menu"
        status, res = load_file(self.shell, out[1])
        if status == "error":
            d.notice(res)
            return None
        return res

    def update(self, dt_ms):
        if self.dialog is None:
            return "menu"
        self.dialog.update(dt_ms)
        return None

    def scene(self):
        from .mainmenu import DIR
        ox, oy = self.origin
        ops = [Image(DIR + "menu_.bmp", ox, oy)]
        if self.dialog is not None:
            ops += self.dialog.ops()
        return Scene(ops)
