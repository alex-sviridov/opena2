"""`playtest --party fit`: the party a player would plausibly bring to map N (design 9).

A fresh party (one level-20 fighter, no gold) loses a late map in minutes and says nothing about what is on it.  Here the campaign is chained in unlock order
(`campaign.run_chain`, the objective run as the driver), and before every mission the party is brought to what a player has at that point:

* roster, joined heroes, the mercenaries of the inns and the script's rewards: as the chain carries them (`CampaignGame`).
* XP and gold: the oracle kills only what the script needs and fights nothing, so the chain alone earns none.  DECISION (an UPPER BOUND, not a measurement of a
  player): every hostile unit of a finished mission pays its experience (the hit credit and the kill credit of `sim.xp`, through `xp.award`: Mind scaling, the
  repeat-kill list, the off-school cut), the victims taken in turn by the heroes, a fighter in its weapon school, a mage in its best school; the gold is the
  EXPECTED loot gold of those units (`gold_chance` percent of `gold_base + spread / 2`) plus the gold of the sacks on the map.  Loot items are left out.
* gear and spells: bought in the towns that are open at that point from the stock their shops really generate (`shop.Stock.generate`, the table of `Campaign.shop`), through the shop
  window's own model (`shop.ShopState`: table, Buy, the doll's drop = `gear.put`), by one rule in two passes.  First each hero in turn gets an equal share of the gold that is left, then
  each gets all of what is left (an item dearer than a share still helps whoever wears the worst in its slot).  A hero buys, again and again, the dearest of the slot winners: for every slot
  the best piece that he can use and that beats what he wears there (a fighter's weapon by damage, everything else by price, which is the exe's own number: base x material x quality +
  effects), a weapon being of his best school, a shield only while his weapon is one-handed, an armour slot, a book of a spell a mage does not know.  What it replaces is sold.  A two-handed
  weapon is not bought.  What is left of the gold buys healing potions (5 a hero at most).  No number depends on a map; nothing is added to a stat.  The attribute potions (Body, Reaction,
  Mind, Spirit) are not in any shop (`itemgen.STOCK_POTIONS`), so Body stays what the character generator gave (progression.md 3.1).

The party of map N is the state before N (after the shop of the visit that precedes it).  Maps the chain does not play (the other classes' slots, 51, 83) take the party of
the map in the same slot (`SIBLING`).  Deterministic: the chain, the shop stocks and the order of everything derive from the seed.  Nothing here is stored in the repo; a batch
builds the parties once (`prepare`) before it forks, a session keeps the world as `start.sav` and replays without this module.
"""

import hashlib
from types import SimpleNamespace

from allods2.formats import itemdefs as idefs
from allods2.formats import itemgen
from engine import campaign as CG
from engine import objective as O
from engine import shop as P
from engine.sim import campaign as C
from engine.sim import combat, gear, spells, xp as XP
from engine.ui import pack as UP

POTIONS = 5                         # healing potions a hero is bought at most
SIBLING = {75: 74, 76: 74, 77: 74, 85: 84, 86: 84, 87: 84, 94: 93, 95: 93, 96: 93, 81: 82, 51: 52, 83: 84}      # not on the chain of a male fighter: the party of the map in the same slot
HERO = "MF"

_CACHE = {}                         # (seed, hero, install) -> {map number: snapshot bytes}


# --- experience and gold: the upper bound ------------------------------------------------------------------------------------------------------------

def hostile_units(world):
    """The living units of a mission that the human may kill for experience: owned by a player at war with him, not summoned, with a template, in the order of their ids."""
    human = CG.CampaignGame._human(world)
    out = [u for u in world.units.values() if u.owner != human.id and u.hp > 0 and not u.behaviour & 8 and u.stats is not None and O.at_war(world, human.id, u.owner)]
    return sorted(out, key=lambda u: u.id)


def attack_spheres(world, hero):
    """The spheres (1..5) of the damage spells a mage knows: what he casts at a foe (the bot's rule `select_spell`, a player's habit), so what a kill pays him is shared among them."""
    known = spells.known_mask(hero)
    out = []
    for n in range(1, 30):
        sp = world.spell_table.get(n) if known >> n & 1 else None
        if sp is not None and sp.targets_unit and sp.defensive != 1 and sp.damage_max > 0 and 0 < sp.sphere < 6 and sp.sphere not in out:
            out.append(sp.sphere)
    return sorted(out)


def credit_kill(world, hero, victim, k=0):
    """What killing `victim` pays `hero`: the hit credit (`xp.damage_credit`: `0.5 xp + 1` over the victim's whole HP) and the kill credit (`0.5 xp`), both through `xp.award`; a
    fighter earns in his weapon's school, a mage in the sphere of the spell that kills (`xp.damage_credit` with the spell number, and `xp.kill_credit` after a spell kill: both halves go to the sphere): the spheres of his damage spells in turn (`k` = the victim's number), his best school when he has none.  The repeat-kill list is
    advanced as `xp.kill_credit` does."""
    xp = victim.stats.get("xp", 0)
    school = 0
    if combat.combat_stats(world, hero).mage:
        spheres = attack_spheres(world, hero)
        school = spheres[k % len(spheres)] if spheres else hero.best_school
    XP.award(world, hero, int(0.5 * xp + 1), school, victim)
    XP.award(world, hero, int(0.5 * xp), school, victim)
    for e in hero.kill_list:
        if e[0] == victim.server_id:
            e[1] += 1
            return
    if len(hero.kill_list) >= XP.KILL_LIST:
        hero.kill_list.pop(0)
    hero.kill_list.append([victim.server_id, 1])


def expected_gold(u):
    """The loot gold a unit leaves on average (`death.drop_loot`: `rand(100) < chance`, then `base + rand(spread)`); a human leaves none in gold."""
    if u.human:
        return 0.0
    st = u.stats
    return st.get("gold_chance", 0) * (st.get("gold_base", 0) + (max(st.get("gold_spread", 1), 1) - 1) / 2) / 100.0


def credit_mission(game, world):
    """The upper bound of one finished mission: the experience of every hostile unit to the heroes in turn, the gold of the loot and of the sacks to the party.  Returns `(units, xp, gold)`."""
    human = game._human(world)
    heroes = sorted((u for u in world.units.values() if CG.is_hero(u, human)), key=lambda u: u.id)
    victims = hostile_units(world)
    gold = sum(p.gold for p in world.items.values()) + sum(expected_gold(u) for u in victims)
    for i, v in enumerate(victims):
        if heroes:
            credit_kill(world, heroes[i % len(heroes)], v, i // len(heroes))
    human.gold += int(gold)                             # the mission's world: `carry_over` moves it to the campaign
    return len(victims), sum(v.stats.get("xp", 0) for v in victims), int(gold)


# --- the shop ------------------------------------------------------------------------------------------------------------------------------------------

def wear_slot(table, item, mage, school=0):
    """What an item would do for a hero: the slot key, 1 weapon, 2 shield, 3..12 an armour slot, `("book", spell)` for a book; None when the hero cannot use it or the rule does not
    buy it (a fighter's weapon of another school than his best: its skill would be low, a two-handed weapon, scrolls, potions, quest items)."""
    r = gear.resolve(table, item)
    if r is None:
        return None
    d = r.defn
    if d.kind == idefs.SPECIAL:
        t = UP.teach_spell(item)
        return ("book", t) if t and d.subtype == gear.BOOK and mage else None
    if not d.can_use(mage):
        return None
    if d.kind == idefs.WEAPON:
        return None if d.fields.get("two_handed") == 2 or (not mage and d.fields.get("attack_type") != school) else gear.SLOT_WEAPON
    if d.kind == idefs.SHIELD:
        return gear.SLOT_SHIELD
    slot = gear.armour_slot(r)
    return slot if 3 <= slot <= gear.SLOT_COUNT else None


def score(table, item, slot, mage, price):
    """How good an item is in its slot: a fighter's weapon by its damage (`ItemStats` after material and quality, plus the enchantments that add damage: kinds 43 / 49 and the elemental
    44..48 with half their spread), because the price of a magic dagger can pass that of a plain long sword; everything else by price (the exe's own sum of the pieces' costs)."""
    if slot != gear.SLOT_WEAPON or mage:
        return price
    r = gear.resolve(table, item)
    bonus = sum(e.value + (getattr(e, "spread", 0) or 0) / 2 if e.kind in idefs.ELEMENT_DAMAGE else e.value for e in r.effects if e.kind in (idefs.STAT_DAMAGE, idefs.STAT_DAMAGE_BONUS) + idefs.ELEMENT_DAMAGE)
    return r.stats.damage_min + r.stats.damage_spread / 2 + bonus


def best_upgrade(st, budget):
    """The item the shown hero buys next: on the open shelves, for each slot the best piece that he can use, that costs at most `budget` and is better than what he wears there
    (`score`: a fighter's weapon by damage, the rest by price; a book: any unknown spell), and of those slot winners the dearest.  `(shelf, index, item, slot)` or None."""
    mage, state = st.hero_is_mage(), st.entry().state
    worn = st.bag().slots()
    known = state.spellbook or spells.known_mask(state)
    two_handed = gear.SLOT_WEAPON in worn and gear._two_handed(SimpleNamespace(item_table=st.table), worn[gear.SLOT_WEAPON])      # a shield would push such a weapon out of its hands
    winners = {}                                                                                  # slot -> (score, price, shelf, index, item)
    for s, shelf in enumerate(st.stock.shelves):
        if not st.shelf_open(s):
            continue
        for i, it in enumerate(shelf):
            if not it.count:
                continue
            price = st.price(it)
            slot = wear_slot(st.table, it, mage, state.best_school) if 0 < price <= budget else None
            if slot is None:
                continue
            if slot == gear.SLOT_SHIELD and two_handed:
                continue
            if isinstance(slot, tuple):
                if known >> slot[1] & 1:
                    continue
                now = 0
                sc = price
            else:
                now = score(st.table, worn[slot], slot, mage, st.price(worn[slot])) if slot in worn else 0
                sc = score(st.table, it, slot, mage, price)
            if sc > now and (slot not in winners or (sc, price) > winners[slot][:2]):
                winners[slot] = (sc, price, s, i, it)
    if not winners:
        return None
    slot = max(winners, key=lambda k: (winners[k][1], str(k)))
    return winners[slot][2:] + (slot,)


def buy_one(st, shelf, index):
    """One piece from a shelf over the table and the Buy button; returns the pack index it landed on (the last equal item), or None when nothing was bought."""
    before = st.gold
    if not st.pick(P.KIND_SHELF + shelf, index):
        return None
    st.drop(P.KIND_TABLE)
    st.buy()
    st.return_table()                   # a lot the gold did not cover goes back to its shelf
    if st.gold == before:
        return None
    return len(st.pack()) - 1 if st.pack() else None


def wear(st, item):
    """Drop the bought item, wherever the pack filed it, on the doll: the equip code of the shop window (`ShopState._equip` -> `gear.put`).  True when it left the pack."""
    pack = st.pack()
    for i in range(len(pack) - 1, -1, -1):
        if pack[i].code == item.code and pack[i].mods == item.mods:
            n = len(pack)
            if st.pick(P.KIND_PACK, i):
                st.drop(P.KIND_EQUIP)
            return len([p for p in st.pack() if p.code == item.code and p.mods == item.mods]) < len([p for p in pack if p.code == item.code and p.mods == item.mods]) or len(st.pack()) < n
    return False


def sell(st, item):
    """The Sell button for one piece of the shown hero's pack that equals `item`."""
    for i, p in enumerate(st.pack()):
        if p.code == item.code and p.mods == item.mods and st.pick(P.KIND_PACK, i):
            st.drop(P.KIND_TABLE)
            st.sell()
            return


def best_potion(st, budget):
    """The healing potion with the largest heal that the gold covers: `(shelf, index)` or None."""
    best = None
    for s, shelf in enumerate(st.stock.shelves):
        if not st.shelf_open(s):
            continue
        for i, it in enumerate(shelf):
            if not it.count or not 0 < st.price(it) <= budget or P.group_of(st.table, it) != itemgen.T_POTION:
                continue
            r = gear.resolve(st.table, it)
            heal = sum(e.value for e in r.effects if e.kind == gear.K_HEAL_HP) if r is not None else 0
            if heal > 0 and (best is None or heal > best[0]):
                best = (heal, s, i)
    return best[1:] if best else None


def potions_held(st):
    return sum(p.count for p in st.pack() if P.group_of(st.table, p) == itemgen.T_POTION)


def shop_visit(game, town, salt):
    """The party shops in one town: the stock of this visit from the town's table, the rule of the module docstring.  Returns the number of items bought."""
    table = game.assets.items()
    seed = int.from_bytes(hashlib.sha256(("%d %d %d" % (game.seed, salt, town)).encode()).digest()[:4], "little") & 0x7FFFFFFF
    return shop_stock(game, town, P.Stock.generate(table, game.camp.shop.get(town, []), itemgen.MsvcRng(seed or 1)), table)


def shop_stock(game, town, stock, table):
    """The rule of the module docstring on a given stock (the party's gold is `game.gold`): returns the number of items bought."""
    st = P.ShopState(game, town, stock, table)
    bought = 0
    for share_of in (lambda h: game.gold // (len(st.entries) - h), lambda h: game.gold):         # first each hero in turn an equal share of what is left, then the rest (an item dearer than a share) for whoever gains by it
        for h in range(len(st.entries)):
            st.hero = h
            share = share_of(h)
            spent = game.gold
            refused = set()
            for _ in range(64):
                pick = best_upgrade(st, share - (spent - game.gold))
                if pick is None:
                    break
                shelf, index, item, slot = pick
                if (item.code, item.mods) in refused:
                    break
                old = st.bag().slots().get(slot) if not isinstance(slot, tuple) else None
                if buy_one(st, shelf, index) is None:
                    break
                bought += 1
                if not wear(st, item):
                    refused.add((item.code, item.mods))     # bought but not worn (the equip rules refused it): not tried again
                elif old is not None:
                    sell(st, old)                           # the piece it replaced goes back to the shop (half its price)
    for _ in range(POTIONS):                            # what is left buys healing potions, one for each hero in turn
        for h in range(len(st.entries)):
            st.hero = h
            if potions_held(st) < POTIONS and (p := best_potion(st, game.gold)) is not None and buy_one(st, *p) is not None:
                bought += 1
    st.leave()
    return bought


def shop_all(game, salt):
    """Every open town, in the order of its number."""
    return sum(shop_visit(game, town, salt) for kind, town in sorted(game.camp.available) if kind == C.TOWN)


# --- the chain -----------------------------------------------------------------------------------------------------------------------------------------

def materialize(game, world):
    """Every hero of the list gets a carried state, as the exe's units exist from the creation call on: a hero that never stood on a map (just recruited) is built in the world
    `start_mission` made, the template's equipment strings become a real loadout, a spell book is the template's known spells.  `carry_over` captures them."""
    human = game._human(world)
    for u in world.units.values():
        if CG.is_hero(u, human):
            gear.ensure_loadout(world, u)
            if u.spellbook is None and u.mana_max > 0:
                u.spellbook = spells.known_mask(u)
    game.carry_over(world)


def chain(seed=1, hero=HERO, install=None, log=None):
    """The snapshots `{mission: bytes}` of the party before every mission the chain plays, and `{mission: row}` of what was measured there (`describe`)."""
    snaps, rows = {}, {}

    def probe(n, game, world):
        materialize(game, world)
        if game.roster:
            shop_all(game, n)
        world2, _ = game.start_mission(n)               # the party as the shop left it: the world the run will build
        snaps[n] = game.snapshot()
        rows[n] = describe(game, world2)
        units, xp, gold = credit_mission(game, world2)
        rows[n].update(foes_xp=xp, foes=units, loot=gold)
        game.carry_over(world2)
        if log:
            log(n, rows[n])

    CG.run_chain(install, hero=hero, seed=seed, log=lambda s: None, hire=lambda words, camp: [w & 0xFFFF for w in words if (w >> 28) & 7 == 1], probe=probe)
    return snaps, rows


def prepare(seeds, install=None, hero=HERO):
    """Build the parties of the seeds once (a batch, before it forks): the module's cache is inherited by the workers."""
    for seed in seeds:
        key = (seed, hero, install)
        if key not in _CACHE:
            _CACHE[key] = chain(seed, hero, install)[0]


def snapshot_of(name, seed, install=None, hero=HERO):
    """The campaign snapshot a map starts from (`CampaignGame.snapshot`), the mission made available when the chain never offers it."""
    prepare([seed], install, hero)
    snaps = _CACHE[(seed, hero, install)]
    n = int(name)
    base = n if n in snaps else SIBLING.get(n)
    if base not in snaps:
        raise KeyError("no fitted party for map %s" % name)
    return snaps[base], n


def fit_game(name, seed, install=None, hero=HERO):
    """The `CampaignGame` that starts map `name` with its fitted party."""
    blob, n = snapshot_of(name, seed, install, hero)
    game = CG.CampaignGame.from_snapshot(blob, install)
    if (C.MISSION, n) not in game.camp.available:
        game.camp.available.append((C.MISSION, n))
    return game


def build_fit(name, seed, install=None, vision=True):
    """`(world, assets, game)` of map `name` with the fitted party, the world as `play` builds it."""
    game = fit_game(name, seed, install)
    world, assets = game.start_mission(int(name), seed=seed, vision=vision)
    return world, assets, game


# --- what the party is ---------------------------------------------------------------------------------------------------------------------------------

def describe(game, world):
    """One row for the table: per hero its skills, HP, mana, damage per swing, to-hit skill, range, defence, absorption and spell count; the party's gold; the foes' defence and
    absorption (maximum and median of the hostile units that have an armour block)."""
    human = game._human(world)
    heroes = sorted((u for u in world.units.values() if CG.is_hero(u, human)), key=lambda u: u.id)
    rows = []
    for u in heroes:
        cs = combat.combat_stats(world, u)
        rec = cs.record
        rows.append(dict(name=u.stats.name, skills=u.skills[1:], hp=u.hp_max, mana=u.mana_max, dmg=rec.lo + rec.sp / 2, skill=rec.skill, range=cs.range, defence=cs.block.defence,
                         absorb=cs.block.absorb, spells=bin(spells.known_mask(u)).count("1"), items=sum(1 for i in u.equipment if i is not None and i.code), pack=len(u.pack)))
    foes = [combat.combat_stats(world, u) for u in hostile_units(world)]
    d = sorted(f.block.defence for f in foes)
    a = sorted(f.block.absorb for f in foes)
    return dict(heroes=rows, gold=game.gold, mercs=len([u for u in world.units.values() if u.owner == human.id and not CG.is_hero(u, human)]),
                foe_def=(d[len(d) // 2], d[-1]) if d else (0, 0), foe_abs=(a[len(a) // 2], a[-1]) if a else (0, 0), foe_hp=max((u.hp_max for u in hostile_units(world)), default=0))


def main(argv=None):
    """`python -m engine.playtest.party [--seed N]`: the per-mission table of the fitted parties (what the measurement of design 9 prints)."""
    import argparse
    ap = argparse.ArgumentParser(description=main.__doc__)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--install")
    a = ap.parse_args(argv)
    rows = chain(a.seed, HERO, a.install)[1]
    for n, r in rows.items():
        print("map %-3d gold %9d mercs %d | foes %3d (xp %9d, loot gold %9d) defence med/max %3d/%3d absorb med/max %2d/%2d HP max %5d" % (
            n, r["gold"], r["mercs"], r["foes"], r["foes_xp"], r["loot"], *r["foe_def"], *r["foe_abs"], r["foe_hp"]))
        for h in r["heroes"]:
            print("      %-14s skills %-26s HP %5d mana %5d dmg %5.1f hit %3d range %d def %3d abs %3d spells %2d worn %2d pack %2d" % (
                h["name"], ",".join("%d" % s for s in h["skills"]), h["hp"], h["mana"], h["dmg"], h["skill"], h["range"], h["defence"], h["absorb"], h["spells"], h["items"], h["pack"]))


if __name__ == "__main__":
    main()
