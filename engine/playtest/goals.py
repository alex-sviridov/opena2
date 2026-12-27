"""The goals of a mission: the backward search of the objective run (engine/objective.py, phase K12), as data (playtest design 2, 5.2).

A mission ends when a trigger that runs instant 4 ("Force Mission Complete state") holds; a trigger holds when all its check pairs do.  `next_goals` works backwards
from those triggers: a pair fed by a script variable (check 19, 23, 24) is followed to the triggers that write the variable, a unit the script has phased out is
waited for until the script brings it in, and the first trigger whose variable pairs all hold and whose physical pairs do not gives the next things a player has to
bring about: one `Goal` per pair.  The oracle turns a goal into a world edit (`objective.satisfy`), the bot into orders (`playtest/bot.py`); both read the same
search, so what the oracle can finish and what the bot is asked for never part.  Reads only: nothing here writes to the world or draws from `World.rng`."""

from dataclasses import dataclass

from engine.sim.triggers import _holds

VAR_CHECKS = (19, 23, 24)       # fed by a script variable: follow it to the triggers that write it
WRITES = {3: 19, 8: 19, 35: 23, 36: 24}      # instant kind -> the check kind that reads what it writes

# The goal kind of a check type (the check the pair reads).  `unit_hp` = "Get unit parameter" 6 (map 50: the hostage ogre's health); a type not here is `unknown`.
KINDS = {1: "kill_group", 8: "kill_player", 5: "kill_unit", 14: "take_sack", 4: "unit_hp", 2: "reach_area", 3: "reach_point", 7: "reach_point", 27: "reach_cell",
         15: "reach_point_any", 16: "carry_item_to", 6: "bring_unit", 12: "carry_item", 17: "carry_item", 21: "switch"}


@dataclass
class Goal:
    """One pair of a trigger that does not hold, with the check it reads.  `pred(value)` tells whether the pair would hold if the check read `value`."""
    kind: str
    pair: tuple             # (slot a, slot b, op)
    check: object           # the compiled check (Compiled)
    trigger: int            # position of the trigger the pair belongs to
    pred: object = None

    @property
    def name(self):
        return "%s (check %d %s)" % (self.kind, self.check.type, self.check.name)


def slot_checks(script):
    return {c.index: c for c in script.checks}


def writers(script, check):
    """The compiled triggers that write the variable the check reads (instants 3 / 8 for check 19, 35 / 36 for 23 / 24)."""
    var = check.nums[0]
    want = {19: (3, 8), 23: (35,), 24: (36,)}[check.type]
    out = []
    for t in script.triggers:
        for i in t.instants:
            if 0 <= i < len(script.instants):
                ins = script.instants[i]
                if ins.type in want and ins.nums[0] == var:
                    out.append(t)
                    break
    return out


def phasers(script, units):
    """The compiled triggers whose instants phase one of `units` in again (17 unit, 18 polymorph target, 33 group)."""
    ids = {u.id for u in units}
    out = []
    for t in script.triggers:
        for i in t.instants:
            if 0 <= i < len(script.instants):
                ins = script.instants[i]
                who = (ins.unit,) if ins.type == 17 else (ins.second,) if ins.type == 18 else \
                    tuple(m for m, _ in ins.group.members) if ins.type == 33 and ins.group is not None else ()
                if any(getattr(m, "id", None) in ids for m in who):
                    out.append(t)
                    break
    return out


MOVING = (4, 5, 10, 11, 14, 15)     # the group commands (instant 6) that make a squad walk: move, swarm, attack, defend, patrol, follow


def executed(script):
    """The indices of the instants the script has run so far: the trace (debug data a save does not keep) plus the instants of every "once" trigger that has fired
    (the fired flags are saved), so a resumed run still knows the one-shot commands."""
    done = {i for _, kind, i in script.trace if kind == "instant"}
    for t in script.triggers:                                   # a "once" trigger that fired ran its instants: the fired flags are saved, the trace is not
        if t.once and script.fired[t.position]:
            done.update(t.instants)
    return done


def movers(script, units, skip=()):
    """The compiled triggers that make one of `units` walk: a group command (instant 6, `MOVING`) on a group the unit belongs to, whose instant has not run yet.
    A pair that asks for such a unit (an escort, a guide, "Orc to Orakul") can only come true through them; `skip`: trigger positions left out (the one being planned)."""
    ids, done = {u.id for u in units}, executed(script)
    out = []
    for t in script.triggers:
        if t.position in skip or (t.once and script.fired[t.position]):
            continue
        for i in t.instants:
            if i in done or not 0 <= i < len(script.instants):
                continue
            ins = script.instants[i]
            if ins.type == 6 and ins.nums[0] in MOVING and ins.group is not None and any(m.id in ids for m, _ in ins.group.members):
                out.append(t)
                break
    return out


def protected(script):
    """The units a defeat trigger (instant 5) watches with check 5 ("Ensure elder", "NecroFriend alive ?"): a player escorts them, the oracle keeps them
    at full health like the party."""
    slots, out = slot_checks(script), []
    for t in script.triggers:
        if any(0 <= i < len(script.instants) and script.instants[i].type == 5 for i in t.instants):
            out += [slots[s].unit for pair in t.pairs for s in pair[:2] if s in slots and slots[s].type == 5]
    return out


def watched(script):
    """Every unit a defeat trigger (instant 5) watches through check 1 (the members of a group: map 71 "Ensure sq 1"), check 5 (a unit) or check 8 (all the units of a player: map 31 "Is hostages alive ?"): `(units, player ids)`, what
    `--immortal` keeps alive.  `protected` is the oracle's narrower list (units only): its results must not move."""
    slots, out, players = slot_checks(script), [], set()
    for t in script.triggers:
        if any(0 <= i < len(script.instants) and script.instants[i].type == 5 for i in t.instants):
            for pair in t.pairs:
                for s in pair[:2]:
                    c = slots.get(s)
                    if c is not None and c.type == 5:
                        out.append(c.unit)
                    elif c is not None and c.type == 1 and c.group is not None:
                        out += [m for m, _ in c.group.members]
                    elif c is not None and c.type == 8 and c.player is not None:
                        players.add(c.player.id)                    # "How many hostages left" (map 31): every unit of that player
    return out, players


def is_win(script, t):
    return any(0 <= i < len(script.instants) and script.instants[i].type == 4 for i in t.instants)


def pred(script, pair, c):
    """`f(value) -> bool`: does the pair hold when the check `c` reads `value`?"""
    a, b, op = pair
    vals = script.values
    if c.index == a:
        return lambda x: _holds({a: x, b: vals[b]}, a, b, op)
    return lambda x: _holds({a: vals[a], b: x}, a, b, op)


def wanted(world, script, c):
    """The units a check is about that are still phased out (the map's own script has to bring them in first)."""
    from engine.sim import triggers as T
    if c.type == 1 and c.group is not None:
        return [m for m in c.group.live() if m.id in script.phased]
    if c.type == 8:
        return [m for m in script.phased.values() if m.owner == c.player.id and m.state != T.DEAD]
    if c.type == 5:
        return [c.unit] if c.unit.id in script.phased else []
    return []                                       # a phased-out unit is a position marker for the distance checks (map 93: unit 2027)


def _plan(world, script, t, slots, seen, stuck):
    """Depth first from a trigger: returns `(trigger, [(pair, check)])` of the first trigger whose script-variable pairs all hold and whose
    physical pairs do not (the next thing a player has to bring about), else None."""
    if t.position in seen or (t.once and script.fired[t.position]):
        return None
    seen.add(t.position)
    physical, deferred = [], []
    for pair in t.pairs:
        a, b, op = pair
        if _holds(script.values, a, b, op):
            continue
        for s in (a, b):
            c = slots.get(s)
            if c is None:
                continue
            if c.type in VAR_CHECKS:
                deferred.append(c)
                break
            away = wanted(world, script, c)
            if away:
                deferred.extend(("phase", m) for m in away)
                stuck.append((t.position, c.type, "phased out"))
                break
            physical.append((pair, c))
            break
    for c in deferred:
        ws = phasers(script, [c[1]]) if isinstance(c, tuple) else writers(script, c)
        for w in ws:
            r = _plan(world, script, w, slots, seen, stuck)
            if r:
                return r
    if deferred:
        return None
    return (t, physical) if physical else None


def side_writers(script, side):
    """The compiled triggers whose instant 35 (ScenarioSetVar) writes one of the campaign variables `side` that is still 0: the optional goals
    of a campaign mission (map 20 "Get mission 21" = Var 0x304, map 50 "Give 52 mission" = Var 0x30c), tried before the win."""
    out = []
    for t in script.triggers:
        for i in t.instants:
            if 0 <= i < len(script.instants):
                ins = script.instants[i]
                if ins.type == 35 and ins.nums[0] in side and not script.scenario_vars.get(ins.nums[0]):
                    out.append(t)
                    break
    return out


def keep_alive(script, t):
    """The units the pairs of trigger `t` that hold now need alive: a group counted by check 1 or a unit by check 5 whose pair would not hold at 0 / dead (map 50:
    "Swarm dead, and crater alive" - the crater group has to be left alone while the swarm is killed).  Reads only."""
    slots, out = slot_checks(script), []
    for pair in t.pairs:
        a, b, op = pair
        if not _holds(script.values, a, b, op):
            continue
        for s in (a, b):
            c = slots.get(s)
            if c is not None and c.type in (1, 5) and not pred(script, pair, c)(0):
                out += c.group.live() if c.type == 1 else [c.unit]
                break
    return out


def givers(script, item):
    """The compiled triggers whose instants put the item (code) in a unit's pack: instant 12 (give), 11 (hand over from one unit to another), 28 never names one."""
    out = []
    for t in script.triggers:
        for i in t.instants:
            if 0 <= i < len(script.instants):
                ins = script.instants[i]
                if ins.type in (11, 12) and (ins.item & 0xFFFF) == item:
                    out.append(t)
                    break
    return out


def goals_toward(world, script, starts):
    """The first of the `starts` (compiled triggers) that gives a plan: `(trigger, [Goal], stuck)`, `trigger` None when none does (each fires by itself or is
    done).  The search of `next_goals` from any trigger."""
    slots, seen, stuck = slot_checks(script), set(), []
    for t in starts:
        r = _plan(world, script, t, slots, seen, stuck)
        if r:
            t, physical = r
            return t, [Goal(KINDS.get(c.type, "unknown"), pair, c, t.position, pred(script, pair, c)) for pair, c in physical], stuck
    return None, [], stuck


def next_goals(world, script, side=()):
    """The next trigger on the way to the end (a `side` variable's writer first, then the win) and its unmet physical pairs: `(trigger, [Goal], stuck)`;
    `trigger` is None when nothing is left to do.  `stuck`: `(trigger position, check type[, "phased out"])` of what waits for the script."""
    return goals_toward(world, script, side_writers(script, side) + [t for t in script.triggers if is_win(script, t)])
