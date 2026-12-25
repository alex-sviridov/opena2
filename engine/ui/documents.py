"""The Quest Documents window `0x4ba` (docs/engine/ui-layout.md 11.14; class ctor `0x4aa1f1`, paint `0x4ab033`; CONFIRMED unless marked).

A 640x480 sheet centred on a black screen: the page text, the two page arrows and OK.  The hero carries exactly one document in the shipped game (text 1); the class
keeps a list.  Unlike the common dialogs the controls act on the left RELEASE under the pointer, wherever the press was, and make no sound.  Pure: no pygame."""

from .layout import Rect
from .modal import CLOSE, NOOP

SIZE = (640, 480)
LEFT, RIGHT, OK = "left", "right", "ok"
CONTROLS = {LEFT: (0, 200, 56, 40), RIGHT: (576, 200, 60, 40), OK: (560, 416, 44, 32)}         # `0x4aa1f1`, window-relative (x, y, w, h)
PAGE = (92, 72, 456, 344)                       # `0x4a893f`
LINES = 21                                      # lines per page (`0x15`)
PITCH = 16                                      # glyph-0 height of font4 (pitch argument 0 of `0x45dc9a`)
FONT = 4
NORMAL, HOVER, PRESSED = 0, 1, 2
SHEET = "docs/sheet"                            # `graphics/interface/<name>.bmp`
IMAGES = {LEFT: ("docs/arrows/00_l", "docs/arrows/01_l", "docs/arrows/11_l"), RIGHT: ("docs/arrows/00_r", "docs/arrows/01_r", "docs/arrows/11_r"),
          OK: ("docs/ok/ok_off", "docs/ok/ok_l_off", "docs/ok/ok_l_on")}
TEXT_FILE = "main/text/docs/1.txt"              # the only document ever added (`0x481344`: `0x4a8df6(1)`)


class DocumentsWindow:
    """The open window.  `documents`: one list of wrapped lines (`engine.worldmap.wrap`: a paragraph's last line ends in a CR) per document."""

    kind = "documents"
    buttons = ()                                # no common dialog button: the stack's press / arm rules do not apply

    def __init__(self, size, documents):
        self.frame = Rect((size[0] - SIZE[0]) // 2, (size[1] - SIZE[1]) // 2, *SIZE)          # `0x482167`
        self.documents = [list(d) for d in documents]
        self.tops = [0] * len(self.documents)   # `0x4aad03`: every opening starts at document 0, line 0
        self.index = 0
        self.images = dict.fromkeys(CONTROLS, NORMAL)
        self._dim()

    # -- paging ------------------------------------------------------------------------------------------------------------------------
    @property
    def lines(self):
        return self.documents[self.index] if self.documents else []

    @property
    def top(self):
        return self.tops[self.index] if self.documents else 0

    def page_lines(self):
        """[(line, first, joined)] of the shown page: `first` = first line of its paragraph, `joined` = not the last one (`FUN_0045dc9a`)."""
        ls = self.lines
        return [(ls[i], i == 0 or ls[i - 1].endswith("\r"), i < len(ls) - 1 and not ls[i].endswith("\r")) for i in range(self.top, min(self.top + LINES, len(ls)))]

    def next_page(self):
        """`0x4aaec8` / `0x4a87c5`: 21 lines on, else the next document (at the line it was left)."""
        if self.top + LINES < len(self.lines):
            self.tops[self.index] += LINES
        else:
            self.index = max(0, min(self.index + 1, len(self.documents) - 1))
        self._dim()

    def previous_page(self):
        """`0x4aaf43` / `0x4a8802`."""
        if self.top:
            self.tops[self.index] = max(0, self.top - LINES)
        else:
            self.index = max(0, self.index - 1)
        self._dim()

    def _dim(self):
        """`0x4ab50a`: an arrow with nowhere to go keeps its normal picture (it still takes the release)."""
        if self.index == 0 and self.top == 0:
            self.images[LEFT] = NORMAL
        if self.index >= len(self.documents) - 1 and self.top + LINES >= len(self.lines):
            self.images[RIGHT] = NORMAL

    # -- input -------------------------------------------------------------------------------------------------------------------------
    def control_rect(self, name):
        x, y, w, h = CONTROLS[name]
        return Rect(self.frame.x + x, self.frame.y + y, w, h)

    def point(self, pos, held):
        """`0x4ab1e2`: the control under `pos`, or None.  Only that control's picture changes; all three go back to normal when none is hit."""
        for name in CONTROLS:
            if self.control_rect(name).contains(*pos):
                self.images[name] = PRESSED if held else HOVER
                self._dim()
                return name
        self.images = dict.fromkeys(CONTROLS, NORMAL)
        return None

    def button_at(self, pos):
        return None

    def release(self, pos):
        """The left release (`0x4aafa7`): turns the page, or returns the close action (message `0x445`)."""
        name = self.point(pos, False)
        if name == LEFT:
            self.previous_page()
        elif name == RIGHT:
            self.next_page()
        elif name == OK:
            return CLOSE
        return NOOP

    def key(self, name):
        """Enter presses the hidden focused button (message `0x445`), ESC sends `0x446` (INFERRED: the common dialog key handler); both close."""
        return CLOSE if name in ("escape", "return") else None
