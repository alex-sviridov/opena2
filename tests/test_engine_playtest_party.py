"""`playtest --party fit` (engine/playtest/party.py, design 9): the buying rule on a synthetic table and stock, the chain's determinism, the fitted party of a map and its session.
Synthetic tests always run; the data tests need the install."""

from types import SimpleNamespace

from allods2.formats import itemdefs as idefs
from allods2.formats import saves as S
from engine import shop as P
from engine.campaign import CampaignGame, is_hero
from engine.playtest import party as PY
from engine.sim import campaign as C, gear

from helpers import needs_data

# codes of the synthetic table
SWORD, SWORD2, AXE, TWO_HANDED, SHIELD, HELM, ROBE, BOOK_KNOWN, BOOK_NEW, POTION, STAFF, MAGIC_DAGGER = range(0x101, 0x10D)


def rec(kind, price, suitable=1, school=1, two=0, cls=0, subtype=0, effects=(), damage=None):
    fields = {"suitable_for": suitable, "attack_type": school, "two_handed": two}
    defn = SimpleNamespace(kind=kind, subtype=subtype, cls=cls, name="x", effects_text="", fields=fields, can_use=lambda mage, s=suitable: bool(s & (2 if mage else 1)))
    return SimpleNamespace(defn=defn, price=price, effects=effects, stats=SimpleNamespace(weight=1, damage_min=price // 10 if damage is None else damage, damage_spread=0))


class Table:
    """Just enough of `itemdefs` for the rule: `resolve(code, effects)` -> a record by code (a book carries its `teach` mod through the wire modifier, a potion its heal)."""

    def __init__(self):
        W, A, SP = idefs.WEAPON, idefs.ARMOUR, idefs.SPECIAL
        self.recs = {SWORD: rec(W, 300), SWORD2: rec(W, 100), AXE: rec(W, 900, school=2), TWO_HANDED: rec(W, 400, two=2), STAFF: rec(W, 500, suitable=2), MAGIC_DAGGER: rec(W, 900, damage=5),
                     SHIELD: rec(idefs.SHIELD, 150), HELM: rec(A, 200, cls=3), ROBE: rec(A, 250, suitable=2, cls=7),
                     BOOK_KNOWN: rec(SP, 100, subtype=gear.BOOK), BOOK_NEW: rec(SP, 120, subtype=gear.BOOK),
                     POTION: rec(SP, 50, subtype=gear.POTION, effects=(idefs.Effect(gear.K_HEAL_HP, 30),))}
        self.recs[STAFF].defn.can_use = lambda mage: bool(mage)
        self.recs[ROBE].defn.can_use = lambda mage: bool(mage)

    def resolve(self, code, effects=()):
        r = self.recs.get(code & 0xFFFF)
        return None if r is None else SimpleNamespace(defn=r.defn, price=r.price, effects=r.effects + tuple(effects), stats=r.stats)


def item(code, count=1, mods=()):
    return S.Item(code, count, TABLE.recs[code].price, mods)


TABLE = Table()
Table_BOOK = {BOOK_KNOWN: ((idefs.STAT_TEACH, 3, 0),), BOOK_NEW: ((idefs.STAT_TEACH, 9, 0),)}


def book(code):
    return item(code, 1, Table_BOOK[code])


def hero(mage=False, school=1, weapon=SWORD2, shield=None, spellbook=0, number=0x15):
    eq = [S.Item(0, 0)] * gear.SLOT_COUNT
    if weapon:
        eq[gear.SLOT_WEAPON - 1] = item(weapon)
    if shield:
        eq[gear.SLOT_SHIELD - 1] = item(shield)
    stats = SimpleNamespace(get=lambda k, d=None: (10 if mage else 0) if k == "mana_max" else d)
    st = SimpleNamespace(pack=(), equipment=tuple(eq), carried=(), carried_mods=(), spellbook=spellbook, best_school=school, stats=stats, pack_index=gear.APPEND, effects=(), human=True)
    return SimpleNamespace(number=number, server_id=10210, human=True, net_id=1, state=st, spec=None, bought=())


def game(heroes, gold):
    g = CampaignGame()
    g.new_game(visit=False)
    g.roster = heroes
    g.gold = gold
    g.camp.available = [(C.TOWN, 2)]
    return g


def shelf(*items):
    return P.Stock([list(items), [], [], []])


def worn(h, slot):
    it = h.state.equipment[slot - 1]
    return it.code if it is not None else 0


def test_what_the_rule_buys_for_a_fighter_and_a_mage():
    f = PY.wear_slot
    assert f(TABLE, item(SWORD), False, 1) == gear.SLOT_WEAPON
    assert f(TABLE, item(AXE), False, 1) is None                       # a weapon of another school than his best: its skill is low
    assert f(TABLE, item(TWO_HANDED), False, 1) is None                # a two-handed weapon would push the shield out
    assert f(TABLE, item(SHIELD), False, 1) == gear.SLOT_SHIELD and f(TABLE, item(HELM), False, 1) == 3
    assert f(TABLE, item(ROBE), False, 1) is None and f(TABLE, item(ROBE), True, 1) == 7       # suitable for a mage only
    assert f(TABLE, item(POTION), False, 1) is None and f(TABLE, book(BOOK_NEW), False, 1) is None
    assert f(TABLE, book(BOOK_NEW), True, 1) == ("book", 9)
    assert f(TABLE, item(STAFF), True, 0) == gear.SLOT_WEAPON and f(TABLE, item(STAFF), False, 1) is None


def test_the_rule_buys_the_dearest_upgrade_the_share_covers_wears_it_and_sells_what_it_replaces():
    h = hero()
    g = game([h], 1000)
    stock = shelf(item(SWORD), item(AXE), item(TWO_HANDED), item(HELM), item(SHIELD), item(POTION, 9))
    bought = PY.shop_stock(g, 2, stock, TABLE)
    assert worn(h, gear.SLOT_WEAPON) == SWORD and worn(h, 3) == HELM and worn(h, gear.SLOT_SHIELD) == SHIELD
    assert AXE not in [i.code for i in h.state.pack] and TWO_HANDED not in [i.code for i in h.state.pack]
    assert SWORD2 not in [i.code for i in h.state.pack]                         # the old sword went back to the shop
    potions = sum(i.count for i in h.state.pack if i.code == POTION)
    assert potions == PY.POTIONS and bought == 3 + potions
    assert g.gold == 1000 - 300 - 200 - 150 + (100 + 1) // 2 - 50 * potions


def test_nothing_that_is_not_dearer_than_what_is_worn_and_nothing_over_the_share():
    h1, h2 = hero(weapon=SWORD2), hero(weapon=SWORD2, number=0x16)
    g = game([h1, h2], 500)                                                     # the first hero's share is 250, what he leaves goes to the second
    PY.shop_stock(g, 2, shelf(item(SWORD), item(SWORD2)), TABLE)
    assert worn(h1, gear.SLOT_WEAPON) == SWORD2 and worn(h2, gear.SLOT_WEAPON) == SWORD      # 300 is over the first share, 100 is not dearer than his sword
    assert g.gold == 500 - 300 + 50
    h3 = hero(weapon=SWORD)
    g = game([h3], 500)
    assert PY.shop_stock(g, 2, shelf(item(SWORD), item(SWORD2)), TABLE) == 0 and g.gold == 500


def test_a_shield_is_not_bought_while_the_weapon_is_two_handed_and_a_mage_learns_new_books_only():
    t = hero(weapon=TWO_HANDED)
    PY.shop_stock(game([t], 1000), 2, shelf(item(SHIELD)), TABLE)
    assert worn(t, gear.SLOT_WEAPON) == TWO_HANDED and worn(t, gear.SLOT_SHIELD) == 0
    m = hero(mage=True, weapon=0, spellbook=1 << 3)
    g = game([m], 1000)
    PY.shop_stock(g, 2, shelf(book(BOOK_KNOWN), book(BOOK_NEW), item(ROBE), item(STAFF)), TABLE)
    assert m.state.spellbook >> 9 & 1 and worn(m, 7) == ROBE and worn(m, gear.SLOT_WEAPON) == STAFF
    assert BOOK_KNOWN not in [i.code for i in m.state.pack] and BOOK_NEW not in [i.code for i in m.state.pack]


def test_the_same_stock_gives_the_same_party():
    def run():
        h = hero()
        g = game([h], 1000)
        PY.shop_stock(g, 2, shelf(item(SWORD), item(HELM), item(SHIELD), item(POTION, 9)), TABLE)
        return g.gold, h.state.equipment, h.state.pack
    assert run() == run()


# --- the data: the chain, the fitted party of a map, its run --------------------------------------------------------------------------------------------

@needs_data
def test_the_chain_is_deterministic_and_every_map_has_a_party():
    a, rows = PY.chain(1)
    b, _ = PY.chain(1)
    assert a.keys() == b.keys() and all(CampaignGame.from_snapshot(a[n]).state_hash() == CampaignGame.from_snapshot(b[n]).state_hash() for n in a)
    for n in (74, 84, 93, 82, 52, 83, 51, 75, 85, 94, 81):
        PY.snapshot_of(str(n), 1)                                                # the maps off the chain take the party of their slot
    assert rows[10]["gold"] == 0 and len(rows[10]["heroes"]) == 1


@needs_data
def test_the_party_grows_along_the_chain_and_a_map_starts_with_it():
    PY.prepare([1])
    early, late = PY.fit_game("30", 1), PY.fit_game("100", 1)
    assert len(early.roster) == 2 and len(late.roster) == 3
    xp = lambda g: sum(e.state.xp_total for e in g.roster if e.state is not None)
    assert xp(late) > xp(early) > 0
    world, _, game = PY.build_fit("100", 1)
    heroes = [u for u in world.units.values() if is_hero(u, game._human(world))]
    assert len(heroes) == 3 and game.mission == 100 and sum(1 for u in world.units.values() if u.owner == 1) > 3        # the mercenaries
    assert max(h.skills[1:] for h in heroes)[0] >= 80
    assert all(u.hp > 0 for u in heroes) and any(h.pack for h in heroes)


@needs_data
def test_a_fitted_run_keeps_a_session_that_replays_without_the_party_code(tmp_path):
    from engine.playtest import runner
    r = runner.run_one("30", 1, ticks=700, player="bot", immortal=True, out=str(tmp_path), party="fit", keep=True)
    assert r.party == "fit" and runner.mode_of(r) == "fit-immortal" and r.session and not r.findings
    assert (tmp_path / "30-1" / "start.sav").exists() and r.replay == "ok"
    assert runner.mode_of(runner.Result("30", 1, immortal=True)) == "immortal" and runner.mode_of(runner.Result("30", 1)) == "normal"


@needs_data
def test_the_bot_picks_its_attack_spell_by_the_foes_protection_map_81():
    """The necromancers of map 81 take nothing from their own element (protection 100) and 50 absorption stops the fighters' blows: only the mage's spells hurt them, and the right
    ones (the fixed best spell by damage per mana left the party standing at them for 40,000 ticks)."""
    from engine.playtest import runner
    r = runner.run_one("81", 1, ticks=30000, player="bot", immortal=True, party="fit")
    assert r.outcome == "won" and r.party == "fit"


def test_a_fighters_weapon_is_chosen_by_damage_not_by_price():
    h = hero(weapon=SWORD2)                                     # damage 10
    g = game([h], 2000)
    PY.shop_stock(g, 2, shelf(item(MAGIC_DAGGER), item(SWORD)), TABLE)       # the dagger costs 900 but hits for 5; the sword costs 300 and hits for 30
    assert worn(h, gear.SLOT_WEAPON) == SWORD


def test_a_second_pass_spends_the_rest_on_an_item_dearer_than_a_share():
    h1, h2 = hero(weapon=SWORD), hero(weapon=SWORD, number=0x16)
    h2.state.equipment = h2.state.equipment[:2] + (item(HELM),) + h2.state.equipment[3:]        # the second hero wears one already: the first pass leaves the helm to nobody
    g = game([h1, h2], 300)                                     # the first share is 150: the helm costs 200, only the whole gold covers it
    PY.shop_stock(g, 2, shelf(item(HELM)), TABLE)
    assert worn(h1, 3) == HELM and g.gold == 100


def test_the_dearest_slot_winner_is_bought_first():
    h = hero(weapon=SWORD2)
    g = game([h], 1000)
    st = P.ShopState(g, 2, shelf(item(MAGIC_DAGGER), item(SWORD), item(HELM)), TABLE)
    shelf_no, index, it, slot = PY.best_upgrade(st, 1000)
    assert (it.code, slot) == (SWORD, gear.SLOT_WEAPON)         # the dagger is dearer but hits for less than the worn sword: it is no winner of the weapon slot; the sword (300) beats the helm (200)
    assert PY.best_upgrade(st, 250)[2].code == HELM
