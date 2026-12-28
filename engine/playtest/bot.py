"""The bot: a goal and the world turned into orders (playtest design 2).  Interface of a player: `commands(world) -> list`, called every tick.

It plays like a person who read the briefing: the goal comes from the script (`playtest/goals.py`, the same backward search the objective run uses), the foes it
fights are the ones in sight (the fog; the position of a goal's target is a hint of the briefing and never an attack decision), and it only gives orders:
it never writes to the world and never draws from `World.rng` (its dice are its own `random.Random`, seeded by the run).

Rules, per unit, first match wins, every `PERIOD` ticks (design 2):
  1. heal or retreat: a hero below `LOW` of its hit points drinks a healing potion, a healer of the party casts Heal on it, a unit below `FLEE` with a foe near
     (and friends to cover it) walks back to where the party started; a quiet party rests while a hero is below `REST`.
  2. fight: the visible foes at war with the party within `FIGHT` cells of a unit that the attack matrix lets it hit (a mage selects its best damage spell once, Ctrl+A,
     so it can reach flyers); one target for the group, the nearest; a foe that loses nothing for `FUTILE` ticks (a loss since the last decision counts, whatever it regenerates) is left alone; a frail unit stays out of the melee.
  3. loot: a hero picks up an explored sack within `LOOT` cells when no foe is near.
  4. go to the goal together (`Goal.kind`: kill, reach, bring, take a sack, carry an item, use a switch, heal a hurt unit; a foreign unit that is to reach a place and that nothing moves is met first);
     a goal that needs an item follows the triggers
     that give it (`goals.givers`), hands it from hero to hero by drop and pick-up (an idle hero on the sack's cell steps aside for the carrier), and looks round when nothing is known; while others fight the party waits.
  5. explore when the goal does not come closer (`STALL` ticks, the time of a fight that hurts its foe not counted): the border of the explored area, nearest first, leaning towards the goal and towards unexplored stretches;
     when an exploring walk is over the record of the closest approach is dropped and the walk to the goal is timed afresh.
A goal kind the bot has no orders for ends the run as `stuck` and names the check (`Bot.stuck`).  The dice (`self.rng`) are the bot's own; no rule rolls them yet."""

import random

import numpy as np

from allods2 import vision as V
from allods2.formats.itemdefs import SPECIAL
from engine.playtest import goals as G
from engine.sim import commands as C
from engine.sim import combat, gear, spells, triggers as T
from engine.sim.movement import path_grid
from engine.sim.pathfinding import plan_static, unit_size
from engine.world import DEAD

PERIOD = 8                      # ticks between two decisions (the monkey acts every 8 ticks too)
LOW = 0.40                      # fraction of the maximum: a hero below it is healed
FLEE = 0.25                     # a unit below it with a foe near walks back
REST = 0.50                     # a quiet party waits while a hero is below it ...
REST_DONE = 0.80                # ... until all heroes are above this
REST_MAX = 640                  # ticks one rest may last (regeneration may be slow, a goal must go on)
FIGHT = 14                      # cells: foes this near a unit are fought
CLOSE = 3                       # cells: a foe this near takes the item carrier off its errand
NEAR = 8                        # cells: a foe this near a fleeing unit counts
LOOT = 16                       # cells: sacks this near a hero are picked up when quiet
QUIET = 20                      # cells: no foe in sight within this distance of the party = quiet
STALL = 192                     # ticks without a closer approach to the goal before the party explores
EXPLORE_BOX = 10                # cells: the box round a border cell in which the unexplored cells are counted
EXPLORE_GAIN = 10               # unexplored cells in it that count as one cell of distance
EXPLORE_MAX = 480               # ticks one exploring walk may take
RETRY = 800                     # ticks after which the pickup of a goal's sack is tried afresh
TRIES = 3                       # orders for one sack before it is left
FUTILE = 192                    # ticks on one foe without taking a point off it: it is left alone for IGNORE ticks
IGNORE = 1600
ORDER_AGE = 24                  # ticks an order counts as running although the unit does not show it yet
POSITIONAL = ("reach_point", "reach_point_any", "reach_area", "reach_cell", "bring_unit", "carry_item_to")      # goal kinds that hold only while the party stays
PATIENCE = 6                    # decisions in a row with the same goals unsupported before the run ends as stuck
WEAK = 40                       # maximum HP below which a unit without a selected attack spell does not join a melee (the mage of the fresh party has 14)
ROUTE_GAIN = 16                  # steps the route must shrink by to count as coming closer when the straight distance does not
ROUTE_EVERY = 64                # ticks between two route plans of the progress measure
HEAL_SPELL = 24                 # spelldefs.HEAL


def cheb(ax, ay, bx, by):
    return max(abs(ax - bx), abs(ay - by))


class Bot:
    def __init__(self, seed, player_id=1, period=PERIOD):
        self.rng = random.Random(seed * 1000003 + 29)
        self.pid, self.period = player_id, period
        self.stuck = ""                 # set when the goal asks for something the bot has no orders for: names the check
        self.goal_events = 0            # counts the changes of the goal (the runner tells the stuck detector)
        self._goal_key = None
        self.home = None                # where the party started
        self.dest = {}                  # unit id -> the cell of its last move order of this bot
        self.issued = {}                # unit id -> (order key, tick): an order starts at the next group pass (tick & 15 == 6), so it is not repeated before that
        self.tried = {}                 # goal cell -> tick of its last pickup order
        self.tries = {}                 # sack id or goal cell -> orders given
        self.resting = None             # tick the rest began
        self.rest_off = 0               # no rest before this tick (the last one ran its time out)
        self.errand = (None, 0)         # (unit id, tick) of the carrier of the item goal the last decision worked on
        self.best_route = 0             # the shortest route length seen
        self.best_near = 0              # the closest straight-line approach to that cell
        self.best_cell = None           # the cell `best` was measured to
        self.best = None                # (distance, tick): the closest approach to the goal cell
        self.explore_to = None          # (cell, tick) of the walk the party was sent on
        self.visited = set()            # explore targets already given
        self.last_use = -999
        self.commit = {}                # (unit id, unit id) of a bring-two-others goal -> the id of the unit the party walks to now
        self.hurt = False               # a foe was hurt deeper than ever before this decision (progress of a fight: the stall clock waits)
        self.fighting = False           # a fight is on this decision: the units that are not in it wait for it (go together)
        self.spell = {}                 # unit id -> the spell the bot commanded as its attack spell
        self.autos = {}                 # unit id -> the foe id its attack spell was chosen for (Ctrl+A sets it; None = no target yet)
        self.reserved = {}              # cell -> tick: a sack the party dropped to hand it to another hero; the loot rule leaves it
        self.engaged = {}               # foe id -> (tick, hit points) when the party began on it: a foe that loses nothing in FUTILE ticks cannot be reached
        self.lows = {}                  # foe id -> the lowest hit points it was seen with
        self.last_hp = {}               # foe id -> its hit points at the previous decision: a foe that loses points between two decisions is being hurt, whatever it regenerates (map 103: the goal ogre heals 15 points per 64 ticks, the mage's fire arrow does 17)
        self.ignore = {}                # foe id -> tick until which it is left alone
        self._route = None              # (goal cell, tick, route length) of the last `remaining`
        self._chain, self._chain_said = [], ()       # the `via` steps of this decision, and of the last one the log named
        self.unsupported = ("", 0)      # the goals the bot has no orders for, and for how many decisions in a row
        self.keep = set()               # ids of the units the goal's trigger needs alive: not attacked unless they attack
        self.log = []                   # (tick, rule, text): why the bot did what it did

    # --- what the bot sees ------------------------------------------------------------------------------------------------------------------------

    def party(self, world):
        return [u for u in world.units.values() if u.owner == self.pid and u.hp > 0 and u.state != DEAD]

    def seen(self, world, u):
        """A unit is in sight: its own and allied ones always, a foreign one when a tile of its cell is lit (`vision.cell_in_sight`); without fog everything is."""
        return world.fog is None or world.shares_view(u.owner) or V.cell_in_sight(world.fog, u.x, u.y)

    def explored(self, world, x, y):
        return world.fog is None or V.tiles_or(world.fog, x, y) & V.EXPLORED != 0

    def at_war(self, world, owner):
        p = world.players.get(self.pid)
        return p is not None and 0 < owner <= len(p.relations) and bool(p.relations[owner - 1] & 1)

    def foes(self, world):
        """The living units at war with the player that are in sight."""
        return [u for u in world.units.values() if u.owner != self.pid and u.hp > 0 and u.state != DEAD and self.at_war(world, u.owner) and self.seen(world, u)
                and self.ignore.get(u.id, 0) <= world.tick
                and (u.id not in self.keep or any(p.last_attacker == u.id for p in world.units.values() if p.owner == self.pid))]

    def recent(self, world, u, key):
        """The bot gave this unit the same order a moment ago (a new order every 8 ticks would restart it before the group pass lets it begin)."""
        k = self.issued.get(u.id)
        return k is not None and k[0] == key and world.tick - k[1] < ORDER_AGE

    def give(self, world, units, key):
        for u in units:
            self.issued[u.id] = (key, world.tick)

    @staticmethod
    def busy(u):
        return bool(u.mode_go or u.mode_attack or u.mode_cast or u.mode_cell or u.mode_loot or u.mode_pick or u.mode_use or u.mode_follow)

    @staticmethod
    def frac(u):
        return u.hp / u.hp_max if u.hp_max > 0 else 1.0

    def say(self, world, rule, text):
        if len(self.log) < 4000:
            self.log.append((world.tick, rule, text))

    # --- the decision -----------------------------------------------------------------------------------------------------------------------------

    def commands(self, world):
        if world.tick % self.period:
            return []
        party = self.party(world)
        if not party:
            return []
        if self.home is None:
            self.home = (party[0].x, party[0].y)
        free = {u.id: u for u in party}
        foes = self.foes(world)
        self.fighting = self.hurt = False
        out = []
        for rule in (self.rule_heal, self.rule_fight, self.rule_loot, self.rule_goal):
            out += rule(world, party, free, foes)
            if not free:
                break
        if self.hurt and self.best is not None:                 # a fight that hurts its foe is not a stall of the walk: STALL counts from the first decision without a blow that went deeper than ever (a party that met a monster every 200 ticks
            self.best = (self.best[0], world.tick)              # explored for ever, maps 100 / 103); a fight that hurts nothing (an immortal wall, map 71) does not hold the clock, the walk explores on
        return out

    # --- 1. heal or retreat -----------------------------------------------------------------------------------------------------------------------

    @staticmethod
    def backpack(world, u):
        """The pack a player sees in the hero's window: a hero that still has the template's strings (no explicit loadout yet) shows the template's pack with the carried items filed in
        (`gear.template_loadout`, what the first item command makes of it; `ui/pack.py`), so an item the script gave it is at an index the item commands accept (map 103: the stone sat in `carried` only)."""
        if u.equipment or not u.human or u.stats is None or world.item_table is None:
            return u.pack
        return tuple(gear.template_loadout(world, u)[1])

    def potion(self, world, u):
        """The pack index of the best healing potion of a hero, or None."""
        best = None
        for i, it in enumerate(self.backpack(world, u)):
            r = gear.resolve(world.item_table, it)
            if r is None or r.defn.kind != SPECIAL or r.defn.subtype != gear.POTION:
                continue
            heal = sum(e.value for e in r.effects if e.kind == gear.K_HEAL_HP)
            if heal > 0 and (best is None or heal > best[0]):
                best = (heal, i)
        return best[1] if best else None

    def rule_heal(self, world, party, free, foes):
        out = []
        heroes = [u for u in party if u.human]
        sp = world.spell_table.get(HEAL_SPELL) if world.spell_table is not None else None
        for u in sorted(heroes, key=self.frac):
            if self.frac(u) >= LOW:
                continue
            i = self.potion(world, u)
            if i is not None and u.id in free:
                out.append(C.MoveItem(self.pid, u.id, gear.KIND_PACK, gear.KIND_SLOT, i, i, 1))
                self.say(world, "heal", "unit %#x drinks pack %d" % (u.id, i))
                continue
            for h in party:
                if sp is not None and h.id in free and not h.mode_cast and h.cast is None and spells.known_mask(h) >> HEAL_SPELL & 1 and h.mana >= sp.mana_cost \
                        and cheb(h.x, h.y, u.x, u.y) <= 8:
                    out.append(C.CastSpell(self.pid, (h.id,), HEAL_SPELL, target_id=u.id))
                    free.pop(h.id)
                    self.say(world, "heal", "unit %#x casts Heal on %#x" % (h.id, u.id))
                    break
        for u in list(free.values()):
            if len(party) > 1 and self.frac(u) < FLEE and any(cheb(f.x, f.y, u.x, u.y) <= NEAR for f in foes):      # a lone hero cannot outrun a chaser: it fights on
                if self.dest.get(u.id) != self.home and (u.x, u.y) != self.home:
                    out.append(C.MoveUnits(self.pid, (u.id,), self.home))
                    self.dest[u.id] = self.home
                    self.say(world, "retreat", "unit %#x walks home" % u.id)
                free.pop(u.id)
        if self.resting is None:
            if not foes and heroes and world.tick >= self.rest_off and any(self.frac(h) < REST for h in heroes):
                self.resting = world.tick
                self.say(world, "rest", "the party rests")
        elif foes or all(self.frac(h) >= REST_DONE for h in heroes):
            self.resting = None
        elif world.tick - self.resting >= REST_MAX:
            self.resting, self.rest_off = None, world.tick + 2 * REST_MAX
        if self.resting is not None:
            out += [C.Stop(self.pid, (u.id,)) for u in free.values() if self.busy(u)]
            free.clear()
        return out

    # --- 2. fight ---------------------------------------------------------------------------------------------------------------------------------

    def rule_fight(self, world, party, free, foes):
        if not foes:
            return []
        centre = (sum(u.x for u in party) // len(party), sum(u.y for u in party) // len(party))
        targeted = {}
        for u in party:
            if u.mode_attack and u.target is not None:
                targeted[u.target] = targeted.get(u.target, 0) + 1
        lost = set()
        for f in foes:                                      # a foe that is hurt (deeper than ever before, or less than at the last decision) is progress for the stuck detector (a slow fight is not a stall)
            low, last = self.lows.get(f.id), self.last_hp.get(f.id)
            if last is not None and f.hp < last:
                lost.add(f.id)
            if low is not None and f.hp < low or f.id in lost:
                self.goal_events += 1
                self.hurt = True
            self.lows[f.id] = f.hp if low is None else min(low, f.hp)
            self.last_hp[f.id] = f.hp
        for f in foes:                                      # a foe the party fought for a long time without hurting it is out of reach (a wall, water): leave it
            t0, hp0 = self.engaged.get(f.id, (None, 0))
            if f.hp < hp0 or t0 is None or f.id in lost:
                self.engaged[f.id] = (world.tick, f.hp)
            elif world.tick - t0 >= FUTILE and any(u.target == f.id or self.issued.get(u.id, (0,))[0] == ("attack", f.id) for u in party):
                self.ignore[f.id] = world.tick + IGNORE
                self.engaged.pop(f.id)
                self.say(world, "fight", "foe %#x cannot be hurt: left alone" % f.id)
                foes = [x for x in foes if x is not f]
        mine, out = {}, []
        for u in sorted(free.values(), key=lambda u: u.id):
            near = [f for f in foes if cheb(f.x, f.y, u.x, u.y) <= (CLOSE if self.errand[0] == u.id and world.tick - self.errand[1] <= 2 * self.period else FIGHT)]
            if not near:
                continue
            out += self.select_spell(world, u)
            near = [f for f in near if combat.can_order_attack(world, u, f)]       # the attack matrix: a walker cannot hit a flyer (combat.md 2.2); a mage with its spell selected can
            if not near:
                continue
            self.fighting = True
            if u.hp_max < WEAK and u.auto_spell == 0 and combat.combat_stats(world, u).range < 2:       # a frail unit with neither a spell nor a bow (range 2 and more) stays out of the melee
                free.pop(u.id)
                continue
            free.pop(u.id)
            if any(f.id == u.target and u.mode_attack or self.recent(world, u, ("attack", f.id)) for f in near):
                continue                                   # already on a foe in sight
            f = min(near, key=lambda f: (cheb(f.x, f.y, u.x, u.y) - 3 * (targeted.get(f.id, 0) > 0), cheb(f.x, f.y, *centre), f.id))
            out += self.select_spell(world, u, f)
            mine.setdefault(f.id, []).append(u.id)
            targeted[f.id] = targeted.get(f.id, 0) + 1
        for tid, ids in sorted(mine.items()):
            out.append(C.AttackUnit(self.pid, tuple(ids), tid))
            self.give(world, [world.units[i] for i in ids], ("attack", tid))
            self.say(world, "fight", "units %s attack %#x" % (",".join("%#x" % i for i in ids), tid))
        return out

    def select_spell(self, world, u, foe=None):
        """Ctrl+A for a mage: its attacks then are casts of the best damage spell it knows (`SetAutoSpell`; the attack range becomes the spell's while it has the mana).  Best = the
        most damage per mana point after the foe's protection of the spell's element (a Necro_Fire takes nothing from Fire Arrow: prot 100, map 81); chosen again when the target
        changes."""
        if self.autos.get(u.id, 0) == (foe.id if foe is not None else None) or not u.human or u.mana_max <= 0 or world.spell_table is None:
            return []
        known, best = spells.known_mask(u), None
        prot = combat.combat_stats(world, foe).block.prot if foe is not None else (0,) * 6
        for n in range(1, 30):
            sp = world.spell_table.get(n) if known >> n & 1 else None
            if sp is not None and sp.targets_unit and sp.defensive != 1 and sp.damage_max > 0 and sp.mana_cost * 6 <= u.mana_max:      # Heal "damages" too, it is a defensive spell
                score = (sp.damage_min + sp.damage_max) / max(sp.mana_cost, 1) * max(0, 100 - prot[sp.sphere] if 0 < sp.sphere < 6 else 100)
                if score > 0 and (best is None or score > best[0]):
                    best = (score, n)
        self.autos[u.id] = foe.id if foe is not None else None
        if best is None or self.spell.get(u.id, u.auto_spell) == best[1]:     # the command toggles: never twice for one spell (the world shows it only after the step)
            return []
        self.spell[u.id] = best[1]
        self.say(world, "fight", "unit %#x selects spell %d for its attacks" % (u.id, best[1]))
        return [C.SetAutoSpell(self.pid, u.id, best[1])]

    # --- 3. loot ----------------------------------------------------------------------------------------------------------------------------------

    def rule_loot(self, world, party, free, foes):
        if any(cheb(f.x, f.y, u.x, u.y) <= QUIET for f in foes for u in party):
            return []
        out = []
        for u in sorted((u for u in free.values() if u.human and not self.busy(u)), key=lambda u: u.id):
            k = self.issued.get(u.id)
            if k is not None and world.tick - k[1] < ORDER_AGE:      # an order of another rule that has not begun yet (it starts at the group pass): looting now would replace it, and it would replace the loot (map 110)
                continue
            piles = [p for p in world.items.values() if self.tries.get(p.id, 0) < TRIES and cheb(p.x, p.y, u.x, u.y) <= LOOT and (p.gold or p.codes)
                     and self.explored(world, p.x, p.y) and self.reserved.get((p.x, p.y), 0) <= world.tick]
            if piles:
                p = min(piles, key=lambda p: (cheb(p.x, p.y, u.x, u.y), p.id))
                self.tries[p.id] = self.tries.get(p.id, 0) + 1
                out.append(C.PickUp(self.pid, (u.id,), (p.x, p.y)))
                self.give(world, [u], ("loot",))
                free.pop(u.id)
                self.say(world, "loot", "unit %#x takes the sack at (%d, %d)" % (u.id, p.x, p.y))
        return out

    # --- 4. the goal ------------------------------------------------------------------------------------------------------------------------------

    @staticmethod
    def reach(g, strict=False):
        """The largest distance d with the pair holding for every distance 0..d (-1: not even 0 does)."""
        d = -1
        while d < 255 and g.pred(d + 1):
            d += 1
        return d

    def plan(self, world, g, party):
        """What one goal asks of the player: `{"attack": [units], "cell": (x, y), "ok": distance that is close enough, "pickup": cell, "use": object id,
        "carrier": hero}`, or `{"unsupported": text}`."""
        script, c, n, k = world.script, g.check, g.check.nums, g.kind
        mine = {u.id for u in party}
        if k in ("kill_group", "kill_player"):
            live = c.group.live() if k == "kill_group" else [m for m in T._units_of(world, script, c.player.id) if m.state != DEAD]       # a body at HP 0..-9 still counts
            if g.pred(len(live)):
                return {"wait": "the check holds now; the script has not run its pass yet"}
            if not any(g.pred(len(live) - j) for j in range(1, len(live) + 1)):
                return {"unsupported": "no number of kills makes it hold"}
            return {"attack": [m for m in live if m.id not in script.phased]}
        if k == "kill_unit":
            return {"attack": [c.unit]} if g.pred(0) and c.unit.state != DEAD else {"wait": "the unit is dead (or the pair wants it alive)"}
        if k == "unit_hp":                                       # "Get unit parameter" 6: a hurt unit the script wants healthy (map 101: the druid at HP 0 needs the party's Heal)
            u = c.unit
            if c.nums[0] != 6 or not any(g.pred(v) for v in range(u.hp + 1, max(u.hp_max, u.hp + 1) + 1)):
                return {"unsupported": "no order changes this parameter in the wanted direction"}
            if not any(spells.known_mask(m) >> HEAL_SPELL & 1 for m in party):
                return {"unsupported": "no unit of the party knows Heal"}
            return {"cast": (HEAL_SPELL, u), "cell": (u.x, u.y), "ok": 3}
        if k == "take_sack":
            cell = (n[0] & 0xFF, n[1] & 0xFF)
            return {"cell": cell, "pickup": cell} if g.pred(0) else {"unsupported": "the check wants a sack on the cell"}
        if k in ("reach_point", "reach_area", "reach_cell") and c.unit is not None and c.unit.id not in mine and c.unit.owner != self.pid:
            via = self.script_moves(world, g, [c.unit])                 # a guide or an escort that only the script moves ("Orc to Orakul", map 103): make those triggers fire
            if via:
                return {"via": via}
            if not (c.unit.order in (8, 0x11) and getattr(c.unit, "leader", None) in mine):      # nothing moves it and it does not follow a hero (yet): a unit that joins the party when it is met and talked to ("Xara", map 63)
                return {"cell": (c.unit.x, c.unit.y), "ok": 1}           # so the party goes to the unit first; once it follows a hero (or is ours) the party walks on to the cell and the unit comes along
        if k in ("reach_point", "reach_point_any", "reach_area", "reach_cell", "carry_item_to"):
            if k == "carry_item_to" and not T._has_item(c.unit, c.item):
                return self.plan_item(world, g, party)
            cell = ((n[0] + n[2]) // 2, (n[1] + n[3]) // 2) if k == "reach_area" else (n[1], n[2]) if k == "reach_cell" else (n[0], n[1])
            ok = 0 if k in ("reach_area", "reach_cell") else self.reach(g)
            return {"cell": (cell[0] & 0xFF, cell[1] & 0xFF), "ok": ok} if ok >= 0 else {"unsupported": "distance 0 does not satisfy the pair"}
        if k == "bring_unit":
            ok = self.reach(g)
            if ok < 0:
                return {"unsupported": "distance 0 does not satisfy the pair"}
            if c.unit.id in mine or c.second.id in mine:
                far = c.second if c.unit.id in mine else c.unit
            else:                                                # two others: walk to the one farther from the party, then to the other (a unit that follows the hero when met comes along, map 30)
                via = self.script_moves(world, g, [c.unit, c.second])    # unless the script has a command that sends one of them (map 75: "Girl follows knight")
                if via:
                    return {"via": via}
                key = (c.unit.id, c.second.id)
                dist = lambda m: min(cheb(m.x, m.y, u.x, u.y) for u in party)
                far = next((m for m in (c.unit, c.second) if m.id == self.commit.get(key)), None) or max((c.unit, c.second), key=lambda m: (dist(m), m.id))
                escort = [m for m in (c.unit, c.second) if m.order in (8, 0x11) and getattr(m, "leader", None) in mine]      # defend / follow order on a hero of the party (map 75: "Girl follows knight")
                if escort:
                    far = c.second if escort[0] is c.unit else c.unit               # it comes along: walk to the other one and stay there
                elif dist(far) <= 3:                               # met: now the other one
                    far = c.second if far is c.unit else c.unit
                self.commit[key] = far.id
            return {"cell": (far.x, far.y), "ok": max(ok, 1)}
        if k == "carry_item":
            return self.plan_item(world, g, party)
        if k == "switch":
            return {"cell": (c.building.x, c.building.y), "ok": 1, "use": c.building.id}
        return {"unsupported": "no orders for %s" % g.name}

    def hint(self, world, party):
        """The nearest place the script names (the point of a distance / circle check, a sack cell) that nobody has seen yet: where a briefing would send the party to look; None when there is none."""
        cx, cy = sum(u.x for u in party) // len(party), sum(u.y for u in party) // len(party)
        pts = [(c.nums[0] & 0xFF, c.nums[1] & 0xFF) for c in world.script.checks if c.type in (3, 7, 14, 16) and c.nums[0] | c.nums[1]]
        pts = [q for q in pts if not self.explored(world, *q)]
        return min(pts, key=lambda q: (cheb(q[0], q[1], cx, cy), q)) if pts else None

    def script_moves(self, world, g, units):
        """The triggers that send one of `units` somewhere (group commands not run yet), when working towards them gives something to do: `[]` otherwise."""
        via = G.movers(world.script, units, skip=(g.trigger,))
        if via and G.goals_toward(world, world.script, via)[1]:
            return via
        return []

    def plan_item(self, world, g, party):
        """A quest item the pack of a unit has to hold: a sack on the ground that has it (explored), else the unit that carries it."""
        c = g.check
        if c.unit.id not in {u.id for u in party}:
            return {"unsupported": "the item is for a unit the player does not command"}
        for giver in party:                                      # a hero of the party has it: drop it and let the unit that needs it pick it up (map 72: the rune is for Dina)
            if giver.id != c.unit.id and giver.human and c.item in [k & 0xFFFF for k in giver.carried]:
                return {"cell": (giver.x, giver.y), "ok": 1, "transfer": (giver, c.unit, c.item), "who": c.unit}
        for p in world.items.values():
            if c.item in [code & 0xFFFF for code in p.codes] and self.explored(world, p.x, p.y):
                return {"cell": (p.x, p.y), "pickup": (p.x, p.y), "carrier": c.unit}
        holders = [u for u in world.units.values() if u.owner != self.pid and u.hp > 0 and u.state != DEAD and c.item in [k & 0xFFFF for k in u.carried]]
        if holders:
            return {"attack": holders}
        via = G.givers(world.script, c.item)                    # the script hands it over when some trigger fires: work towards that trigger
        return {"via": via} if via else {"search": "no sack, no carrier and no trigger gives item %#x yet: look round" % c.item}

    def rule_goal(self, world, party, free, foes):
        script = world.script
        if self.fighting and free:                               # the others fight: the party waits for them instead of walking on alone
            free.clear()
            return []
        if script is None:
            return self.rule_explore(world, party, free, None)
        t, goals, _ = G.next_goals(world, script)
        self.keep = {u.id for u in G.keep_alive(script, t)} if t is not None else set()
        key = (t.position, tuple(g.pair for g in goals)) if t is not None else None
        if key != self._goal_key:
            self._goal_key, self.goal_events = key, self.goal_events + 1
            self.best = self.explore_to = None
            self.say(world, "goal", "%s" % ("; ".join(g.name for g in goals) or "none"))
        unsupported = []
        self._chain = []
        out = self.pursue(world, party, free, foes, goals, unsupported, 0)
        if tuple(self._chain) != self._chain_said:
            self._chain_said = tuple(self._chain)
            for line in self._chain:
                self.say(world, "goal", line)
        if out is not None:
            return out
        text = "; ".join(unsupported)
        self.unsupported = (text, self.unsupported[1] + 1 if self.unsupported[0] == text else 1) if text else ("", 0)
        if self.unsupported[1] >= PATIENCE and not self.stuck:          # not a value the script has not refreshed yet (a pass runs every 16 ticks)
            self.stuck = text
            self.say(world, "stuck", self.stuck)
        return self.rule_explore(world, party, free, None)

    def pursue(self, world, party, free, foes, goals, unsupported, depth):
        """The orders of the first goal that gives some; a goal that the script fulfils through other triggers (`via`) is followed into theirs (at most 8 deep)."""
        for g in sorted(goals, key=lambda g: g.kind in POSITIONAL):             # what stays true once done first: a position is lost again by walking to the next goal
            p = self.plan(world, g, party)
            if "unsupported" in p:
                unsupported.append("%s: %s" % (g.name, p["unsupported"]))
                continue
            if "search" in p:                                    # nothing known yet: the item may lie in the part of the map nobody has seen; the places the script names come first
                out = self.rule_explore(world, party, free, self.hint(world, party))
            elif "via" in p:
                t, sub, _ = G.goals_toward(world, world.script, p["via"])
                if sub:
                    self._chain.append("%s: through trigger %d: %s" % (g.name, t.position, "; ".join(x.name for x in sub)))
                out = self.pursue(world, party, free, foes, sub, unsupported, depth + 1) if sub and depth < 8 else []
            else:
                out = self.act(world, party, free, foes, p)
            if out is not None:
                return out
        return None

    def act(self, world, party, free, foes, p):
        """Orders for the free units towards one goal; None when the goal gives nothing to do (its targets are gone)."""
        out = []
        if "wait" in p:
            return []
        units = [free[i] for i in sorted(free)]
        cell = p.get("cell")
        if "attack" in p:
            targets = [m for m in p["attack"] if m.state != DEAD]          # a body at HP 0..-9 is still a target the script counts (combat.md 12.1: it is removed at HP <= -10)
            if not targets or not units:
                return None
            ref = (sum(u.x for u in units) // len(units), sum(u.y for u in units) // len(units))
            targets.sort(key=lambda m: (cheb(m.x, m.y, *ref), m.id))
            seen = [m for m in targets if self.seen(world, m)]
            if seen:
                m = seen[0]
                for u in units:
                    out += self.select_spell(world, u, m)
                idle = [u for u in units if combat.can_order_attack(world, u, m) and not (u.mode_attack and u.target == m.id or self.recent(world, u, ("attack", m.id)))]
                if idle:
                    out.append(C.AttackUnit(self.pid, tuple(u.id for u in idle), m.id))
                    self.give(world, idle, ("attack", m.id))
                    self.say(world, "goal", "attack the goal target %#x" % m.id)
                free.clear()
                return out
            cell = (targets[0].x, targets[0].y)               # the briefing's hint where the target is; it is attacked when it is in sight
        if cell is None or not units:
            return None
        if "cast" in p:
            spell, tgt = p["cast"]
            sp = world.spell_table.get(spell) if world.spell_table is not None else None
            for h in units:
                if sp is not None and spells.known_mask(h) >> spell & 1 and h.mana >= sp.mana_cost and not h.mode_cast and h.cast is None \
                        and not self.recent(world, h, ("cast", tgt.id)):
                    out.append(C.CastSpell(self.pid, (h.id,), spell, target_id=tgt.id))
                    self.give(world, [h], ("cast", tgt.id))
                    free.pop(h.id)
                    self.say(world, "goal", "unit %#x casts spell %d on %#x" % (h.id, spell, tgt.id))
                    units = [u for u in units if u.id != h.id]
                    break
        if "transfer" in p:
            return self.transfer(world, free, units, *p["transfer"])
        hero = p.get("carrier") or next((u for u in units if u.human), None)
        if p.get("carrier") is not None:
            self.errand = (p["carrier"].id, world.tick)                  # the unit that has to fetch the item: the fight rule leaves it to the errand unless a foe is close
        if self.tries.get(cell, 0) >= TRIES and world.tick - self.tried.get(cell, 0) >= RETRY:      # the sack of a goal is tried again after a while (a unit standing on the cell blocked the first tries)
            self.tries[cell] = 0
        if "pickup" in p and hero is not None:                   # a unit of the party that stands on the sack's cell (the hero that dropped the item there) keeps the carrier off it for ever: it steps aside
            taken, aside = set(), []
            for u in units:
                if u is not hero and (u.x, u.y) == tuple(cell) and u.id in free and not self.busy(u) and u.order != gear.PICK_ORDER:      # an idle one: the unit that takes the sack itself (the loot rule) stays
                    c = self.aside(world, cell, taken)
                    if c is not None and not self.recent(world, u, ("move", c)):
                        taken.add(c)
                        aside.append((u, c))
            if aside:
                for u, c in aside:
                    free.pop(u.id)
                    self.give(world, [u], ("move", c))
                    self.say(world, "goal", "unit %#x steps off the sack's cell to %s" % (u.id, c))
                return [C.MoveUnits(self.pid, (u.id,), c) for u, c in aside]
        if "pickup" in p and hero is not None and hero.id in free and not self.busy(hero) and world.items_at(*cell) and self.tries.get(cell, 0) < TRIES \
                and not self.recent(world, hero, ("pickup", cell)):          # the order starts at the next group pass: not counted twice before it has begun
            self.tries[cell] = self.tries.get(cell, 0) + 1
            self.tried[cell] = world.tick
            self.give(world, [hero], ("pickup", cell))
            free.pop(hero.id)
            self.say(world, "goal", "unit %#x takes the sack at %s" % (hero.id, cell))
            return [C.PickUp(self.pid, (hero.id,), cell)]
        if "pickup" in p and hero is not None and hero.id in free and (hero.order == gear.PICK_ORDER or hero.mode_loot or hero.mode_pick or self.recent(world, hero, ("pickup", cell))):
            free.pop(hero.id)                                    # on its way to the sack by the pickup order: a move order to the same cell would end it as a plain walk
            units = [u for u in units if u is not hero]
        if "use" in p and hero is not None and hero.id in free and cheb(hero.x, hero.y, *cell) <= 4 and not self.busy(hero) and world.tick - self.last_use >= 64:
            self.last_use = world.tick
            free.pop(hero.id)
            self.say(world, "goal", "unit %#x uses object %d" % (hero.id, p["use"]))
            return [C.UseStructure(self.pid, (hero.id,), p["use"])]
        if self.best_cell != tuple(cell):                        # a new place to go (the other unit of a bring goal): the old closest approach says nothing about it
            self.best, self.best_cell = None, tuple(cell)
        if "pickup" in p and hero is not None:                   # the carrier fetches the sack alone: a unit standing on its cell would keep the carrier off it
            units = [u for u in units if u is hero or cheb(u.x, u.y, hero.x, hero.y) > 6]
            if not units:
                return out
        if self.explore_to is not None and world.tick - self.explore_to[1] >= ORDER_AGE and (world.tick - self.explore_to[1] >= EXPLORE_MAX or not any(self.busy(u) for u in units)):
            self.explore_to = self.best = None              # the walk is over: the closest approach of an earlier visit (route 4 of map 42, a long way back) can no longer be beaten from here and
                                                            # would send the party exploring for ever, so the walk to the goal is timed afresh from where the party stands
        far = self.remaining(world, party, cell)
        near = min(cheb(u.x, u.y, *cell) for u in party)
        if self.best is None or far <= self.best_route - ROUTE_GAIN or near < self.best_near:      # closer in a straight line, or clearly closer by the route (a winding way)
            self.best, self.best_near, self.best_route = (far, world.tick), near if self.best is None else min(near, self.best_near), far if self.best is None else min(far, self.best_route)
        elif world.tick - self.best[1] >= STALL and not foes:
            return self.rule_explore(world, party, free, cell)
        if self.explore_to is not None and world.tick - self.explore_to[1] < EXPLORE_MAX and any(self.busy(u) for u in units):
            free.clear()
            return []
        ok = p.get("ok", 1)
        go = [u for u in units if cheb(u.x, u.y, *cell) > ok or "attack" in p]
        new = [u for u in go if not self.recent(world, u, ("move", cell)) and (self.dest.get(u.id) != cell or not self.busy(u))]
        if new:
            out.append(C.MoveUnits(self.pid, tuple(u.id for u in new), cell))
            self.give(world, new, ("move", cell))
            for u in new:
                self.dest[u.id] = cell
            self.say(world, "goal", "units %s go to %s" % (",".join("%#x" % u.id for u in new), cell))
        for u in go:
            free.pop(u.id)
        return out

    @staticmethod
    def aside(world, cell, taken=()):
        """The nearest free walkable cell 2 or 3 cells from `cell` (not one of `taken`, no live unit on it); None when there is none."""
        walk = world.walkable(1)
        h, w = walk.shape
        busy = {(u.x, u.y) for u in world.units.values() if u.hp > 0}
        for r in (2, 3):
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    c = (cell[0] + dx, cell[1] + dy)
                    if max(abs(dx), abs(dy)) == r and 0 <= c[0] < w and 0 <= c[1] < h and walk[c[1], c[0]] and c not in busy and c not in taken:
                        return c
        return None

    def remaining(self, world, party, cell):
        """How far the party still has to go to `cell`: the length of the static route of its nearest unit (the planner the move order uses, units ignored), so a way
        that winds away from the goal first still counts as coming closer (map 90: 196 steps for 70 cells); the straight distance when no route is found.
        Planned every `ROUTE_EVERY` ticks, in between the last answer holds."""
        if self._route is not None and self._route[0] == cell and world.tick - self._route[1] < ROUTE_EVERY:
            return self._route[2]
        best = None
        grid = None
        for u in party:
            if grid is None:
                grid = path_grid(world, u.move_type)
            r = plan_static(grid, (u.x, u.y), tuple(cell), size=unit_size(u), walker=u.move_type == 1, human=True)
            if r.found and (best is None or len(r.cells) < best):
                best = len(r.cells)
        far = best if best is not None else min(cheb(u.x, u.y, *cell) for u in party)
        self._route = (cell, world.tick, far)
        return far

    def transfer(self, world, free, units, giver, taker, code):
        """An item from the pack of one hero into the pack of another, by the commands a player has: the giver drops it on its cell, the taker walks there and picks the sack up."""
        pile = next((p for p in world.items.values() if code in [k & 0xFFFF for k in p.codes] and cheb(p.x, p.y, giver.x, giver.y) <= 2), None)
        if pile is not None:
            if taker.id in free and not self.busy(taker) and not self.recent(world, taker, ("take", pile.id)):
                free.pop(taker.id)
                self.give(world, [taker], ("take", pile.id))
                self.say(world, "goal", "unit %#x takes the dropped item at (%d, %d)" % (taker.id, pile.x, pile.y))
                return [C.PickUp(self.pid, (taker.id,), (pile.x, pile.y))]
            return []
        if cheb(giver.x, giver.y, taker.x, taker.y) > 3:
            if taker.id in free and not self.recent(world, taker, ("move", (giver.x, giver.y))):
                free.pop(taker.id)
                self.give(world, [taker], ("move", (giver.x, giver.y)))
                self.say(world, "goal", "unit %#x walks to %#x to take an item" % (taker.id, giver.id))
                return [C.MoveUnits(self.pid, (taker.id,), (giver.x, giver.y))]
            return []
        i = next((i for i, it in enumerate(self.backpack(world, giver)) if it.code & 0xFFFF == code), None)
        if i is None or giver.id not in free or self.recent(world, giver, ("drop", code)):
            return []
        free.pop(giver.id)
        self.give(world, [giver], ("drop", code))
        self.reserved[(giver.x, giver.y)] = world.tick + 400
        self.say(world, "goal", "unit %#x drops pack %d" % (giver.id, i))
        return [C.MoveItem(self.pid, giver.id, gear.KIND_PACK, gear.KIND_GROUND, i, giver.x | giver.y << 8, 1)]

    # --- 5. explore -------------------------------------------------------------------------------------------------------------------------------

    def rule_explore(self, world, party, free, toward):
        """The nearest cell of the border of the explored area (leaning towards `toward`, the goal cell, when there is one); the free units walk there."""
        units = [free[i] for i in sorted(free)]
        if not units or world.fog is None:
            return []
        if self.explore_to is not None and world.tick - self.explore_to[1] < EXPLORE_MAX and any(self.busy(u) for u in units):
            free.clear()
            return []
        known = (world.fog & V.EXPLORED) != 0
        walk = world.walkable(1)
        edge = np.zeros_like(known)
        edge[1:-1, 1:-1] = known[1:-1, 1:-1] & ~(known[:-2, 1:-1] & known[2:, 1:-1] & known[1:-1, :-2] & known[1:-1, 2:]) & walk[1:-1, 1:-1]
        ys, xs = np.nonzero(edge)
        if not len(xs):
            return []
        cx, cy = sum(u.x for u in units) // len(units), sum(u.y for u in units) // len(units)
        cost = np.maximum(np.abs(xs - cx), np.abs(ys - cy)).astype(np.int64)
        sums = np.pad((~known & walk).astype(np.int32).cumsum(0).cumsum(1), ((1, 0), (1, 0)))        # a frontier next to a large unexplored stretch is worth a longer walk
        h, w = known.shape
        y0, y1, x0, x1 = np.maximum(ys - EXPLORE_BOX, 0), np.minimum(ys + EXPLORE_BOX + 1, h), np.maximum(xs - EXPLORE_BOX, 0), np.minimum(xs + EXPLORE_BOX + 1, w)
        cost = cost - (sums[y1, x1] - sums[y0, x1] - sums[y1, x0] + sums[y0, x0]) // EXPLORE_GAIN
        if toward is not None:
            cost = cost + np.maximum(np.abs(xs - toward[0]), np.abs(ys - toward[1]))
        cell = None
        for j in np.argsort(cost, kind="stable")[:600]:
            c = (int(xs[j]), int(ys[j]))
            if c not in self.visited and cheb(c[0], c[1], cx, cy) > 3:
                cell = c
                break
        if cell is None:
            self.visited.clear()
            return []
        self.visited.add(cell)
        self.explore_to = (cell, world.tick)
        if self.best is not None:
            self.best = (self.best[0], world.tick)
        self.say(world, "explore", "the party explores towards %s" % (cell,))
        for u in units:
            self.dest[u.id] = cell
            free.pop(u.id)
        return [C.MoveUnits(self.pid, tuple(u.id for u in units), cell)]
