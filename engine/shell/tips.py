"""The tooltips of the shell (docs/engine/ui-layout.md 11.6b, shell.md 5.1): one mouse manager serves every window of the original (`FUN_004268c4`: it asks the deepest widget under the
pointer through its vtable `+0x14` after 500 ms), so one mixin serves every screen and dialog here.  A user gives `tooltip_text(pos)` (screen point -> text, "" for none), calls `tips_open` when it
opens, `tips_event` first for every input event, `tips_update` with the frame time, and appends `tooltip_op()` last to its scene."""

from types import SimpleNamespace

from allods2.formats import saves

from engine.ui.tooltip import TooltipTimer, hides

from .events import Key, Move, Press, Release
from .scene import Tooltip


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


def shell_measure(shell):
    """The shell's one `Font2` (the font is parsed once)."""
    m = getattr(shell, "_tip_measure", None)
    if m is None:
        m = shell._tip_measure = Font2(shell.fs)
    return m


class Tips:
    """The hover clock and the box; positions are screen pixels throughout, as the exe's."""

    def tips_open(self, size, measure, pointer=None, held=()):
        """`size` = the screen, `pointer` = where the mouse already is when the window opens (the hover clock starts at the opening, DECISION), `held` = the buttons down at that moment
        (`Shell.held`: a window opened by a press gets only the release)."""
        self.tip_size, self.tip_measure = size, measure
        self.tip_timer = TooltipTimer()
        self.pointer, self.tip_held = pointer, set(held)
        self.tip_timer.moved(pointer)

    def tips_open_screen(self):
        """`tips_open` of a `Screen`: the shell's size, font, last pointer position and held buttons."""
        self.tips_open(self.shell.size, shell_measure(self.shell), self.shell.mouse, self.shell.held)

    def tooltip_text(self, pos):
        raise NotImplementedError

    def tips_event(self, ev):
        if isinstance(ev, (Move, Press, Release)):
            self.pointer = (ev.x, ev.y)
            if isinstance(ev, Release):
                self.tip_held.discard(ev.button)
            if 3 not in self.tip_held:                    # the right button held: moves are not looked at until its release (`0x4268fa`)
                self.tip_timer.moved(self.pointer)
            if isinstance(ev, Press):
                self.tip_held.add(ev.button)
        if hides("key") if isinstance(ev, Key) else isinstance(ev, (Press, Release)) and hides("button", ev.button):
            self.tip_timer.hide()                         # every button / key message ends in `FUN_00427ea5`; the clock runs on, so the box returns only after a move

    def tips_update(self, dt_ms):
        """The mouse manager's frame, with the held-button rule of `TooltipTimer.update` (the mission's)."""
        self.tip_timer.update(dt_ms, self.pointer, self.tooltip_text, self.tip_measure, self.tip_size, left=1 in self.tip_held, right=3 in self.tip_held)

    def tooltip_op(self):
        tip = self.tip_timer.tip
        return [Tooltip(tip.lines, tip.x, tip.y, tip.right, tip.bottom)] if tip is not None else []

    def under_tips_window(self, x, y):
        """Whether the window-relative point lies under the open "tips" window (`TipsWindow`): a child window above the panel without texts of its own, so the panel is not asked."""
        win = getattr(self, "tips_win", None)
        if win is None or not getattr(self, "hint", True):
            return False
        wx, wy, w, h = win.rect
        return wx <= x < wx + w and wy <= y < wy + h


class DollTips(Tips):
    """The item tooltips of the town's paper dolls (`FUN_0043901f` over the doll's hit mask); the user has `assets`, `main` and `mask_cache`."""

    def tip_table(self):
        return self.assets.items() if self.assets is not None else None

    def item_tip(self, item):
        table, spells = self.tip_table(), self.assets.spells() if self.assets is not None else None
        if item is None or not item.code or table is None:
            return ""
        from engine.ui import pack
        try:
            return pack.item_name(SimpleNamespace(item_table=table, spell_table=spells), item, self.main)
        except Exception:                                # noqa: BLE001  an item the text builder cannot describe shows nothing
            return ""

    def mask_slot(self, key, template, entry, mx, my):
        """The equipment slot index under the point (mx, my) of a 160x240 doll picture (its hit mask: id = slot + 1, the body 0), None for none.  `template()` = the unit's template,
        `entry` = the roster entry (None: the template's own gear), `key` = what the picture depends on."""
        if self.assets is None or not (0 <= mx < 160 and 0 <= my < 240):
            return None
        if key not in self.mask_cache:
            try:
                from allods2.graphics import paperdoll
                from engine import inn
                from engine.ui import info
                layers = info.doll_mask_layers(SimpleNamespace(item_table=self.assets.items()), inn._unit_of(template(), entry))
                self.mask_cache[key] = paperdoll.hit_mask(layers, self.shell.fs)
            except Exception:                           # noqa: BLE001  no mask: the doll is not a source
                self.mask_cache[key] = None
        mask = self.mask_cache[key]
        v = int(mask[my][mx]) if mask is not None else 0
        return v - 1 if v >= 1 else None

    def hero_slot(self, entry, mx, my):
        """`mask_slot` of a party hero with a state (the carried equipment)."""
        if entry is None or entry.state is None:
            return None
        return self.mask_slot(("h", entry.number, tuple(i.code for i in entry.state.equipment)), lambda: self.assets.unit_stats().lookup(True, entry.server_id), entry, mx, my)

    def template_item(self, template, slot):
        """What a unit without a state wears in the equipment slot index `slot`: the item of its template's equipment strings, None for none."""
        from engine import inn
        from engine.ui import info
        r = info.equipped_items(SimpleNamespace(item_table=self.tip_table()), inn._unit_of(template)).get(slot + 1)
        return saves.Item(info.gear_mod_code(r), 1) if r is not None else None
