"""Automated playtests (docs/superpowers/specs/2026-12-27-playtest-automation-design.md): the checks, the monkey, the runner and the table.
Synthetic worlds always run; one short monkey run on map 32 needs the install."""

import json

import numpy as np

from allods2.formats import saves
from engine import session
from engine.__main__ import main
from engine.playtest import checks as K
from engine.playtest import IMMORTAL_HP, immortal_system, runner
from engine.playtest.monkey import Monkey
from engine.sim import gear
from engine.world import Player, Unit, UNIT_ID_BASE, World

from helpers import needs_data


def world(n=40):
    w = World(np.zeros((n, n), np.uint16), np.zeros((n, n), np.int8), "syn", seed=3)
    w._cost = np.full((n, n), 8, np.uint8)
    w.players[1] = Player(1, 0, human=True)
    w.players[2] = Player(2, 1)
    return w


def unit(w, uid, x, y, owner=1, hp=50, **kw):
    u = Unit(UNIT_ID_BASE + uid, 1, owner, x, y, uid=uid, hp=hp, hp_max=hp, **kw)
    w.add_unit(u)
    return u


def test_a_sound_world_has_no_findings_and_each_broken_rule_names_itself_once():
    w = world()
    a = unit(w, 1, 10, 10)
    unit(w, 2, 12, 12, owner=2)
    c = K.Checks(w)
    assert c.run(w) == []
    a.hp = a.hp_max + 5
    a.mana, a.mana_max = -1, 10
    w.players[1].gold = -4
    names = [n for n, _ in c.run(w)]
    assert names == ["bounds: hp above max", "bounds: mana out of range", "bounds: gold out of range"]
    assert c.run(w) == []                                   # a name is reported once per run
    a.x = 55                                                # off the map and off the cell index
    assert any(n.startswith("consistency") or n.startswith("bounds: unit outside") for n, _ in c.run(w))


def test_a_teleported_unit_with_a_stale_hop_list_is_the_exes_quirk_not_a_finding():
    """Map 103 / 91, a computer mage: a Teleport leaves the dynamic list, the next step stamps the old head cell (`FUN_00555c7e`, no adjacency test): the engine does the same, so the
    check excepts a step towards a head that lay unused through two checks; a step that is not one cell towards a fresh head is still a finding."""
    w = world()
    a = unit(w, 1, 10, 10)
    b = unit(w, 2, 30, 30)
    c = K.Checks(w)
    from engine.sim import effects
    assert effects.teleport(w, a, 20, 10)                      # the Teleport spell's own routine: away from where its list was made
    a.path = [(15, 10)]                                        # the list that waited (a step would have used it within 14-18 ticks)
    assert c.run(w) == [] and c.run(w) == [] and c.run(w) == []     # idle through two checks: stale
    a.mover.step_from, a.mover.step_target, a.mover.step_ticks = (20, 10), (15, 10), 14
    b.mover.step_from, b.mover.step_target, b.mover.step_ticks = (30, 30), (35, 30), 14           # a fresh head, never seen idle
    got = [(n, d) for n, d in c.run(w) if n.startswith("consistency: unit #: step")]
    assert len(got) == 1 and got[0][0] == "consistency: unit #: step (#, #) -> (#, #) is not one cell" and "%#x: step (30, 30) -> (35, 30)" % b.id in got[0][1], got


def test_an_item_object_in_two_hands_is_found():
    w = world()
    a, b = unit(w, 1, 10, 10, human=True), unit(w, 2, 12, 12, human=True)
    it = saves.Item(5, 1)
    a.pack, b.pack = (it,), (it,)
    assert [n for n, _ in K.Checks(w).run(w)] == ["items: one item in two places"]
    b.pack = (saves.Item(5, 1),)
    assert K.Checks(w).run(w) == []
    assert [n for n, _ in K.Checks(w).findings(w)] == []
    assert gear.EMPTY not in [x for x, _ in K.item_owners(w)]


def test_stuck_means_three_game_minutes_without_a_kill_a_new_cell_or_a_goal():
    w = world()
    unit(w, 1, 10, 10)
    c = K.Checks(w)
    w.tick = K.STUCK_TICKS - 1
    c.progress()
    assert not c.stuck()
    w.tick += 1
    c.progress()
    assert c.stuck()
    c.note_goal()
    assert not c.stuck() and c.goals == 1
    w.tick += K.STUCK_TICKS - 1
    w.players[1].kills_monsters += 1                        # a kill moves the clock
    c.progress()
    w.tick += 1
    c.progress()
    assert not c.stuck()


def test_crash_key_names_exception_and_place_so_equal_crashes_are_one_line():
    def boom():
        return 1 // 0
    try:
        boom()
    except ZeroDivisionError as e:
        key = K.crash_key(e)
    assert key == "ZeroDivisionError at tests/test_engine_playtest.py in boom"


def test_the_oracles_refill_system_raises_the_party_to_a_full_big_pool_only():
    w = world()
    a, b, dead = unit(w, 1, 10, 10, hp=50), unit(w, 2, 12, 12, owner=2, hp=50), unit(w, 3, 14, 14, hp=50)
    a.hp, b.hp, dead.hp = 7, 7, 0
    immortal_system(w, [])
    assert (a.hp, b.hp, dead.hp) == (IMMORTAL_HP, 7, 0) and a.hp_max == IMMORTAL_HP and b.hp_max == 50


def test_the_monkey_is_deterministic_valid_and_never_cheats():
    def play(seed):
        w = world()
        for i in range(4):
            unit(w, i + 1, 10 + 2 * i, 10, human=i < 2, mana=5, mana_max=5)
        unit(w, 9, 30, 30, owner=2)
        w.players[1].gold = 100
        w.players[1].relations = (0, 1)                     # at war with player 2: the monkey attacks only those
        m, out = Monkey(seed), []
        for w.tick in range(0, 4000):
            out += m.commands(w)
        return out, w
    a, w = play(5)
    b, _ = play(5)
    assert a == b and a != play(6)[0] and len(a) > 100
    assert w.rng.state == w.seed                            # the monkey's dice are its own
    kinds = {type(c).__name__ for c in a}
    assert "Cheat" not in kinds and {"MoveUnits", "AttackUnit", "SelectUnits", "Stop", "Guard", "StandStill", "Swarm", "Defend"} <= kinds
    mine = {u.id for u in w.units.values() if u.owner == 1}
    for c in a:
        assert c.player_id == 1 and set(getattr(c, "unit_ids", ())) <= mine
        assert session.decode_command(json.loads(json.dumps(session.encode_command(c)))) == c
        for cell in [getattr(c, "cell", None)]:
            assert cell is None or (8 <= cell[0] < 32 and 8 <= cell[1] < 32)


def test_the_table_counts_outcomes_and_joins_equal_failures():
    rs = [runner.Result("32", 1, "won", 900, 1.0), runner.Result("32", 2, "crash", 40, 0.5, [("KeyError at engine/x.py:3 in f", "KeyError: 4", 40)], "/s/32-2"),
          runner.Result("50", 1, "crash", 60, 0.5, [("KeyError at engine/x.py:3 in f", "KeyError: 9", 60)], "/s/50-1"), runner.Result("50", 2, "stuck", 3000, 2.0, [], "/s/50-2")]
    text = runner.table(rs)
    assert "   2 x KeyError at engine/x.py:3 in f" in text and "map 32 seed 2 tick 40" in text
    row = next(line for line in text.splitlines() if line.startswith("50"))
    assert row.split()[1:7] == [".", ".", "1", "1", ".", "."]            # won, lost, stuck, crash, broken, hang
    assert "/s/50-2" in text.split("stuck / hang runs kept")[1]


def test_a_stuck_bot_names_its_goal_in_the_signature_and_only_fails_under_immortal():
    r = runner.Result("63", 1, "stuck", 16, 0.1, [], "/s/63-1", player="bot", note="carry_item (check 17 Amulet gets hero): no sack and no carrier of item 0xe54 is known")
    assert r.signature.startswith("stuck: carry_item (check # Amulet gets hero): no sack") and "#" in r.signature and "17" not in r.signature and not runner.is_failure(r)
    assert runner.is_failure(runner.Result("63", 1, "stuck", 16, 0.1, [], "", player="bot", immortal=True, note="x"))
    assert not runner.is_failure(runner.Result("63", 1, "stuck", 16, 0.1, [], "", player="monkey", immortal=True)) and not runner.is_failure(runner.Result("32", 1, "lost", 9, 0.1))


def test_the_baseline_is_numbers_only_merges_and_names_what_was_won_before_and_not_now(tmp_path):
    path = str(tmp_path / "base.csv")
    a = runner.Result("32", 1, "won", 2900, 1.0, player="bot")
    b = runner.Result("32", 1, "lost", 800, 1.0, player="bot", immortal=True)
    runner.write_baseline(path, [a, b, runner.Result("20", 1, "won", 9, 1.0, player="monkey")])
    c = runner.Result("110", 2, "won", 7000, 1.0, player="bot")
    runner.write_baseline(path, [c])                                      # a second batch adds its rows and keeps the others
    text = open(path).read().splitlines()
    assert text == ["map,seed,mode,result,tick,hero_deaths", "32,1,immortal,lost,800,0", "32,1,normal,won,2900,0", "110,2,normal,won,7000,0"]
    base = runner.read_baseline(path)
    now = [runner.Result("32", 1, "lost", 900, 1.0, player="bot", deaths=1), runner.Result("32", 1, "won", 1500, 1.0, player="bot", immortal=True), runner.Result("50", 1, "lost", 5, 1.0, player="bot")]
    lines, bad = runner.compare_baseline(now, base)
    assert bad == 1 and lines[0].startswith("won-before / not-now: map 32 seed 1 normal: won at tick 2900, now lost at tick 900") and lines[1].startswith("now-won: map 32 seed 1 immortal")
    assert runner.compare_baseline([a], base) == ([], 0) and runner.read_baseline(str(tmp_path / "none.csv")) == {}


@needs_data
def test_a_monkey_run_on_map_32_keeps_a_session_that_replays(tmp_path):
    r = runner.run_one("32", 2, ticks=2500, immortal=True, out=str(tmp_path), fork_every=1024, keep=True)
    assert r.map == "32" and r.outcome in ("ticks", "won", "lost", "stuck") and not r.findings, r.findings
    assert r.session and runner.verify(r.session) == "ok"
    s = json.loads((tmp_path / "32-2" / "session.json").read_text())
    assert s["immortal"] and s["player"] == "monkey" and [m[0] for m in s["marks"]] == list(range(1024, r.tick + 1, 1024)) and s["commands"]


@needs_data
def test_a_crash_in_a_step_leaves_a_session_that_crashes_again(tmp_path, monkeypatch):
    from engine.sim import vitals
    real = vitals.vitals_system

    def bad(world, commands):
        if world.tick == 300:
            raise KeyError("boom")
        real(world, commands)
    monkeypatch.setattr(vitals, "vitals_system", bad)
    monkeypatch.setattr("engine.sim.simulation.vitals_system", bad)
    r = runner.run_one("32", 1, ticks=2000, out=str(tmp_path))
    assert r.outcome == "crash" and r.tick == 300 and r.findings[0][0].startswith("KeyError at tests/test_engine_playtest.py in ") and r.session
    assert runner.verify(r.session).startswith("ok (crashes again: KeyError")


@needs_data
def test_the_monkey_only_reads_the_world():
    """Everything the monkey changes must be a command of the session: a lazy edit in the player (the loadout built when it picks an item move) made the replay of
    a kept session part from the run at the first hash mark."""
    w, _ = session.build_game("32", seed=1, vision=True)
    before = w.dump_hash()
    m = Monkey(7)
    n = 0
    for w.tick in range(0, 4000):
        n += len(m.commands(w))
    assert n > 200 and w.dump_hash() == before


def test_signatures_hold_no_line_numbers_ids_or_ticks():
    assert K.plain("unit 0x6046: step (25, 57) -> (23, 54) is not one cell") == "unit #: step (#, #) -> (#, #) is not one cell"
    assert K.plain("unit 0x6046: step (1, 2) -> (9, 9) is not one cell") == K.plain("unit 0x7: step (25, 57) -> (23, 54) is not one cell")


def test_results_json_groups_failures_and_the_known_list_lowers_the_exit_code(tmp_path):
    rs = [runner.Result("32", 1, "won", 900, 1.0), runner.Result("32", 2, "crash", 40, 0.5, [("KeyError at engine/x.py in f", "KeyError: 4", 40)], "/s/32-2"),
          runner.Result("50", 1, "crash", 60, 0.5, [("KeyError at engine/x.py in f", "KeyError: 9", 60)], "/s/50-1"),
          runner.Result("50", 2, "stuck", 3000, 2.0, [], "/s/50-2")]          # the monkey's stuck is no failure
    d = runner.results_dict({"player": "monkey"}, rs, known=[])
    assert [r["failure"] for r in d["runs"]] == [False, True, True, False]
    assert d["failures"] == [{"signature": "KeyError at engine/x.py in f", "count": 2, "known": False, "runs": ["32:2", "50:1"]}]
    assert d["runs"][1]["replay_command"] == "python -m engine replay /s/32-2 --until 8"
    assert runner.exit_code(rs, known=[]) == 1
    assert runner.exit_code(rs, known=[("KeyError at engine/x.py in f", None)]) == 0
    assert runner.exit_code(rs, known=[("KeyError at engine/x.py in f", {"32"})]) == 1          # the other map still fails
    md = tmp_path / "known.md"
    md.write_text("| signature | maps | reason | spec |\n|---|---|---|---|\n| `KeyError at engine/x.py in f` | 32, 50 | a quirk | [s](x.md) |\n")
    assert runner.load_known(str(md)) == [("KeyError at engine/x.py in f", {"32", "50"})]
    assert runner.load_known(str(tmp_path / "none.md")) == []
    assert runner.rerun_report({"A": ["32:1"], "B": ["50:1"]}, [runner.Result("50", 1, "crash", 1, 1, [("B", "", 1)]), runner.Result("50", 2, "crash", 1, 1, [("C", "", 1)])]) \
        == ["fixed    A  (32:1)", "still    B  (50:1)", "new      C  (50:2)"]


def test_a_stuck_bot_is_compared_run_by_run_and_can_be_looked_at():
    stuck = [runner.Result(m, 1, "stuck", 5000, 1, session="s/" + m, player="bot", immortal=True, note="no goal for 3 game minutes") for m in ("41", "71")]
    sig = stuck[0].signature
    assert runner.rerun_report({sig: ["41:1", "71:1"]}, stuck) == ["still    %s  (41:1, 71:1)" % sig]
    won = runner.Result("71", 1, "won", 900, 1, player="bot", immortal=True)
    assert runner.rerun_report({sig: ["41:1", "71:1"]}, [stuck[0], won]) == ["fixed    %s  (71:1)" % sig, "still    %s  (41:1)" % sig]
    assert stuck[0].replay_command == "python -m engine replay s/41 --until 4968"
    assert not runner.results_dict({}, stuck, [(sig, {"41"})])["failures"][0]["known"]                 # map 71 is not on the list
    assert runner.results_dict({}, stuck, [(sig, {"41", "71"})])["failures"][0]["known"]


@needs_data
def test_the_loop_runs_unattended_fails_with_exit_1_and_rerun_says_fixed(tmp_path, monkeypatch, capsys):
    """A crash in a step: exit code 1, results.json with the signature and the one-line look command; `--rerun` after the fix says fixed and exits 0."""
    from engine.sim import vitals
    real = vitals.vitals_system

    def bad(world, commands):
        if world.tick == 300:
            raise KeyError("boom")
        real(world, commands)
    monkeypatch.setattr(vitals, "vitals_system", bad)
    monkeypatch.setattr("engine.sim.simulation.vitals_system", bad)
    out = str(tmp_path / "b")
    assert main(["playtest", "--maps", "32", "--seeds", "1", "--monkey", "--ticks", "600", "--jobs", "1", "--out", out]) == 1
    d = json.loads((tmp_path / "b" / "results.json").read_text())
    run = d["runs"][0]
    assert run["result"] == "crash" and run["signature"].startswith("KeyError at tests/test_engine_playtest.py in ") and run["failure"] and not run["known"]
    assert run["replay_command"].endswith("--until 268") and d["failures"][0]["runs"] == ["32:1"]
    assert main(["replay", run["session"], "--until", "268"]) == 0 and "tick 268" in capsys.readouterr().out
    assert main(["playtest", "--rerun", out, "--jobs", "1"]) == 1               # still there
    assert "still    KeyError" in capsys.readouterr().out
    monkeypatch.undo()
    assert main(["playtest", "--rerun", out, "--jobs", "1"]) == 0
    assert "fixed    KeyError" in capsys.readouterr().out


def test_the_runner_failing_itself_is_exit_2(tmp_path, capsys):
    assert main(["playtest", "--rerun", str(tmp_path / "nothing")]) == 2
