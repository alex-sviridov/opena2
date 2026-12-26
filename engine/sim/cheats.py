"""The `#` cheat commands that change the world (server routine `FUN_004f3d68(player)`, asm `0x4f3d68`-`0x4f5400`; docs/engine/ui-layout.md 11.5).

`run` receives the text of a `Cheat` command; the cheat level was tested by the sender (`GameUi.send_chat`), which also keeps the commands of its own side
(`#show map`, `#hide map`, `#victory`, `#event`).  Every test is `CString::Find(text) == 0`, a case-sensitive prefix test, made in the exe's order; after a
prefix the rest is trimmed on the left and numbers are read with atoi.  An answer (`FUN_005052d2`) is a `CheatReply` event; anything not listed is silent.
The network commands (`#kick`, `#locate`, `#set latency`, `#show latency`) are out of scope.  Layer 4: reads and writes `engine.world`."""

from dataclasses import replace

from allods2.formats.itemdefs import int_prefix
from engine.world import CheatReply

from . import gear, spawn, spells
from .combat import set_bonus_armour

DONE, FAILED = 7, 6                 # `FUN_005052d2` sub codes: "has succesfully entered a cheat code!" / the line of a `#create` that failed
KILL_HP = -50                       # `FUN_00516104`
GOD = 100                           # `FUN_005175fc`: 6 protection words and 6 resistance bytes
SUMMON_RADIUS = 3                   # `FUN_00510089(hero x, hero y, 3)`


def counted(text):
    """`FUN_004f5083`: `(count, rest)`; the count is the part before the first space when it reads as a number above 0, else 1 with the text untouched."""
    head, space, rest = text.partition(" ")
    n = int_prefix(head) if space else 0
    return (n, rest) if n >= 1 else (1, text)


def run(world, player_id, text):
    """One command line of player `player_id`."""
    p = world.players.get(player_id)
    if p is None:
        return
    hero = world.units.get(p.main_hero) or world.corpses.get(p.main_hero)
    for prefix, handler in COMMANDS:
        if text.startswith(prefix):
            sub, name = handler(world, p, hero, text[len(prefix):].lstrip()) or (None, None)
            if sub is not None:
                world.events.append(CheatReply(world.tick, sub, name))
            return


def _create(world, p, hero, text):
    """`0x4f42cf`: gold (`_stricmp`) or an item by name into the hero's pack.  A dead hero (`+0x13c > 0`), an unknown name and a quality / material the
    item's class refuses are the only live sources of reply 6."""
    if hero is None or hero.death_seen:
        return FAILED, p.name
    count, name = counted(text)
    if name.lower() == "gold":
        p.gold += count
        return DONE, p.name
    table = world.item_table
    found = table.find_item(name) if table is not None else None
    if found is None or not gear.ensure_loadout(world, hero):
        return FAILED, p.name
    code, effects = found
    item = gear.make_item(table, code.material << 12 | code.cls << 8 | code.quality << 5 | code.index, effects, count)
    r = gear.resolve(table, item)
    gear._file(world, hero, replace(item, price=r.price if r is not None else item.price))
    gear.sync_carried(hero)
    gear.recompute(world, hero, load_only=True)
    return DONE, p.name


def _modify(world, p, hero, text):
    """`0x4f450c`: `self` = the hero, `army` = every unit of the player; the spell commands work for `self` only."""
    if text.startswith("self"):
        army, text = False, text[4:].lstrip()
    elif text.startswith("army"):
        army, text = True, text[4:].lstrip()
    else:
        return None
    if text.startswith("+god"):
        units = [u for u in world.units.values() if u.owner == p.id] if army else [hero] if hero is not None else []
        if not army and not units:
            return None
        for u in units:
            if u.stats is not None:
                set_bonus_armour(world, u, [GOD] * 6, [GOD] * 6)
        return DONE, p.name
    if army or hero is None or not text.startswith("+spell"):
        return None                                                 # `+knowledge` (`0x4f49be`) changes nothing in single player either
    book = spells.known_mask(hero)
    if not book:                                                    # no spell book object (`+0x140`)
        return None
    if text.startswith("+spells"):
        hero.spellbook = book | spells.BOOK_BITS
    elif text.startswith("+spell "):
        n = int_prefix(text[7:])
        if 0 < n < 32:
            hero.spellbook = book | 1 << n & spells.BOOK_BITS       # a bad number is answered like a good one
    else:
        return None
    return DONE, p.name


def _summon(world, p, hero, text):
    """`0x4f49e4`, `FUN_004f89d1` per unit: a monster template, else a human one (`spawn.human_by_name`), beside the hero, for the hero's owner, standing its
    ground.  An ordinary unit (behaviour 0: loot and XP), unlike a spell's summons.  Never answered."""
    if hero is None:
        return
    count, name = counted(text)
    as_hero = name.startswith("hero")
    if as_hero:
        count, name = 1, name[4:].lstrip()
    tpl, kind, face, bare = spawn.template_by_name(world, name), None, None, False
    if tpl is None:
        human = spawn.human_by_name(world, name, as_hero)
        if human is None:
            return
        tpl, kind, face, bare = human
    for _ in range(count):
        u, g = spawn.place(world, tpl, hero.owner, hero.x, hero.y, SUMMON_RADIUS, behaviour=0, type_id=kind)
        if u is None:
            return                                                  # no free cell: the later ones find none either
        if face is not None:
            u.face = face
        if bare:
            u.name = "Unknown"
            u.equipment = (gear.EMPTY,) * gear.SLOT_COUNT
        if u.human:
            gear.recompute(world, u)
            u.hp, u.mana = u.hp_max, u.mana_max
        spawn.settle(world, u, g, stand_ground=True)


def _kill(world, player):
    """`FUN_00516104(-50)` on every unit of the player; the next unit tick handles the deaths.  Corpses are left alone."""
    for u in world.units.values():
        if u.owner == player.id:
            u.hp = min(u.hp, KILL_HP)


def _kill_all(world, p, hero, text):
    """`0x4f4b56`: every player at war with the caller."""
    for q in world.players.values():
        if 0 < p.id <= len(q.relations) and q.relations[p.id - 1] & 1:
            _kill(world, q)
    return DONE, p.name


def _kill_player(world, p, hero, text):
    """`0x4f4ccb`: a player by name; the answer carries that player's name."""
    for q in world.players.values():
        if q.name == text:
            _kill(world, q)
            return DONE, q.name
    return None


def _pickup_all(world, p, hero, text):
    """`0x4f4db2`: every sack of the map goes to the hero (`FUN_005108fa`)."""
    if hero is None or not gear.ensure_loadout(world, hero):
        return None
    for pile in list(world.items.values()):
        gear.pick_up(world, hero, pile)
    return DONE, p.name


COMMANDS = (("#create ", _create), ("#modify ", _modify), ("#summon ", _summon), ("#killall", _kill_all), ("#kill all", _kill_all),
            ("#kill cheaters", lambda *a: None), ("#kill ", _kill_player), ("#pickup all", _pickup_all))      # `#kill cheaters` finds nobody (`0x4f4c29`)
