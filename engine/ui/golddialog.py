"""The amount dialog of the backpack's money cell (class `FUN_00440da0`, vtable `0x5cc170`; docs/engine/ui-layout.md 11.13): how much gold the hero drops.  The state only; the
backend draws it (`Panels.draw_gold`).  `GameUi` imports this module when it is first needed, because `engine.shell` (the edit field, the focus rules) imports `engine.ui`."""

import re

from engine.saveslots import ENCODING
from engine.shell.editfield import KEYS as EDIT_KEYS, EditField
from engine.shell.saveload import EDIT_MAX, Focus

from .layout import Rect
from .modal import CLOSE, NOOP, DButton

LEFT, BOTTOM_DY, WIDTH, HEIGHT = 0x64, 0xC8, 0x128, 0xA8       # `0x440da0`: at (0x64, screen height - 0xc8)
EDIT = (0x1E, 0x41, 0x10A - 0x1E, 0x55 - 0x41)
LABELS = ((0x30, (0x14, 0x14, 0x100, 0x14)), (0x31, (0x14, 0x28, 0x100, 0x14)))        # dialogs.txt "How much gold do" / "you want to drop ?", centred
OK_RECT, CANCEL_RECT = (0x44, HEIGHT - 0x32, 0x46, 0x14), (0x9E, HEIGHT - 0x32, 0x46, 0x14)
D_OK, D_CANCEL = 0, 1
TIPS = (0x2E, 0x2F)             # dialogs.txt "Drop money", "Cancel drop"
OK = ("gold",)


def parse_amount(text, gold):
    """`0x4411a2`: `sscanf("%f")`, below 0 -> 0, above the gold -> all of it, cut to a whole number.  A text without a number counts as 0 (DECISION: the exe keeps an
    uninitialised value)."""
    m = re.match(r"\s*[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?", text)
    return int(min(max(float(m.group()), 0.0), gold)) if m else 0


def _at(frame, r):
    return Rect(frame.x + r[0], frame.y + r[1], r[2], r[3])


class GoldDialog(Focus):
    """One object per game, as in the exe (built once at `0x483eea`): caret and selection of the field survive a close."""
    kind = "gold"

    def __init__(self, screen, dialogs, measure):
        self.frame = Rect(LEFT, screen[1] - BOTTOM_DY, WIDTH, HEIGHT)
        self.edit_rect = _at(self.frame, EDIT)
        self.labels = tuple((dialogs(i), _at(self.frame, r)) for i, r in LABELS)
        self.buttons = (DButton(_at(self.frame, OK_RECT), dialogs(D_OK), True, OK), DButton(_at(self.frame, CANCEL_RECT), dialogs(D_CANCEL), True, CLOSE))
        self.tips = tuple(dialogs(i) for i in TIPS)
        self.edit = EditField(measure, EDIT[2], EDIT_MAX, ENCODING)
        self.dragging = False
        self.show()

    def show(self):
        """`0x441157`: the text becomes "0" and the first child, the field, has the focus."""
        self.edit.text = "0"
        self.focus, self.dragging = "edit", False

    def focus_children(self):
        rects = (("edit", self.edit_rect),) + tuple((i, b.rect) for i, b in enumerate(self.buttons))
        return [(c, (r.x, r.y, r.w, r.h), True) for c, r in rects]

    def button_at(self, pos):
        return next((i for i, b in enumerate(self.buttons) if b.rect.contains(*pos)), None)

    def tip_at(self, pos):
        i = self.button_at(pos)
        return "" if i is None else self.tips[i]

    def press(self, pos):
        self.focus_move(*pos)
        if self.edit_rect.contains(*pos):
            self.dragging = True
            self.edit.press(pos[0] - self.edit_rect.x)

    def point(self, pos, held):
        self.focus_move(*pos)
        if held and self.dragging:
            self.edit.drag(pos[0] - self.edit_rect.x)

    def release(self):
        self.dragging = False

    def key(self, name, char="", shift=False):
        """`0x4410f0`: Enter is Ok wherever the focus is, ESC is Cancel; the field takes any character (no digit filter)."""
        if name == "return":
            return OK
        if name == "escape":
            return CLOSE
        if name == "tab":
            self.shift_focus(shift)
        elif self.focus == "edit":
            if name in EDIT_KEYS:
                self.edit.key(name, shift)
            elif char and char.isprintable():
                self.edit.type(char)
        return NOOP

    def shift_focus(self, back):
        order = [c for c, _, _ in self.focus_children()]
        self.focus = order[(order.index(self.focus) + (-1 if back else 1)) % len(order)]

    def amount(self, gold):
        return parse_amount(self.edit.text, gold)
