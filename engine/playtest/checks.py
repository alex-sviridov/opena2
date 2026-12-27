"""The checks of a playtest run (design 2): invariants of the world, the save / load / continue fork, the stuck detector, the exception key.

Every check comes from a rule of the specs in docs/engine/; when one fires on a documented quirk of the original, the check gets the exception here (listed in
`QUIRKS`), the engine is left as it is.  `Checks.run(world)` returns the new findings `(name, detail)`; each name is reported once per run."""

import logging
import os
import re
import traceback

from engine.playtest import TICKS_PER_SECOND

STUCK_TICKS = 3 * 60 * TICKS_PER_SECOND         # "no goal, kill or new cell for 3 game minutes"
EVERY = 16                                      # ticks between two runs of the cheap checks
GOLD_MAX = 0x7FFFFFFF                           # the exe's gold is a signed 32-bit word

# Documented quirks the checks except (name -> why).  None of the findings of the monkey runs needed an exception so far; what is not checked on purpose:
# two units on one cell (the exe tests for a blocker only when planning, README "Quirks kept", simulation 11.4b) and a unit that lost the first-come race for a
# cell and stands without an occupant slot or stamp (simulation 7.4), so "occupancy agrees with positions" is the cell index of `World.check_consistency`.
QUIRKS = {}


class LogCapture(logging.Handler):
    """The ERROR lines of the `engine` logger: a run that logs one is broken (the engine only logs what it did not expect)."""

    def __init__(self):
        super().__init__(logging.ERROR)
        self.records = []
        self.logger = logging.getLogger("engine")

    def emit(self, record):
        self.records.append(record)

    def __enter__(self):
        self.logger.addHandler(self)
        return self

    def __exit__(self, *exc):
        self.logger.removeHandler(self)


def crash_key(exc):
    """The signature of an exception: `ExceptionType at file in function` of the innermost frame inside the repo (else the innermost); no line number, so it
    survives unrelated edits and equal crashes of different runs are one line."""
    tb = traceback.extract_tb(exc.__traceback__)
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) + os.sep
    own = [f for f in tb if f.filename.startswith(here) and os.sep + ".venv" + os.sep not in f.filename] or list(tb)
    f = own[-1] if own else None
    return "%s at %s in %s" % (type(exc).__name__, os.path.relpath(f.filename, here) if f else "?", f.name if f else "?")


def plain(text):
    """A message without its ids, numbers and cells: the stable part of a signature."""
    return re.sub(r"0x[0-9a-fA-F]+|\d+", "#", text.splitlines()[0] if text else "")[:80]


def item_owners(world):
    """Every item object of the party's and the monsters' hands (equipment slots, backpack) with where it sits: `(object, where)`.  The empty slot item is shared."""
    from engine.sim import gear
    for u in world.units.values():
        for i, it in enumerate(u.equipment):
            if it is not gear.EMPTY and getattr(it, "code", 0):
                yield it, "unit %#x slot %d" % (u.id, i + 1)
        for i, it in enumerate(u.pack):
            yield it, "unit %#x pack %d" % (u.id, i)


class Checks:
    """The invariants, run every `EVERY` ticks, plus the progress record the stuck detector reads."""

    def __init__(self, world):
        self.world = world
        self.reported = set()
        self.last_progress = world.tick
        self._kills = self._kill_count(world)
        self._explored = self._explored_count(world)
        self.goals = 0

    # --- progress and stuck ------------------------------------------------------------------------------------------------------------------------

    @staticmethod
    def _kill_count(world):
        p = world.players[1]
        return p.kills_monsters + p.kills_players + len(world.corpses)

    @staticmethod
    def _explored_count(world):
        return int((world.fog & 0x8000 != 0).sum()) if world.fog is not None else 0

    def note_goal(self):
        """The player reached a goal (the bot says so; the monkey has none)."""
        self.goals += 1
        self.last_progress = self.world.tick

    def progress(self):
        """A kill or a new explored cell moves the clock (call at the check cadence)."""
        w = self.world
        k, e = self._kill_count(w), self._explored_count(w)
        if k != self._kills or e > self._explored:
            self.last_progress = w.tick
        self._kills, self._explored = k, max(e, self._explored)

    def stuck(self):
        return self.world.tick - self.last_progress >= STUCK_TICKS

    # --- invariants --------------------------------------------------------------------------------------------------------------------------------

    def run(self, world):
        self.progress()
        out = []
        for name, detail in self.findings(world):
            if name not in self.reported and name not in QUIRKS:
                self.reported.add(name)
                out.append((name, detail))
        return out

    def findings(self, world):
        w = world
        for u in w.units.values():
            if not (0 <= u.x < w.width and 0 <= u.y < w.height):
                yield "bounds: unit outside the map", "unit %#x at (%d, %d)" % (u.id, u.x, u.y)
            if u.hp > u.hp_max and u.hp_max > 0:
                yield "bounds: hp above max", "unit %#x hp %d / %d" % (u.id, u.hp, u.hp_max)
            if u.mana < 0 or u.mana > max(u.mana_max, 0):
                yield "bounds: mana out of range", "unit %#x mana %d / %d" % (u.id, u.mana, u.mana_max)
        for p in w.players.values():
            if not 0 <= p.gold <= GOLD_MAX:
                yield "bounds: gold out of range", "player %d gold %d" % (p.id, p.gold)
            if p.money < 0:
                yield "bounds: money negative", "player %d money %d" % (p.id, p.money)
        for problem in w.check_consistency():
            yield "consistency: " + plain(problem), problem
        seen = {}
        for it, where in item_owners(w):
            if id(it) in seen:
                yield "items: one item in two places", "%s and %s" % (seen[id(it)], where)
            seen[id(it)] = where
            if it.count < 1:
                yield "items: count below 1", "%s count %d" % (where, it.count)
        for pile in w.items.values():
            if not 0 <= pile.x < w.width or not 0 <= pile.y < w.height:
                yield "items: pile outside the map", "pile %#x at (%d, %d)" % (pile.id, pile.x, pile.y)
            if pile.mods and len(pile.mods) != len(pile.codes):
                yield "items: pile modifiers do not match its items", "pile %#x" % pile.id


class Fork:
    """The save / load / continue check: the world is saved and loaded (`engine/missionsave.py`), the copy and the original then play `ticks` ticks under the
    same commands; their hashes must be equal (design 2; save.md L10e)."""

    def __init__(self, world, make_sim, ticks=64):
        from engine import missionsave
        data = missionsave.world_to_save(world).pack()
        self.world = missionsave.world_from_save(data, world.assets).world
        self.sim = make_sim(self.world)
        self.left, self.start = ticks, world.tick

    def step(self, commands):
        self.sim.step(commands)
        self.left -= 1

    @property
    def done(self):
        return self.left <= 0

    def compare(self, world):
        """None when the copy equals the original, else a line naming the first part of the dump that differs."""
        if self.world.dump_hash() == world.dump_hash():
            return None
        a, b = self.world.dump(), world.dump()
        keys = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
        return "fork from tick %d differs after %d ticks in %s" % (self.start, world.tick - self.start, ", ".join(map(str, keys[:6])))
