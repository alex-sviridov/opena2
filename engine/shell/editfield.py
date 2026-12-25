"""The one-line edit field of the dialogs (class `0x4d601b`, vtable `0x5cfed0`; docs/engine/save-ui.md 6): text, caret and selection, no drawing.

The selection is `lo`..`hi` (none when equal); the caret is a third, separate index.  QUIRKS kept: setting the text (`0x44ed80`) leaves caret and selection where they are, so they may lie
past the end of a shorter text; Backspace ignores the selection; a press in an empty field puts the caret at 1;
a drag that jumps over the anchor in one move moves only the end on that side."""

KEYS = ("backspace", "delete", "left", "right", "home", "end")
BLINK_MS = 500


class EditField:
    def __init__(self, measure, width, max_bytes, encoding):
        self.measure, self.width, self.max_bytes, self.encoding = measure, width, max_bytes, encoding
        self.text = ""
        self.lo = self.hi = self.caret = 0
        self.blink_ms, self.blink_on = 0, True

    # -- the blink ------------------------------------------------------------------------------------------------------------------
    def update(self, dt_ms):
        """`0x4d71af`: the phase flips when more than 500 ms have passed since the last input or flip."""
        self.blink_ms += dt_ms
        if self.blink_ms > BLINK_MS:
            self.blink_ms, self.blink_on = 0, not self.blink_on

    def touch(self):
        """Input restarts the interval but not the phase (`+0x78`)."""
        self.blink_ms = 0

    def _show(self):
        self.blink_ms, self.blink_on = 0, True              # `0x4d7237`

    # -- keys ------------------------------------------------------------------------------------------------------------------------
    def _drop_selection(self):
        """`0x4d67ed`: the selected text goes, the caret stands at its place."""
        self.text = self.text[:self.lo] + self.text[self.hi:]
        self.hi = self.caret = self.lo

    def type(self, ch):
        """`0x4d667a`: the character replaces the selection; it is refused when the new text would not fit the field."""
        if self.hi > self.lo:
            self._drop_selection()
        new = self.text[:self.caret] + ch + self.text[self.caret:]
        if self.measure(new) + 8 < self.width and len(new.encode(self.encoding, "replace")) <= self.max_bytes:
            self.text = new
            self.caret += 1
        self._show()

    def key(self, name, shift=False):
        """`0x4d6b73`: True when the field used the key; an unused one (Left at the start, ...) goes on to the dialog."""
        self.touch()
        if name == "backspace":
            if self.caret == 0:
                return False
            self.caret -= 1
            self.text = self.text[:self.caret] + self.text[self.caret + 1:]
        elif name == "delete":
            if self.hi > self.lo:
                self._drop_selection()
            else:
                self.text = self.text[:self.caret] + self.text[self.caret + 1:]
        elif name in ("left", "home"):
            if self.caret == 0:
                return False
            (self._left if name == "left" else self._home)(shift)
        elif name in ("right", "end"):
            if self.caret >= len(self.text):
                return False
            (self._right if name == "right" else self._end)(shift)
        else:
            return False
        self._show()
        return True

    # The caret moves; without Shift the selection ends, with Shift the end of the selection where the caret stood goes along.
    def _left(self, shift):
        old, self.caret = self.caret, self.caret - 1
        if not shift:
            self.hi = self.lo
        elif self.lo == self.hi:
            self.lo, self.hi = old - 1, old
        elif old == self.lo:
            self.lo -= 1
        else:
            self.hi -= 1

    def _right(self, shift):
        old, self.caret = self.caret, self.caret + 1
        if not shift:
            self.hi = self.lo
        elif self.lo == self.hi:
            self.lo, self.hi = old, old + 1
        elif old == self.hi:
            self.hi += 1
        else:
            self.lo += 1

    def _home(self, shift):
        old, self.caret = self.caret, 0
        if not shift:
            self.hi = self.lo
            return
        if self.lo == self.hi:
            self.hi = old
        elif self.lo < old:
            self.hi = self.lo
        self.lo = 0

    def _end(self, shift):
        old, self.caret = self.caret, len(self.text)
        if not shift:
            self.hi = self.lo
            return
        if self.lo == self.hi:
            self.lo = old
        elif old < self.hi:
            self.lo = self.hi
        self.hi = self.caret

    # -- mouse (`x` relative to the field) --------------------------------------------------------------------------------------------
    def index_at(self, x):
        """`0x4d68d9`: the number of characters that end left of `x`; the first is tested without a look at the length."""
        i = 0
        while 4 + self.measure(self.text[:i + 1]) < x:
            i += 1
            if i >= len(self.text):
                break
        return i

    def press(self, x):
        self.touch()
        self.lo = self.hi = self.caret = self.index_at(x)

    def drag(self, x):
        """`0x4d69b4` with the button held."""
        i, old = self.index_at(x), self.caret
        if i != old:
            if self.lo == self.hi:
                self.lo, self.hi = min(i, old), max(i, old)
            elif i < old:
                self.lo, self.hi = (self.lo, i) if i > self.lo else (i, self.hi)
            else:
                self.lo, self.hi = (i, self.hi) if i < self.hi else (self.lo, i)
        self.caret = i
        self._show()
