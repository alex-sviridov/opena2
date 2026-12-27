"""The monkey: seeded random valid commands of every class but `Cheat` (playtest design 2).

Valid = what the client can send: the player's own living units, a target that exists, a cell inside the map, an item slot / pack index that exists, a spell
the unit has.  The monkey's dice are its own `random.Random`, never `World.rng`; the same seed and the same world give the same commands.  Interface of a
player: `commands(world) -> list` (called every tick, the player decides when to act)."""

import random

from engine.sim import commands as C
from engine.sim import gear
from engine.world import DEAD

PERIOD = 8                      # ticks between two actions (the bot decides every 8 ticks too)
WEIGHTS = (("move", 30), ("attack", 14), ("select", 6), ("stop", 3), ("guard", 2), ("stand", 2), ("pickall", 4), ("retreat", 2), ("retreat_mode", 1),
           ("swarm", 3), ("formation", 1), ("autocast", 1), ("autospell", 1), ("cast", 10), ("scroll", 2), ("pickup", 5), ("moveitem", 8),
           ("dropgold", 1), ("defend", 3), ("use", 4))


class Monkey:
    def __init__(self, seed, player_id=1, period=PERIOD):
        self.rng = random.Random(seed * 1000003 + 17)
        self.pid, self.period = player_id, period
        self.names = [n for n, w in WEIGHTS for _ in range(w)]

    # --- the world's view -------------------------------------------------------------------------------------------------------------------------

    def own(self, world):
        return [u for u in world.units.values() if u.owner == self.pid and u.hp > 0 and u.state != DEAD]

    def cell(self, world, near=None):
        """A cell inside the playable window (8-cell border), half of them close to a unit."""
        r, b = self.rng, 8
        if near is not None and r.random() < 0.5:
            x, y = near.x + r.randint(-12, 12), near.y + r.randint(-12, 12)
            return min(max(x, b), world.width - b - 1), min(max(y, b), world.height - b - 1)
        return r.randint(b, world.width - b - 1), r.randint(b, world.height - b - 1)

    def group(self, own):
        k = self.rng.randint(1, len(own))
        return tuple(sorted(u.id for u in self.rng.sample(own, k)))

    # --- the actions ------------------------------------------------------------------------------------------------------------------------------

    def commands(self, world):
        if world.tick % self.period or self.rng.random() < 0.15:
            return []
        own = self.own(world)
        if not own:
            return []
        out = getattr(self, "do_" + self.rng.choice(self.names))(world, own)
        return [out] if out is not None else []

    def do_move(self, world, own):
        ids = self.group(own)
        return C.MoveUnits(self.pid, ids, self.cell(world, world.units[ids[0]]))

    def do_select(self, world, own):
        return C.SelectUnits(self.pid, self.group(own), toggle=self.rng.random() < 0.3)

    def do_attack(self, world, own):
        rel = world.players[self.pid].relations                # the attack cursor shows over units at war with the player (relation bit 1) only
        foes = [u for u in world.units.values() if u.owner != self.pid and u.hp > 0 and u.state != DEAD and u.owner <= len(rel) and rel[u.owner - 1] & 1]
        return C.AttackUnit(self.pid, self.group(own), self.rng.choice(foes).id) if foes else None

    def do_stop(self, world, own):
        return C.Stop(self.pid, self.group(own))

    def do_guard(self, world, own):
        return C.Guard(self.pid, self.group(own))

    def do_stand(self, world, own):
        return C.StandStill(self.pid, self.group(own))

    def do_pickall(self, world, own):
        return C.PickAll(self.pid, self.group(own))

    def do_retreat(self, world, own):
        return C.Retreat(self.pid, self.group(own))

    def do_retreat_mode(self, world, own):
        return C.SetRetreatMode(self.pid, self.rng.randint(0, 2))

    def do_swarm(self, world, own):
        ids = self.group(own)
        return C.Swarm(self.pid, ids, self.cell(world, world.units[ids[0]]))

    def do_formation(self, world, own):
        return C.SetFormation(self.pid, self.rng.randint(0, 2))

    def do_autocast(self, world, own):
        return C.SetAutoCast(self.pid, self.rng.randint(0, 0x3F))

    def do_autospell(self, world, own):
        from engine.sim import spells
        u = self.rng.choice(own)
        known = [n for n in range(1, 30) if spells.known_mask(u) >> n & 1]
        return C.SetAutoSpell(self.pid, u.id, self.rng.choice(known)) if known else None

    def do_cast(self, world, own):
        from engine.sim import spells
        casters = [(u, n) for u in own for n in range(1, 30) if spells.known_mask(u) >> n & 1]
        if not casters or world.spell_table is None:
            return None
        u, n = self.rng.choice(casters)
        spell = world.spell_table.get(n)
        if spell is None:
            return None
        if spell.target == 2:                               # a cell cast
            return C.CastSpell(self.pid, (u.id,), n, cell=self.cell(world, u))
        near = [v for v in world.units.values() if v.hp > 0 and v.state != DEAD and abs(v.x - u.x) <= 14 and abs(v.y - u.y) <= 14]
        return C.CastSpell(self.pid, (u.id,), n, target_id=self.rng.choice(near).id) if near else None

    def do_scroll(self, world, own):
        from engine.sim import spells
        packs = [(u, i) for u in own for i, it in enumerate(u.pack) if it.mods and it.mods[0][0] == spells.CAST_SPELL_MOD]
        if not packs:
            return None
        u, i = self.rng.choice(packs)
        near = [v for v in world.units.values() if v.hp > 0 and v.state != DEAD and abs(v.x - u.x) <= 14 and abs(v.y - u.y) <= 14]
        if self.rng.random() < 0.5 and near:
            return C.CastScroll(self.pid, u.id, i, target_id=self.rng.choice(near).id)
        return C.CastScroll(self.pid, u.id, i, cell=self.cell(world, u))

    def do_pickup(self, world, own):
        piles = list(world.items.values())
        if not piles:
            return None
        p = self.rng.choice(piles)
        return C.PickUp(self.pid, (self.rng.choice(own).id,), (p.x, p.y))

    def do_moveitem(self, world, own):
        heroes = [u for u in own if u.human]
        if not heroes:
            return None
        u = self.rng.choice(heroes)
        r = self.rng                                        # reads only: `move_item` builds the loadout itself (a lazy edit here would not be in the session)
        src = r.choice((gear.KIND_SLOT, gear.KIND_PACK, gear.KIND_PACK, gear.KIND_GROUND))
        dst = r.choice((gear.KIND_SLOT, gear.KIND_PACK, gear.KIND_GROUND))
        if src == gear.KIND_SLOT:
            full = [i for i, it in enumerate(u.equipment) if getattr(it, "code", 0)] or list(range(gear.SLOT_COUNT))      # no loadout built yet: any slot
            si = r.choice(full)
        elif src == gear.KIND_PACK:
            if not u.pack:
                return None
            si = r.randrange(len(u.pack))
        else:
            si = 0
        if dst == gear.KIND_GROUND:
            di = (u.x + r.randint(-3, 3)) & 0xFF | ((u.y + r.randint(-3, 3)) & 0xFF) << 8
        else:
            di = r.randint(0, len(u.pack))
        count = r.randint(1, max(1, u.pack[si].count)) if src == gear.KIND_PACK else 1
        return C.MoveItem(self.pid, u.id, src, dst, si, di, count)

    def do_dropgold(self, world, own):
        gold = world.players[self.pid].gold
        if gold <= 0:
            return None
        u = self.rng.choice(own)
        return C.DropGold(self.pid, (u.id,), self.rng.randint(1, gold), self.cell(world, u))

    def do_defend(self, world, own):
        if len(own) < 2:
            return None
        who = self.rng.choice(own)
        return C.Defend(self.pid, (who.id,), self.rng.choice([u for u in own if u is not who]).id)

    def do_use(self, world, own):
        objs = [o for o in world.objects.values() if o.kind == "structure"]
        if not objs:
            return None
        return C.UseStructure(self.pid, (self.rng.choice(own).id,), self.rng.choice(objs).id)
