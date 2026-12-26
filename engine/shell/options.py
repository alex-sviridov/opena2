"""Options (docs/engine/shell.md 5): the original's two option windows, opened from the **in-game menu** (message `0x416` -> Game Options `0x41b` / Sound Options
`0x422`; CONFIRMED `FUN_004852d8` `0x485cc4`: Game Options only while `game+0x404 == 1`, Sound Options in a mission or a running game in town (`0x485bf3`): the main
menu has no way to them, so the shell has no options screen).  `OptionsPages` is the component: one page at a time, `game` or `sound`, no screen of its own.

* Game Options (`FUN_004417fa`): every widget of the original at its dialog-relative rect (L2 added Tips, Alt. message colors, the AutoCast checks and the three radio groups); **OK applies** (and saves),
  Cancel / ESC discards (`FUN_00442e8b`);
* Sound Options (`FUN_0043cacb`): the track list (the current playlist, titles from `tunes.txt`), Play (the selected track) / Stop, the Acknowledgments check (the order and
  selection voices; stored by the Return button only) and the three volume sliders; the sliders act **live and are not reverted** by leaving (CONFIRMED), the file is written when
  the page is left; releasing the SFX slider plays the test sound `sfx[100]`.

Both windows show the shared tooltip box (`TIPS`, shell.md 5.1): the mouse manager asks the deepest widget under the pointer after 500 ms, a disabled one too; the hosts drive
`update(dt_ms)` with their frame time and `scene()` draws the box last.

Frame sizes follow `FUN_004dc4fc` (`w' = ((w - 8) / 0x60) * 0x60 + 8`, `h' = ((h - 0x68) / 0x40) * 0x40 + 0x68`, centred on the real screen).
Not built (listed in shell.md 5.3): the Random Order widget (the exe never builds it) and the volume ranges of the exe (the engine's sliders are the K11 percent scale)."""

import copy
from dataclasses import dataclass

from allods2.common import as_fs

from engine.ui.layout import Rect
from engine.ui.orders import MainText
from engine.ui.tooltip import TooltipTimer

from .events import Key, Move, Press, Release, Wheel
from .listbox import BTN, SCRLBARS, SHADOW, Focus, Fonts, SlotList, list_key, list_ops
from .scene import Button, Frame, Scene, Shade, Sprite, Text, Tooltip

UI_SOUND = 2                                    # `click`: the dialog text buttons' press (audio.md 2.4)
SLIDER_TEST = 100                               # `sfx[100]` (`0x420eb0(100)`), the slider test sample
RADIOB = "graphics/interface/radiob.256"       # frames 2 / 3 = check box off / on (`0x4d757c`)
LEFT_END, LEFT_PRESSED, RAIL, RIGHT_END, RIGHT_PRESSED, THUMB = 0, 3, 7, 8, 11, 10
BOX_OFF, BOX_ON = 2, 3
DISABLED = 3                                    # the darken level of a disabled widget, over its rect grown by 1 px (shell.md 5.1)
MUSIC_WIDGETS = ("play", "stop", "music")       # disabled without a music device or with an empty playlist (`0x43d0c3`..)
CHECK_CAPTION_DX = 30                           # `0x4d757c`: the caption at left + 6 + the width of frame 0 (24), top + 5
GAME, SOUND = "game", "sound"
GAME_SIZE, SOUND_SIZE = (584, 424), (488, 360)        # snapped (`FUN_004dc4fc`): 600x480 -> 584x424
TRACKS = (0x28, 0x50, SOUND_SIZE[0] - 0x68, 0x4C)     # the track list: 4 rows of 19 of the constructor's (0x28, 0x50)-(w' - 0x40, 0xaa); the scroll bar is right of it
RADIO_OFF, RADIO_ON = 0, 1                      # CONFIRMED `0x4d7e04` (the radio group paint): `radiob.256` frames 0 / 1 = off / on, 24x24
RADIO_ROW, RADIO_TOP = 24, 0x120                # the row pitch = the height of frame 0; the group rect (l, 0x120)-(r, 0x168) = 3 rows, its caption label is the 0x18 above it (0x108)
RADIO_CAPTION_TOP, RADIO_CAPTION_H = 0x108, 0x18
BITS = {"autocast_own": 1, "autocast_allies": 2, "autocast_neutral": 4}     # `0x62277c` bits of the "AutoCast for units" checks
MODE_BITS = (0, 0x10, 0x30)                     # the AutoCast-mode radio: Minimum / Average / Maximum (CONFIRMED OK handler `0x442e8b`: value 1 ORs 0x18, 2 ORs 0x38 onto the start value 8; init: 0x20 -> 2, else 0x10 -> 1)
NOT_BUILT = ()                                  # every Game Options widget of the original is built since L2 (shell.md 5.3)
# `dialogs.txt` line of each widget's tooltip = the last constructor argument (builders `0x4417fa`, `0x43cb0d`); the check boxes of the Game Options, its Ok / Cancel, every label and the
# list's scroll bar have none.  A radio group is one widget, so its three rows share the text.
TIPS = {"game_speed": 0x33, "formation": 0x3B, "retreat": 0x40, "autocast_mode": 0xAE,
        "return": 0x08, "acknowledgement": 0xA5, "play": 0x0D, "stop": 0x0F, "music": 0x13, "sfx": 0x14, "speech": 0x15}
LIST_TIP, NO_MUSIC_TIP = 0x0B, 0x4B             # the track list; Play / Stop / Music with an empty playlist (`0x43d0c3`..: "Music options are not available now")
SPEED_MAX = 8
PERCENT = 100


def snap(w, h):
    """The dialog constructor's size rule (`FUN_004dc4fc`)."""
    return ((w - 8) // 0x60) * 0x60 + 8, ((h - 0x68) // 0x40) * 0x40 + 0x68


@dataclass
class W:
    """One widget: `kind` button / check / slider / label; rect dialog-relative (x, y, w, h)."""
    kind: str
    rect: tuple
    text: str = ""
    key: str = ""                   # settings field (check / slider) or the action name (button)
    maximum: int = 1
    flags: int = 0


def load_texts(fs):
    """`dialogs.txt` and `patch.txt` as `MainText` (empty lines without a file system), and what the track list needs: "tunes", "fonts" and "tip_measure" (font2)."""
    if fs is None:
        return {"dialogs": MainText(), "patch": MainText(), "tunes": {}, "fonts": Fonts(None), "tip_measure": Font2(None)}
    fs = as_fs(fs)
    t = {n: MainText.load(fs, p) for n, p in (("dialogs", "main/text/dialogs.txt"), ("patch", "patch/patch.txt"))}
    return {**t, "tunes": load_tunes(fs), "fonts": Fonts(fs), "tip_measure": Font2(fs)}


class Font2:
    """The tooltip font's measure (font2, loaded at the first tooltip); 7 px per character without an install."""

    def __init__(self, fs):
        self.fs, self.font = fs, None

    def __call__(self, text):
        if self.font is None and self.fs is not None:
            from allods2.graphics import Font
            try:
                self.font = Font.load("graphics/font2/font2", self.fs)
            except Exception:                           # noqa: BLE001  no font (synthetic file systems)
                self.fs = None
        if self.font is None:
            return 7 * len(text)
        from allods2.graphics.font import font_bytes
        return self.font.measure(font_bytes(text))


def load_tunes(fs):
    """`main/text/tunes.txt` (`<file>=<title>` lines, `0x475420`): file name -> title."""
    try:
        lines = bytes(fs.read("main/text/tunes.txt")).decode("cp1251", "replace").splitlines()
    except (OSError, KeyError, ValueError):
        return {}
    return {k.strip().lower(): v.strip() for k, eq, v in (line.partition("=") for line in lines) if eq}


class OptionsPages(Focus):
    """One options window at a time over a screen of `size`; `done` is set when it closes (`result`: ok / cancel / return).  `settings` is edited in place
    (the game page through a draft); `services` supplies `sound`, `apply_settings` (live values), `save_settings`, `tracks` (the current playlist) and `music_track`.
    `pointer` = where the mouse already is when the window opens (the hover clock starts at the opening, DECISION)."""
    links = {("play", "up"): "acknowledgement", ("stop", "up"): "acknowledgement", ("acknowledgement", "down"): "play",       # `0x43d25d`-`0x43d302`, `0x43d82c`-`0x43d881`
             ("play", "down"): "return", ("stop", "down"): "return", ("return", "up"): "play", ("play", "right"): "stop", ("stop", "left"): "play",
             ("return", "right"): "speech", ("music", "down"): "sfx", ("sfx", "down"): "speech", ("sfx", "up"): "music", ("speech", "up"): "sfx"}

    def __init__(self, texts, size, settings, services, page=GAME, pointer=None):
        self.texts, self.size, self.settings, self.services = texts, size, settings, services
        self.page = page
        self.draft = copy.copy(settings) if page == GAME else None
        self.hot = self.pressed = self.dragging = None
        self.side = None                                # "left" / "right": the end region held down (the pressed end frames 3 / 11)
        self.done, self.result = False, None
        self.fonts = texts.get("fonts") or Fonts(None)
        self.acknowledgement = settings.acknowledgement         # the check's own value: Return stores it, ESC does not (`0x476`)
        self.listing = False                            # the button is held over the list: it selects under the pointer
        tunes = texts.get("tunes", {})
        paths = (services.tracks() or ()) if page == SOUND else ()
        self.tracks = SlotList(TRACKS, [tunes.get(p.rsplit("/", 1)[-1].lower(), "") for p in paths])      # row 0 is selected, not the playing track (`+0x6c` = 0)
        self.focus = "return" if page == SOUND else None        # the first child the builder adds
        self.tip_timer = TooltipTimer()
        self.pointer = pointer
        self.tip_timer.moved(pointer)

    def d(self, i):
        return self.texts["dialogs"].line(i)

    def p(self, i):
        return self.texts["patch"].line(i)

    def frame(self):
        """Screen `Rect` of the dialog (centred on the real screen)."""
        w, h = GAME_SIZE if self.page == GAME else SOUND_SIZE
        sw, sh = self.size
        return Rect((sw - w) >> 1, (sh - h) >> 1, w, h)

    def widgets(self):
        f = self.frame()
        if self.page == GAME:
            bw = f.w
            ws = [W("label", (0x28, 0x14, f.w - 0x50, 0x14), self.d(0x96), flags=2),
                  W("label", (0x28, 0x38, 0xC0, 0x18), self.d(0x32)),
                  W("slider", (0x28, 0x54, 0xC0, 0x18), "", "game_speed", SPEED_MAX),
                  W("check", (0x28, 0x78, 0xC0, 0x18), self.d(0x37), "day_night"),
                  W("check", (0x28, 0x94, 0xC0, 0x18), self.d(0x35), "smoothing"),
                  W("check", (0x28, 0xB0, 0xC0, 0x18), self.p(0x34), "shadows"),
                  W("check", (0x28, 0xCC, 0xC0, 0x18), self.p(0x35), "lighting"),
                  W("check", (0x28, 0xE8, 0xC0, 0x18), self.p(0x36), "animation"),
                  W("check", (0x118, 0x29, 0xD8, 0x18), self.d(0x39), "show_health"),
                  W("check", (0x118, 0x45, 0xD8, 0x18), self.d(0x4E), "flying_damage"),
                  W("check", (0x118, 0x61, 0xD8, 0x18), self.d(0x9C), "tips"),
                  W("check", (0x118, 0x7D, 0xD8, 0x18), self.p(0x57), "message_colours"),
                  W("label", (0x118, 0x9A, 0xD8, 0x14), self.d(0xA6)),
                  W("check", (0x118, 0xB0, 0xD8, 0x18), self.d(0xA7), "autocast_own"),
                  W("check", (0x118, 0xCC, 0xD8, 0x18), self.d(0xA8), "autocast_allies"),
                  W("check", (0x118, 0xE8, 0xD8, 0x18), self.d(0xA9), "autocast_neutral")]
            for (l, r, cap, first, key) in ((0x28, 0xD0, 0x3A, 0x3C, "formation"), (0xD0, 0x178, 0x3F, 0x41, "retreat"), (0x178, 0x220, 0xAA, 0xAB, "autocast_mode")):
                ws.append(W("label", (l, RADIO_CAPTION_TOP, r - l, RADIO_CAPTION_H), self.d(cap)))
                ws += [W("radio", (l, RADIO_TOP + RADIO_ROW * i, r - l, RADIO_ROW), self.d(first + i), key, i) for i in range(3)]
            y = 0x170
            ws += [W("button", (bw // 7, y, 2 * bw // 7, 0x18), self.d(0), "ok"),
                   W("button", (4 * bw // 7, y, 2 * bw // 7, 0x18), self.d(1), "cancel")]
            return ws
        w = f.w
        return [W("label", (0x28, 0x14, w - 0x50, 0x19), self.d(7), flags=2),
                W("label", (0x28, 0x3C, w - 0x50, 0x12), self.d(0x8F)),
                W("button", (0x28, 0x122, 0xD4, 0x18), self.d(0), "return"),
                W("check", (0x28, 0xBE, 0xD4, 0x18), self.d(0xA5), "acknowledgement"),
                W("button", (0x28, 0x100, 0x64, 0x18), self.d(0xC), "play"),
                W("button", (0x96, 0x100, 0x66, 0x18), self.d(0xE), "stop"),
                W("label", (0x102, 0xAF, w - 0x28 - 0x102, 0x0F), self.d(0x10), flags=2),
                W("slider", (0x102, 0xBE, w - 0x28 - 0x102, 0x18), "", "music", PERCENT),
                W("label", (0x102, 0xE0, w - 0x28 - 0x102, 0x0F), self.d(0x11), flags=2),
                W("slider", (0x102, 0xF0, w - 0x28 - 0x102, 0x18), "", "sfx", PERCENT),
                W("label", (0x102, 0x113, w - 0x28 - 0x102, 0x0F), self.d(0x12), flags=2),
                W("slider", (0x102, 0x122, w - 0x28 - 0x102, 0x18), "", "speech", PERCENT)]

    def screen_rect(self, w):
        f = self.frame()
        x, y, ww, hh = w.rect
        return Rect(f.x + x, f.y + y, ww, hh)

    def enabled(self, w):
        """Play, Stop and the music slider need a playlist (none = no music device); everything else is always on."""
        return self.page == GAME or w.key not in MUSIC_WIDGETS or bool(self.tracks.rows)

    def at(self, x, y):
        for w in self.widgets():
            if w.kind in ("button", "check", "slider", "radio") and self.enabled(w) and self.screen_rect(w).contains(x, y):
                return w
        return None

    def focus_children(self):
        f = self.frame()
        tx, ty, tw, th = TRACKS
        out = []
        for w in self.widgets() if self.page == SOUND else ():
            if w.key:
                out.append((w.key, (f.x + w.rect[0], f.y + w.rect[1], *w.rect[2:]), self.enabled(w)))
        return out[:2] + [("list", (f.x + tx, f.y + ty, tw, th), True)] + out[2:]

    # -- values --------------------------------------------------------------------------------------------------------------------
    def current(self):
        """The object the page edits: the draft of the game page, the live settings of the sound page."""
        return self.draft if self.page == GAME else self.settings

    def value(self, w):
        s = self.current()
        if w.key == "acknowledgement":
            return self.acknowledgement
        if w.key in BITS:
            return bool(s.autocasting & BITS[w.key])
        if w.key == "autocast_mode":
            v = 2 if s.autocasting & 0x20 else 1 if s.autocasting & 0x10 else 0
        else:
            v = getattr(s, w.key)
        return v == w.maximum if w.kind == "radio" else v

    def set_value(self, w, v):
        s = self.current()
        if w.key == "acknowledgement":
            self.acknowledgement = v
        elif w.key in BITS:
            s.autocasting = (s.autocasting & ~BITS[w.key]) | (BITS[w.key] if v else 0)
        elif w.key == "autocast_mode":
            s.autocasting = (s.autocasting & ~0x30) | MODE_BITS[v]
        else:
            setattr(s, w.key, v)
        if w.key in ("music", "sfx", "speech"):
            self.services.apply_settings(s)

    # -- slider geometry (CONFIRMED `0x4da80f`, `0x4da324`, `0x4da4a1`, `0x4dade4`) ---------------------------------------------------
    @staticmethod
    def usable(r):
        return r.w - (2 * BTN - 8) - 12

    def thumb_left(self, w):
        """The thumb's hit rect starts here and is 16 wide (`0x4da324`); the frame is drawn 1 px right of it."""
        r = self.screen_rect(w)
        return r.x - 4 + BTN + (self.usable(r) * self.value(w) // w.maximum if w.maximum else 0)

    def slider_value(self, w, x):
        """`0x4da4a1`: `max * (x - (left + 2 + 24)) / usable`, truncated toward zero, clamped to 0..max."""
        r = self.screen_rect(w)
        n = w.maximum * (x - (r.x + 2 + BTN))
        v = int(n / self.usable(r)) if self.usable(r) else 0
        return max(0, min(w.maximum, v))

    @staticmethod
    def step(w):
        """The step of a click beside the thumb (`0x4dade4`): `max / 16`, at least 1."""
        return max(1, w.maximum >> 4)

    def slider_press(self, w, x):
        """A press on a slider (`0x4dade4`): left of the thumb steps down, right of it up, on it starts the drag (the value follows the pointer)."""
        tl = self.thumb_left(w)
        if x < tl:
            self.side = "left"
            self.set_value(w, max(0, self.value(w) - self.step(w)))
        elif x >= tl + 16:
            self.side = "right"
            self.set_value(w, min(w.maximum, self.value(w) + self.step(w)))
        else:
            self.dragging = w
            self.set_value(w, self.slider_value(w, x))

    def close(self, result):
        """Close the window: the game page keeps its draft only on `ok` (the Animation -> Lighting rule applied, the file written); the sound page writes the file,
        with the Acknowledgments check only on `return`."""
        if self.page == GAME and result == "ok":
            s = self.draft
            if not s.animation:
                s.lighting = False                      # `0x442fb7`: Animation off forces Lighting off
            mode = 2 if s.autocasting & 0x20 else 1 if s.autocasting & 0x10 else 0
            s.autocasting = 8 | MODE_BITS[mode] | (s.autocasting & 7)       # `0x442e8b`: AutoCasting is rebuilt from 8 | mode | the three checks
            self.settings.__dict__.update(s.__dict__)
            self.services.save_settings(self.settings)
        elif self.page == SOUND:
            if result == "return":
                self.settings.acknowledgement = self.acknowledgement
            self.services.save_settings(self.settings)
        self.done, self.result = True, result

    # -- tooltips (`FUN_004268c4`, `FUN_004d42e8`, vtable `+0x14`) ----------------------------------------------------------------------
    def tooltip_text(self, pos):
        """The text of the widget under `pos`, "" when it has none.  No test of the enabled flag: the disabled music widgets explain themselves."""
        x, y = pos
        if self.page == SOUND:
            f, (tx, ty, tw, th) = self.frame(), TRACKS
            if Rect(f.x + tx, f.y + ty, tw, th).contains(x, y):
                return self.d(LIST_TIP)
        for w in self.widgets():
            if w.key and self.screen_rect(w).contains(x, y):
                return self.d(TIPS[w.key] if self.enabled(w) else NO_MUSIC_TIP) if w.key in TIPS else ""
        return ""

    def update(self, dt_ms):
        """The mouse manager's frame: `dt_ms` of frame time (the game itself is frozen under the window)."""
        self.tip_timer.update(dt_ms, self.pointer, self.tooltip_text, self.texts.get("tip_measure") or Font2(None), self.size)

    def tooltip_op(self):
        tip = self.tip_timer.tip
        return [Tooltip(tip.lines, tip.x, tip.y, tip.right, tip.bottom)] if tip is not None else []

    # -- events --------------------------------------------------------------------------------------------------------------------
    def event(self, ev):
        if isinstance(ev, (Move, Press, Release)):
            self.pointer = (ev.x, ev.y)
            self.tip_timer.moved(self.pointer)
        if isinstance(ev, (Press, Release, Key)):
            self.tip_timer.hide()                         # every button / key message ends in `FUN_00427ea5`; the clock runs on, so the box returns only after a move
        if isinstance(ev, Move):
            self.hot = self.at(ev.x, ev.y)
            self.focus_move(ev.x, ev.y)
            if self.dragging is not None:
                self.set_value(self.dragging, self.slider_value(self.dragging, ev.x))
            elif self.listing:
                self.press_list(ev)
        elif isinstance(ev, Press) and ev.button == 1:
            self.hot = w = self.at(ev.x, ev.y)
            self.pressed = w
            self.focus_move(ev.x, ev.y)
            self.listing = self.press_list(ev)                #  a double click only selects (`0x444` has no case in `0x43d8a4`)
            if w is not None and w.kind == "slider":
                self.slider_press(w, ev.x)
            elif w is not None and w.kind == "button":
                self.services.sound(UI_SOUND)
            elif w is not None and w.kind in ("check", "radio"):
                self.activate(w)                              # CONFIRMED `0x4d77e6` / `0x4d806b`: the left-button press toggles / selects (no release step)
        elif isinstance(ev, Release) and ev.button == 1:
            w, self.pressed = self.pressed, None
            drag, self.dragging = self.dragging, None
            self.side, self.listing = None, False
            self.hot = self.at(ev.x, ev.y)
            sfx = drag if drag is not None else (w if w is not None and w.kind == "slider" else None)
            if sfx is not None and sfx.key == "sfx":
                self.services.sound(SLIDER_TEST)          # `0x474`: the test sample at the new volume
            if w is not None and w.kind not in ("slider", "check", "radio") and self.screen_rect(w).contains(ev.x, ev.y):
                self.activate(w)
        elif isinstance(ev, Wheel) and self.page == SOUND:    # DECISION: the exe has no wheel code; as in the other lists
            self.tracks.scroll(-1 if ev.dy > 0 else 1)
        elif isinstance(ev, Key) and not ev.ctrl:
            self.key(ev)

    def press_list(self, ev):
        f = self.frame()
        row = self.tracks.row_at(ev.x - f.x, ev.y - f.y) if self.page == SOUND else None
        if row is not None:
            self.tracks.sel = row
        return row is not None

    def key(self, ev):
        name = ev.name
        if name == "escape":                                 # the common dialog's ESC = message 0x446
            self.close("cancel")
        elif name == "return":                               # Enter = the focused Play / Stop, else the default button (OK of the game page, Ok of the sound page)
            if self.page == SOUND and self.focus in ("play", "stop") and self.tracks.rows:
                self.play_stop(self.focus)
            else:
                self.close("ok" if self.page == GAME else "return")
        elif self.page == SOUND:
            slider = next((w for w in self.widgets() if w.kind == "slider" and w.key == self.focus and self.enabled(w)), None)
            if slider is not None and name in ("left", "right"):          # `0x4db76a`: one step, clamped
                self.set_value(slider, max(0, min(slider.maximum, self.value(slider) + self.step(slider) * (1 if name == "right" else -1))))
            elif self.focus != "list" or not list_key(self.tracks, name):
                self.focus_key(ev)

    def play_stop(self, key):
        """`0x477`: MusicEnabled := 1 and the selected track (a track already playing goes on); `0x478`: fade, a second press while it fades cuts it, MusicEnabled := 0."""
        self.settings.music_enabled = key == "play"
        self.services.music_track(self.tracks.sel if key == "play" else None)

    def activate(self, w):
        if w.kind == "check":
            self.set_value(w, not self.value(w))
        elif w.kind == "radio":
            self.set_value(w, w.maximum)
        elif w.key in ("ok", "cancel", "return"):
            self.close(w.key)
        elif w.key in ("play", "stop"):
            self.play_stop(w.key)

    # -- drawing -------------------------------------------------------------------------------------------------------------------
    def scene(self):
        f = self.frame()
        ops = [Frame(f.x, f.y, f.w, f.h)]
        for w in self.widgets():
            r = self.screen_rect(w)
            hot = self.hot is not None and self.hot.rect == w.rect and self.hot.kind == w.kind and self.hot.key == w.key
            if self.page == SOUND:
                hot = w.key != "" and self.focus == w.key and self.enabled(w)     # gold follows the focus, which follows the pointer
            if w.kind == "label":
                x = r.x + r.w // 2 if w.flags & 2 else r.x
                ops.append(Text(w.text, x, r.y + (3 if w.flags & 2 else 0), 1, "normal", w.flags & 2, 1))
            elif w.kind == "button":
                pressed = self.pressed is not None and self.pressed.rect == w.rect and hot
                ops.append(Button(r.x, r.y, r.w, r.h, w.text, self.enabled(w), hot, pressed))
            elif w.kind == "radio":
                on = RADIO_ON if self.value(w) else RADIO_OFF
                group_hot = self.hot is not None and self.hot.kind == "radio" and self.hot.key == w.key
                ops.append(Sprite(RADIOB, on, r.x + 5, r.y + 4, SHADOW))             # `0x4d7e04`: silhouette (+5, +4), frame (+1, 0), caption (+6 + 24, +5)
                ops.append(Sprite(RADIOB, on, r.x + 1, r.y))
                ops.append(Text(w.text, r.x + CHECK_CAPTION_DX, r.y + 5, 1, "label" if group_hot and self.value(w) else "normal", 0, 1))   # gold only on the selected row while the group has the pointer
            elif w.kind == "check":
                ops.append(Sprite(RADIOB, BOX_ON if self.value(w) else BOX_OFF, r.x + 5, r.y + 4, SHADOW))
                ops.append(Sprite(RADIOB, BOX_ON if self.value(w) else BOX_OFF, r.x + 1, r.y))
                ops.append(Text(w.text, r.x + CHECK_CAPTION_DX, r.y + 5, 1, "label" if hot else "normal", 0, 1))
            elif w.kind == "slider":
                held = self.pressed is not None and self.pressed.rect == w.rect
                left = LEFT_PRESSED if held and self.side == "left" else LEFT_END
                right = RIGHT_PRESSED if held and self.side == "right" else RIGHT_END
                ops += [Sprite(SCRLBARS, left, r.x + 4, r.y + 4, SHADOW), Sprite(SCRLBARS, left, r.x, r.y)]
                for k in range(1, r.w // BTN):
                    ops += [Sprite(SCRLBARS, RAIL, r.x + k * BTN + 4, r.y + 4, SHADOW), Sprite(SCRLBARS, RAIL, r.x + k * BTN, r.y)]
                tl = self.thumb_left(w)
                ops += [Sprite(SCRLBARS, THUMB, tl + 5, r.y + 4, SHADOW), Sprite(SCRLBARS, right, r.right - BTN + 4, r.y + 4, SHADOW),
                        Sprite(SCRLBARS, right, r.right - BTN, r.y), Sprite(SCRLBARS, THUMB, tl + 1, r.y)]
                if not self.enabled(w):
                    ops.append(Shade(r.x - 1, r.y - 1, r.w + 2, r.h + 2, DISABLED))
        if self.page == SOUND:
            ops += list_ops(self.tracks, self.fonts, f.x + TRACKS[0], f.y + TRACKS[1], *TRACKS[2:], self.focus == "list")
        return Scene(ops + self.tooltip_op(), cursor=True)
