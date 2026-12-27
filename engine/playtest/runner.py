"""One playtest run, many runs in processes with a time limit, the table (design 2, 4).

`run_one` plays a map from its start the way `play` builds it (fog on, AI and triggers on) with a player (`commands(world) -> list`: the monkey now), checks
the world every `checks.EVERY` ticks, forks it through save / load now and then, and writes a session (`engine/session.py`, hash marks every 1024 ticks) that
`python -m engine replay --verify` reproduces.  Clean runs delete their session; a crash, a broken check, a stuck run and a hang keep it."""

import csv
import dataclasses
import logging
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
    raise ValueError("no player %r (the bot is step 2: use --monkey)" % kind)


def run_one(name, seed, ticks=DEFAULT_TICKS, player="monkey", immortal=False, out=None, install=None, fork_every=FORK_EVERY, keep=False):
    """Play one map; returns a `Result`.  `out`: the directory the session of a failed run is kept in (`<map>-<seed>`); None = no session files kept."""
    t0 = time.perf_counter()
    res = Result(str(name), seed)
    directory = os.path.join(out, "%s-%d" % (name, seed)) if out else None
    rec = None
    try:
        world, _ = session.build_game(name, install, seed=seed, vision=True)
        sim = make_sim(world, immortal)
        who = make_player(player, seed)
        checks = K.Checks(world)
        if directory:
            rec = session.Recorder(directory, name, seed, world.difficulty, marks=True)
            os.makedirs(directory, exist_ok=True)
            rec.header.update(player=player, immortal=immortal)
            rec.start_logging()
        else:
            rec = None
        if rec is not None:
            rec.attach(sim)
        fork = None
        with K.LogCapture() as logs:
            while world.tick < ticks:
                cmds = who.commands(world)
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
                        res.findings.append(("log: " + r.getMessage().splitlines()[0][:80], r.getMessage()[:300], world.tick))
                    if rec is not None:
                        rec.frame()
                    if fork is None and fork_every and world.tick % fork_every == 0 and world.tick:
                        fork = K.Fork(world, lambda w: make_sim(w, immortal), FORK_TICKS)
                    r = triggers.result(world)
                    if r:
                        res.outcome = r
                        break
                    if checks.stuck():
                        res.outcome = "stuck"
                        break
            else:
                res.outcome = "ticks"
        if res.outcome != "crash" and res.findings:
            res.outcome = "broken"
        res.tick = world.tick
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
        conn.send(Result(str(args[0][0]), args[0][1], "crash", findings=[(K.crash_key(e), str(e), 0)]))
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
