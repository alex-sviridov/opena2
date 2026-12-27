"""The list box of the dialogs, its scroll bar, and the keyboard focus (docs/engine/save-ui.md 6): shared by the Save / Load / Cut Scenes windows (`saveload.py`, `cutlist.py`) and
the track list of Sound Options (`options.py`).  Rects are relative to the dialog; the ops are scene ops."""

from engine.ui import widgets as W

from .scene import Fill, Shade, Sprite, Text

SCRLBARS = "graphics/interface/scrlbars.256"   # 24x24 frames (CONFIRMED draw `0x4da80f`, horizontal): left 0 (3 pressed), rail 7, right 8 (11 pressed), thumb 10
SHADOW = 4                                      # the darken level of every widget shadow (`0x1c(x, y, frame, 4, 0)`)
BTN = 24                                        # the width of the end frames
ROW = W.FONT1_H + 4                         # the list's row pitch (CONFIRMED `FUN_004d82f8`: `+0x60` = font height + 4 = 19; rows = height / pitch)
ROW_DARK = (8, 8, 8)                        # CONFIRMED paint `0x4d8802`: each row is boxed, top / left lines (the edit field `0x4d61a9` uses the same two colours)
ROW_LIGHT = (0x5e, 0x73, 0x65)              # ... bottom / right lines (the box is pitch - 2 high, its right line at `right - 4`)
SELECTED_SHADE = 10                         # the selected row's darkening (`0x4d8bd3`)
BAR_TOP, BAR_RAIL, BAR_BOTTOM, BAR_THUMB = 0x12, 0x13, 0x14, 0x16         # `scrlbars.256`, vertical (`0x4da80f`)
FONT = 1
LISTED = "normal"


class Fonts:
    """font1 measure / wrap (our line rule); 6 px per character without an install."""

    def __init__(self, fs):
        self.font = None
        if fs is not None:
            try:
                from allods2.graphics import Font
                self.font = Font.load("graphics/font1/font1", fs)
            except Exception:                           # noqa: BLE001  no font (synthetic file systems)
                self.font = None

    def measure(self, text):
        if self.font is None:
            return 6 * len(text)
        from allods2.graphics.font import font_bytes
        return self.font.measure(font_bytes(text))

    def wrap(self, text, width):
        if self.font is None:
            return text.split("\n")
        return [b.decode("cp866", "replace") if isinstance(b, bytes) else b for b in self.font.wrap(text, width)]

    def fit(self, text, width, tail=False):
        """`text` cut to `width` px (from the right, or from the left with `tail`)."""
        while text and self.measure(text) > width:
            text = text[1:] if tail else text[:-1]
        return text


def in_rect(r, x, y):
    return r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]


class SlotList:
    """The list box: rows of text, one selected, scrolled by whole rows."""

    def __init__(self, rect, rows=()):
        self.rect = rect                                  # (x, y, w, h) relative to the dialog
        self.rows = list(rows)
        self.sel = 0
        self.top = 0

    @property
    def visible(self):
        return max(1, self.rect[3] // ROW)

    def set_rows(self, rows, sel=None):
        self.rows = list(rows)
        self.sel = max(0, min(self.sel if sel is None else sel, len(self.rows) - 1))
        self.top = min(self.top, max(0, len(self.rows) - self.visible))
        self.show()

    def show(self):
        if self.sel < self.top:
            self.top = self.sel
        elif self.sel >= self.top + self.visible:
            self.top = self.sel - self.visible + 1

    def page_up(self):
        """Key PageUp (`0x4d86c6`): the selection goes to the top visible row, or a page above it when it is already there."""
        self.sel = max(0, self.top if self.sel != self.top else self.top - self.visible)
        self.show()

    def page_down(self):
        """Key PageDown (`0x4d8720`): the selection goes to the bottom visible row, or a page below it when it is already there."""
        bottom = self.top + self.visible - 1
        self.sel = max(0, min(bottom if self.sel != bottom else bottom + self.visible, len(self.rows) - 1))
        self.show()

    def scroll(self, d):
        self.top = max(0, min(self.top + d, max(0, len(self.rows) - self.visible)))

    def row_at(self, x, y):
        """The row a press at (x, y) selects (`0x4d8e24`): `(y - top - 1) / pitch`; below the last row it is the last row."""
        rx, ry, rw, rh = self.rect
        if not self.rows or not in_rect(self.rect, x, y):
            return None
        k = max(0, y - ry - 1) // ROW
        return min(self.top + k, len(self.rows) - 1) if k < self.visible else None

    def tip_row(self, x, y):
        """The row whose tooltip answers at (x, y) (`0x43de1b`, row `0x4d852a`): as `row_at`, but None below the last row."""
        rx, ry, rw, rh = self.rect
        k = max(0, y - ry - 1) // ROW
        return self.top + k if in_rect(self.rect, x, y) and k < self.visible and self.top + k < len(self.rows) else None


def scroll_bar_ops(x, y, h, pos, count):
    """The vertical scroll bar (`0x4da80f`, 24 wide; CONFIRMED): caps, rail tiles, the thumb last, every frame over its (+4, +4) shadow.  `pos` / `count` = the **selected** row
    and the number of rows (`0x4d8edf`), so the thumb follows the selection, not the first visible row; it stays at the top for fewer than two rows."""
    def frame(n, fy):
        return [Sprite(SCRLBARS, n, x + 4, fy + 4, SHADOW), Sprite(SCRLBARS, n, x, fy)]
    ops = frame(BAR_TOP, y)
    for k in range(1, h // BTN):
        ops += frame(BAR_RAIL, y + k * BTN)
    off = max(0, pos) * (h - 3 * BTN + 8) // (count - 1) if count > 1 else 0
    shadow, thumb = frame(BAR_THUMB, y + BTN - 4 + off)
    return ops + [shadow] + frame(BAR_BOTTOM, y + h - BTN) + [thumb]


def list_ops(lst, fonts, x, y, w, h, focused):
    """The list box and its scroll bar (`0x4d8802`): every visible row boxed, also the empty ones; the selected row darkened, its text gold while the list has the focus, else
    highlighted."""
    ops = []
    for k in range(lst.visible):
        ry, i = y + k * ROW, lst.top + k
        ops += [Fill(x + 1, ry, w - 5, 1, ROW_DARK), Fill(x, ry + 1, 1, ROW - 3, ROW_DARK),
                Fill(x + 1, ry + ROW - 2, w - 5, 1, ROW_LIGHT), Fill(x + w - 4, ry + 1, 1, ROW - 3, ROW_LIGHT)]
        if i >= len(lst.rows):
            continue
        table = LISTED
        if i == lst.sel:
            ops.append(Shade(x, ry + 1, w - 4, ROW - 2, SELECTED_SHADE))
            table = "label" if focused else "highlight"
        ops.append(Text(fonts.fit(lst.rows[i], w - 8), x + 4, ry, FONT, table, 0, 1))
    return ops + scroll_bar_ops(x + w, y, h, lst.sel, len(lst.rows))


class Focus:
    """The keyboard focus of a dialog: a child is "edit", "list" or a button's index.  The first child has it at the start, it follows the pointer over the enabled children (not
    cleared on leaving); Tab / Shift+Tab (`0x4d3e14`) and the arrow links (`0x4dc326`) move it."""
    focus = None
    links = {}                                  # {(child, "left" / "right" / "up" / "down"): child}

    def focus_children(self):
        """`[(child, absolute rect, enabled)]` in the order the window adds them."""
        raise NotImplementedError

    def focus_move(self, x, y):
        for child, r, on in self.focus_children():
            if on and in_rect(r, x, y):
                self.focus = child

    def focus_key(self, ev):
        """A key the focused child did not take.  The links do not look at the enable flag (`0x4d3fb6`), Tab does."""
        if ev.name == "tab":
            children = self.focus_children()
            order = [c for c, _, _ in children]
            i, step = order.index(self.focus), -1 if ev.shift else 1
            for _ in order:
                i = (i + step) % len(order)
                if children[i][2]:
                    self.focus = order[i]
                    break
        else:
            self.focus = self.links.get((self.focus, ev.name), self.focus)


def list_key(lst, name):
    """The keys of a focused list (`0x4d8fdb`): True when it moved the selection's row, False for a key the list does not take."""
    if name not in ("up", "down", "pageup", "pagedown"):
        return False
    if lst.rows:
        if name in ("up", "down"):
            lst.sel = max(0, min(lst.sel + (1 if name == "down" else -1), len(lst.rows) - 1))
            lst.show()
        else:
            (lst.page_up if name == "pageup" else lst.page_down)()
    return True
