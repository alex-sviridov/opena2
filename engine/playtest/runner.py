"""One playtest run, many runs in processes with a time limit, the table (design 2, 4).

`run_one` plays a map from its start the way `play` builds it (fog on, AI and triggers on) with a player (`commands(world) -> list`: the monkey or the bot), checks
the world every `checks.EVERY` ticks, forks it through save / load now and then, and writes a session (`engine/session.py`, hash marks every 1024 ticks) that
`python -m engine replay --verify` reproduces.  Clean runs delete their session; a crash, a broken check, a stuck run and a hang keep it."""

import csv
import dataclasses
import json
import multiprocessing
import os
import shutil
import time
import traceback
from collections import Counter, defaultdict

from engine import session
from engine.playtest import checks as K, immortal_system
from engine.sim import Simulation, triggers

OUTCOMES = ("won", "lost", "stuck", "crash", "broken", "hang", "ticks")     # `ticks` = the tick limit came first, nothing wrong
KEPT = ("stuck", "crash", "broken", "hang")                                  # the outcomes that leave a session
DEFAULT_TICKS = 20000
DEFAULT_TIMEOUT = 900.0
FORK_EVERY = 4096
FORK_TICKS = 64
UNTIL_BEFORE = 32                                                            # ticks before the first finding the printed replay stops at


@dataclasses.dataclass
class Result:
    map: str
    seed: int
    outcome: str = "ticks"
    tick: int = 0
    seconds: float = 0.0
    findings: list = dataclasses.field(default_factory=list)       # [(name, detail, tick)]
    session: str = ""
    replay: str = ""                                               # what `--verify` of the kept session said
    player: str = "monkey"
    immortal: bool = False
    note: str = ""                                                 # why a stuck bot stood still: the goal it has no orders for
    deaths: int = 0                                                # heroes of the party dead at the end of the run (the baseline's last column)
    party: str = ""                                                # "fit": the map started with the party of `playtest/party.py` ("" = the fresh party of `play`)

    @property
    def signature(self):
        """The first finding's name, "" for a run without one: stable across edits (exception type + file + function, or check name); a stuck bot names the goal."""
        if self.findings:
            return self.findings[0][0]
        return "stuck: " + K.plain(self.note) if self.outcome == "stuck" and self.note else self.outcome if self.outcome in ("stuck", "hang", "crash") else ""

    @property
    def replay_command(self):
        """One command that replays the kept session up to shortly before the first finding (a stuck run: its end), to look at the state (`replay --until`)."""
        if not self.session:
            return ""
        return "python -m engine replay %s --until %d" % (self.session, max(0, (self.findings[0][2] if self.findings else self.tick) - UNTIL_BEFORE))


def make_sim(world, immortal=False):
    """The simulation `play` builds (window.run), plus the oracle's refill with `--immortal`; the fork and the replay build the same."""
    sim = Simulation(world, ai=True, triggers=world.script is not None, vision=world.fog is not None)
    if immortal:
        sim.systems.append(immortal_system)
    return sim


def make_player(kind, seed):
    if kind == "monkey":
        from engine.playtest.monkey import Monkey
        return Monkey(seed)
    if kind == "bot":
        from engine.playtest.bot import Bot
        return Bot(seed)
    raise ValueError("no player %r (monkey or bot)" % kind)


def run_one(name, seed, ticks=DEFAULT_TICKS, player="monkey", immortal=False, out=None, install=None, fork_every=FORK_EVERY, keep=False, party=""):
    """Play one map; returns a `Result`.  `out`: the directory the session of a failed run is kept in (`<map>-<seed>`); None = no session files kept.  `party` "fit": the map starts
    with the fitted party (`playtest/party.py`; the session keeps the world as `start.sav`, so a replay needs no party code)."""
    t0 = time.perf_counter()
    res = Result(str(name), seed, player=player, immortal=immortal, party=party or "")
    directory = os.path.join(out, "%s-%d" % (name, seed)) if out else None
    rec = None
    try:
        if party == "fit":
            from engine.playtest import party as fitted
            world = fitted.build_fit(name, seed, install)[0]
        else:
            world, _ = session.build_game(name, install, seed=seed, vision=True)
        sim = make_sim(world, immortal)
        who = make_player(player, seed)
        checks = K.Checks(world)
        if directory:
            rec = session.Recorder(directory, name, seed, world.difficulty, marks=True, resumed=party == "fit")
            os.makedirs(directory, exist_ok=True)
            rec.header.update(player=player, immortal=immortal, party=party or "fresh")
            rec.start_logging()
        else:
            rec = None
        if rec is not None:
            rec.attach(sim)
        fork, goals = None, 0
        with K.LogCapture() as logs:
            while world.tick < ticks:
                cmds = who.commands(world)
                if getattr(who, "goal_events", 0) != goals:         # the bot's goal changed: that is progress for the stuck detector
                    goals = who.goal_events
                    checks.note_goal()
                try:
                    sim.step(cmds)
                    if fork is not None:
                        fork.step(cmds)
                except Exception as e:
                    key = K.crash_key(e)
                    res.findings.append((key, traceback.format_exc().strip().splitlines()[-1], world.tick))
                    res.outcome = "crash"
                    if rec is not None:
                        rec.header["crash_in_step"] = True
                        rec.finish("crash", traceback.format_exc())
                    break
                if fork is not None and fork.done:
                    diff = fork.compare(world)
                    if diff:
                        res.findings.append(("fork: save, load and continue differ", diff, world.tick))
                    fork = None
                if world.tick % K.EVERY == 0:
                    for n, d in checks.run(world):
                        res.findings.append((n, d, world.tick))
                    while logs.records:
                        r = logs.records.pop(0)
                        res.findings.append(("log: " + K.plain(r.getMessage()), r.getMessage()[:300], world.tick))
                    if rec is not None:
                        rec.frame()
                    if fork is None and fork_every and world.tick % fork_every == 0 and world.tick:
                        fork = K.Fork(world, lambda w: make_sim(w, immortal), FORK_TICKS)
                    r = triggers.result(world)
                    if r:
                        res.outcome = r
                        break
                    if checks.stuck() or getattr(who, "stuck", ""):
                        res.outcome, res.note = "stuck", getattr(who, "stuck", "") or "no goal, kill or new cell for 3 game minutes"
                        break
            else:
                res.outcome = "ticks"
        if res.outcome != "crash" and res.findings:
            res.outcome = "broken"
        res.tick = world.tick
        res.deaths = sum(1 for u in list(world.units.values()) + list(world.corpses.values()) if u.owner == 1 and u.human and u.hp <= 0)
        if rec is not None and res.outcome != "crash":
            rec.finish(res.outcome)
    except Exception as e:                      # the harness itself (a map that does not build, ...)
        res.outcome = "crash"
        res.findings.append((K.crash_key(e), "".join(traceback.format_exception_only(type(e), e)).strip(), res.tick))
        if rec is not None:
            rec.finish("crash", traceback.format_exc())
    finally:
        if rec is not None:
            rec.stop_logging()
    res.seconds = time.perf_counter() - t0
    if directory and os.path.isdir(directory):
        if res.outcome in KEPT or keep:
            res.session = directory
            res.replay = verify(directory, install)            # in the worker: the replays of many failed runs go in parallel
        else:
            shutil.rmtree(directory, ignore_errors=True)
    return res


def verify(directory, install=None):
    """Replay a kept session and say whether it reproduces the run: "ok", or what differs."""
    import json
    try:
        with open(os.path.join(directory, "final.json"), encoding="utf-8") as f:
            final = json.load(f)
        crashed = session.load_session(directory).get("crash_in_step")
        world, got, recorded = session.replay_session(directory, install, step_crash=crashed)
    except Exception as e:
        return "replay failed: %s: %s" % (type(e).__name__, e)
    if crashed:
        return "ok (crashes again: %s)" % got["crash"] if got.get("crash") else "replay did not crash"
    if got["hash"] == final["hash"] and got["tick"] == final["tick"]:
        return "ok"
    return "differs: " + session.first_difference(final.get("marks", []), got["marks"] or [], got["start"], got["tick"])


# --- many runs ------------------------------------------------------------------------------------------------------------------------------------

def _child(conn, args):
    try:
        conn.send(run_one(*args[0], **args[1]))
    except BaseException as e:                     # never leave the parent waiting
        conn.send(Result(str(args[0][0]), args[0][1], "crash", findings=[(K.crash_key(e), str(e), 0)], player=args[1].get("player", "monkey")))
    conn.close()


def run_many(jobs_list, jobs, timeout=DEFAULT_TIMEOUT, progress=None, **kw):
    """`jobs_list`: [(map, seed)].  Runs up to `jobs` processes; one over `timeout` seconds is killed and counted as `hang` (its session, flushed every few
    seconds of game time, stays).  Returns the `Result`s in the order of `jobs_list`."""
    ctx = multiprocessing.get_context("fork")
    todo, running, results = list(enumerate(jobs_list)), {}, {}
    while todo or running:
        while todo and len(running) < jobs:
            i, (name, seed) = todo.pop(0)
            a, b = ctx.Pipe(duplex=False)
            p = ctx.Process(target=_child, args=(b, ((name, seed), kw)), daemon=True)
            p.start()
            b.close()
            running[i] = (p, a, time.monotonic(), name, seed)
        time.sleep(0.05)
        for i, (p, conn, t, name, seed) in list(running.items()):
            if conn.poll():
                try:
                    results[i] = conn.recv()
                except EOFError:
                    results[i] = Result(str(name), seed, "crash", findings=[("worker died", "no result from the process", 0)])
            elif not p.is_alive():
                results[i] = Result(str(name), seed, "crash", findings=[("worker died", "exit code %s" % p.exitcode, 0)])
            elif time.monotonic() - t > timeout:
                p.kill()
                results[i] = Result(str(name), seed, "hang", seconds=timeout, findings=[("hang: over the time limit", "%d s" % timeout, 0)])
                d = kw.get("out") and os.path.join(kw["out"], "%s-%d" % (name, seed))
                results[i].session = d if d and os.path.isdir(d) else ""
            else:
                continue
            p.join(1)
            conn.close()
            del running[i]
            if progress is not None:
                progress(results[i])
    return [results[i] for i in range(len(jobs_list))]


# --- the table ------------------------------------------------------------------------------------------------------------------------------------

def table(results):
    """Text: one line per map (the outcomes over its seeds), then one line per equal failure with a count."""
    by_map = defaultdict(list)
    for r in results:
        by_map[r.map].append(r)
    lines = ["%-6s %s  %7s %6s" % ("map", "  ".join("%-6s" % o for o in OUTCOMES), "avg_t", "s/run")]
    for m, rs in by_map.items():
        c = Counter(r.outcome for r in rs)
        lines.append("%-6s %s  %7d %6.1f" % (m, "  ".join("%-6s" % (c[o] or ".") for o in OUTCOMES), sum(r.tick for r in rs) // len(rs), sum(r.seconds for r in rs) / len(rs)))
    total = Counter(r.outcome for r in results)
    lines.append("%-6s %s  %7d %6.1f" % ("all", "  ".join("%-6s" % (total[o] or ".") for o in OUTCOMES), sum(r.tick for r in results) // max(1, len(results)),
                                         sum(r.seconds for r in results) / max(1, len(results))))
    groups = defaultdict(list)
    for r in results:
        for n, d, t in r.findings:
            groups[n].append((r, d, t))
    if groups:
        lines += ["", "failures (equal ones are one line):"]
        for n, items in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            r, d, t = items[0]
            lines.append("%4d x %s" % (len(items), n))
            lines.append("       first: map %s seed %d tick %d: %s%s" % (r.map, r.seed, t, d[:160], "  [%s]" % r.session if r.session else ""))
            if r.replay_command:
                lines.append("       look:  " + r.replay_command)
    stuck = [r for r in results if r.outcome in ("stuck", "hang") and r.session]
    if stuck:
        lines += ["", "%d stuck / hang runs kept (sessions/<map>-<seed>); the first ones:" % len(stuck)] + ["  map %s seed %d tick %d  %s" % (r.map, r.seed, r.tick, r.session) for r in stuck[:8]]
    return "\n".join(lines)


def write_csv(path, results):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["map", "seed", "outcome", "tick", "seconds", "findings", "session", "replay"])
        for r in results:
            w.writerow([r.map, r.seed, r.outcome, r.tick, "%.1f" % r.seconds, "; ".join(sorted({n for n, _, _ in r.findings})), r.session, r.replay])


# --- the baseline: what the bot won before (docs/playtest-baseline.csv) ----------------------------------------------------------------------------------

BASELINE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "docs", "playtest-baseline.csv")
BASELINE_HEAD = ["map", "seed", "mode", "result", "tick", "hero_deaths"]


def mode_of(r):
    """The baseline's mode column: normal, immortal, and with the fitted party fit, fit-immortal (the old rows keep their two values)."""
    if r.party == "fit":
        return "fit-immortal" if r.immortal else "fit"
    return "immortal" if r.immortal else "normal"


def read_baseline(path=BASELINE_FILE):
    """`{(map, seed, mode): (result, tick, deaths)}` of the baseline file (numbers only: map numbers, results, ticks); {} when there is none."""
    out = {}
    try:
        with open(path, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                out[(row["map"], int(row["seed"]), row["mode"])] = (row["result"], int(row["tick"]), int(row["hero_deaths"]))
    except OSError:
        pass
    return out


def write_baseline(path, results):
    """The bot runs of this batch go into the file (rows of other maps / seeds / modes already there stay), sorted by map number, seed, mode."""
    rows = read_baseline(path)
    for r in results:
        if r.player != "monkey":
            rows[(r.map, r.seed, mode_of(r))] = (r.outcome, r.tick, r.deaths)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(BASELINE_HEAD)
        for (m, seed, mode), (res, tick, deaths) in sorted(rows.items(), key=lambda kv: (int(kv[0][0]), kv[0][1], kv[0][2])):
            w.writerow([m, seed, mode, res, tick, deaths])


def compare_baseline(results, baseline):
    """`(lines, bad)`: a run the baseline has as `won` that is not won now is `won-before / not-now` (bad); a run that is won now and was not is listed as `now-won`."""
    lines, bad = [], 0
    for r in results:
        if r.player == "monkey":
            continue
        old = baseline.get((r.map, r.seed, mode_of(r)))
        if old is None:
            continue
        if old[0] == "won" and r.outcome != "won":
            bad += 1
            lines.append("won-before / not-now: map %s seed %d %s: won at tick %d, now %s at tick %d" % (r.map, r.seed, mode_of(r), old[1], r.outcome, r.tick))
        elif old[0] != "won" and r.outcome == "won":
            lines.append("now-won: map %s seed %d %s: %s before, won at tick %d" % (r.map, r.seed, mode_of(r), old[0], r.tick))
    return lines, bad


# --- the loop: failures, known ones, results.json, --rerun ---------------------------------------------------------------------------------------------

KNOWN_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "docs", "playtest-known.md")


def is_failure(r):
    """crash, broken and hang are failures; `stuck` only for a player that has a goal and cannot die (the bot under `--immortal`: a stuck monkey says nothing, a stuck
    bot of a normal run is a measurement, `lost` is one too)."""
    return r.outcome in ("crash", "broken", "hang") or (r.outcome == "stuck" and r.player != "monkey" and r.immortal)


def load_known(path=KNOWN_FILE):
    """`docs/playtest-known.md`: table rows `| signature | maps | reason | spec |`; maps = `*` or a comma list.  Returns [(signature, set of maps or None)]."""
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                if line.startswith("|") and len(cells) >= 3 and cells[0] and not set(cells[0]) <= set("-: ") and cells[0].lower() != "signature":
                    out.append((cells[0].strip("`"), None if cells[1] in ("*", "") else {m.strip() for m in cells[1].split(",")}))
    except OSError:
        pass
    return out


def is_known(sig, map_name, known):
    return any(k == sig and (maps is None or map_name in maps) for k, maps in known)


def results_dict(meta, results, known=None):
    """The `results.json` content: the batch settings, one entry per finished run, the failures grouped by signature."""
    known = load_known() if known is None else known
    runs = []
    groups = defaultdict(list)
    for r in results:
        sig = r.signature
        runs.append({"map": r.map, "seed": r.seed, "player": r.player, "immortal": r.immortal, "party": r.party or "fresh", "result": r.outcome, "tick": r.tick, "seconds": round(r.seconds, 1),
                     "failure": is_failure(r), "signature": sig, "known": bool(sig) and is_known(sig, r.map, known), "session": r.session, "replay_command": r.replay_command,
                     "replay_verify": r.replay, "detail": r.findings[0][1] if r.findings else r.note, "tick_of_finding": r.findings[0][2] if r.findings else None,
                     "signatures": sorted({n for n, _, _ in r.findings})})
        if is_failure(r) and sig:
            groups[sig].append("%s:%d" % (r.map, r.seed))
    return {"meta": meta, "runs": runs,
            "failures": [{"signature": sig, "count": len(v), "known": all(is_known(sig, k.split(":")[0], known) for k in v), "runs": v} for sig, v in sorted(groups.items(), key=lambda kv: -len(kv[1]))]}


def write_results(path, meta, results):
    """Atomic: an interrupted batch keeps what finished."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(results_dict(meta, results), f, indent=1)
    os.replace(tmp, path)


def exit_code(results, known=None):
    """1 when a failure that is not on the known list was found, else 0."""
    known = load_known() if known is None else known
    return 1 if any(is_failure(r) and not is_known(r.signature, r.map, known) for r in results) else 0


def rerun_plan(directory):
    """(meta, [(map, seed)], {signature: [run keys]}) of the failures of the batch in `directory`."""
    with open(os.path.join(directory, "results.json"), encoding="utf-8") as f:
        d = json.load(f)
    fails = [r for r in d["runs"] if r["failure"]]
    sigs = defaultdict(list)
    for r in fails:
        sigs[r["signature"]].append("%s:%d" % (r["map"], r["seed"]))
    return d["meta"], [(r["map"], r["seed"]) for r in fails], dict(sigs)


def rerun_report(old_sigs, results):
    """Per signature: the runs that do not show it any more (fixed), those that still do, and those that show one they did not have before (new).  Lines of text."""
    now = defaultdict(list)
    for r in results:
        if is_failure(r):
            for n in {n for n, _, _ in r.findings} or {r.signature}:
                now[n].append("%s:%d" % (r.map, r.seed))
    lines = []
    for sig, runs in old_sigs.items():
        for word, some in (("fixed", [k for k in runs if k not in now[sig]]), ("still", [k for k in runs if k in now[sig]])):
            if some:
                lines.append("%-8s %s  (%s)" % (word, sig, ", ".join(some)))
    for sig, runs in now.items():
        some = [k for k in runs if k not in old_sigs.get(sig, ())]
        if some:
            lines.append("%-8s %s  (%s)" % ("new", sig, ", ".join(some)))
    return lines
