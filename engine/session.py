"""Play sessions: the command log, the crash log and the replay (docs/superpowers/specs/2026-11-05-prototype-j4-design.md).

A session directory holds `session.json` (map, seed, difficulty, the player's commands by tick), `final.json` (tick, result,
world hash, why it ended) and `engine.log`.  The simulation is deterministic from the seed and the commands, so
`replay_session` reproduces the run and its `World.dump_hash`.  A mission resumed from a save also holds `start.sav` (the live world at the session
start, RNG and tick included; the commands keep their absolute ticks) and `replay_session` starts from it; a headless run may take a hash mark every
`MARK_EVERY` ticks (`session.json` `marks`) so `first_difference` can name the interval where a replay parts from the run.  Sessions without
`start.sav` / `marks` (older ones) replay as before.  No pygame here.
"""

import dataclasses
import json
import logging
import os
import subprocess
import time
import traceback

from engine.sim import Simulation, replay
from engine.sim import commands as commands_mod
from engine.world import DEFAULT_DIFFICULTY, World

FORMAT = 1
FLUSH_SECONDS = 10.0
MARK_EVERY = 1024                    # ticks between two hash marks (headless runs; a mark costs one `dump_hash`: 3-17 ms on the campaign maps)
START_FILE = "start.sav"
LOGGER = "engine"


def _subclasses(cls):
    for s in cls.__subclasses__():
        yield s
        yield from _subclasses(s)


def _command_classes():
    from engine.sim import movement, spells      # noqa: F401  (make sure every Command subclass is imported)
    return {c.__name__: c for c in _subclasses(commands_mod.Command)}


def _plain(v):
    return [_plain(x) for x in v] if isinstance(v, (tuple, list)) else v


def _tupled(v):
    return tuple(_tupled(x) for x in v) if isinstance(v, list) else v


def encode_command(cmd):
    return {"t": type(cmd).__name__, **{f.name: _plain(getattr(cmd, f.name)) for f in dataclasses.fields(cmd)}}


def decode_command(d):
    d = dict(d)
    cls = _command_classes()[d.pop("t")]
    return cls(**{k: _tupled(v) for k, v in d.items()})


def build_game(map_arg, install=None, seed=None, difficulty=DEFAULT_DIFFICULTY, vision=False, roster=None, reserve_ids=(), assets=None):
    """The world of a campaign map as the game starts it: the map script, the party at the drop cell, the AI.
    Returns `(world, assets)`; both `play` and `replay` come through here.  `roster` (`engine.party.Roster`) + `reserve_ids`: the campaign's carried
    party instead of the fresh one (`engine.campaign.CampaignGame.start_mission`)."""
    from allods2.assets import AssetCache
    from allods2.cli import open_map
    from engine.sim import triggers
    assets = assets or AssetCache(install)
    m = open_map(map_arg, install)
    world = World.from_map(m, assets, seed=seed, difficulty=difficulty, reserve_ids=reserve_ids)
    world.map_arg = str(map_arg)                        # what `open_map` needs again: a mission save names it (engine/missionsave.py)
    world.difficulty = difficulty
    triggers.enable(world, m, assets=assets, roster=roster)
    if vision:
        from engine.sim import vision as vision_mod
        vision_mod.enable(world)
        vision_mod.vision_system(world, [])
    return world, assets


def git_id():
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        rev = subprocess.run(["git", "rev-parse", "HEAD"], cwd=here, capture_output=True, text=True, timeout=5).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "."], cwd=here, capture_output=True, text=True,
                               timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return (rev + ("+dirty" if dirty else "")) if rev else "unknown"


def sessions_root():
    return os.environ.get("ALLODS2_SESSIONS") or os.path.join(os.path.expanduser("~"), ".allods2", "sessions")


def new_session_dir(map_arg, out=None):
    if out:
        os.makedirs(out, exist_ok=True)
        return out
    name = os.path.basename(str(map_arg).rstrip("/\\"))
    name = os.path.splitext(name)[0] or "map"
    d = os.path.join(sessions_root(), "%s-%s" % (name, time.strftime("%Y%m%d-%H%M%S")))
    os.makedirs(d, exist_ok=True)
    return d


def player_commands(log):
    """The log entries a replay needs: everything but the AI's own (it regenerates those)."""
    return [(t, c) for t, c in log if not getattr(c, "ai", False)]


def mark_system(marks, every=MARK_EVERY):
    """A system for `Simulation.systems` (last in the list): after the step of every `every`-th tick append `[tick, world hash]` to `marks`.  The live run and
    the replay use the same one, so the two lists compare mark by mark.  It only reads the world."""
    def system(world, commands):
        if world.tick % every == 0 and world.tick:
            marks.append([world.tick, world.dump_hash()])
    return system


def first_difference(recorded, got, start, end):
    """Where a replay parts from the recorded run, as text: the tick interval `(a, b]` of the first differing hash mark (a = the previous mark, or the
    session's start tick); when every mark agrees (or none was taken) the stretch after the last one up to `end`."""
    prev = start
    for (t, h), (t2, h2) in zip(recorded, got):
        if t != t2 or h != h2:
            return "ticks %d-%d (the hash mark of tick %d differs)" % (prev, t, t)
        prev = t
    if len(recorded) != len(got):
        return "ticks %d-%d (the run took %d marks, the replay %d)" % (prev, end, len(recorded), len(got))
    return "ticks %d-%d (after the last agreeing mark)" % (prev, end)


class Recorder:
    """Writes the session files.  `attach(sim)` once the simulation exists; `frame()` from the main loop flushes every
    `FLUSH_SECONDS`; `finish(reason)` writes everything (also after a crash)."""

    def __init__(self, directory, map_arg, seed, difficulty, size=None, clock=time.monotonic, marks=False, resumed=False):
        self.dir = directory
        self.resumed = resumed                          # a mission resumed from a save: `attach` stores the world as it is (`start.sav`)
        self.marks = [] if marks else None              # [[tick, hash]]: taken after the step of every `MARK_EVERY`-th tick
        self.header = {"format": FORMAT, "map": str(map_arg), "seed": seed, "difficulty": difficulty,
                       "size": list(size) if size else None, "engine": git_id(),
                       "started": time.strftime("%Y-%m-%dT%H:%M:%S")}
        self.sim = None
        self.clock = clock
        self._next = clock() + FLUSH_SECONDS
        self._handler = None

    def path(self, name):
        return os.path.join(self.dir, name)

    def start_logging(self):
        h = logging.FileHandler(self.path("engine.log"), encoding="utf-8")
        h.setLevel(logging.INFO)
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root = logging.getLogger(LOGGER)
        root.setLevel(logging.INFO)
        root.addHandler(h)
        self._handler = h

    def stop_logging(self):
        if self._handler is not None:
            logging.getLogger(LOGGER).removeHandler(self._handler)
            self._handler.close()
            self._handler = None

    def save_campaign(self, blob):
        """A campaign mission: the campaign's state at the mission start (`CampaignGame.snapshot`), so `replay` can rebuild the carried party."""
        with open(self.path("campaign.pkl"), "wb") as f:
            f.write(blob)
        self.header["campaign"] = True

    def attach(self, sim):
        """The simulation exists: a resumed mission's world is written as it is now (after the simulation's own setup, so a replay starts from the state
        the first step sees; it holds the RNG state and the tick), the hash marks join the systems."""
        self.sim = sim
        if self.resumed:
            from engine import missionsave
            with open(self.path(START_FILE), "wb") as f:
                f.write(missionsave.world_to_save(sim.world).pack())
            self.header["start"] = START_FILE
            self.header["start_tick"] = sim.world.tick
        if self.marks is not None:
            self.header["marks_every"] = MARK_EVERY
            sim.systems.append(mark_system(self.marks))
        self._write_commands()

    def frame(self, *_):
        if self.sim is not None and self.clock() >= self._next:
            self._next = self.clock() + FLUSH_SECONDS
            self._write_commands()

    def _atomic(self, name, obj):
        tmp = self.path(name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, separators=(",", ":"))
        os.replace(tmp, self.path(name))

    def _write_commands(self):
        log = player_commands(self.sim.log) if self.sim is not None else []
        self._atomic("session.json", {**self.header, **({"marks": self.marks} if self.marks is not None else {}),
                                      "commands": [[t, encode_command(c)] for t, c in log]})

    def finish(self, reason, error=None):
        """Write session.json and final.json; `error` is a formatted traceback (goes to engine.log too)."""
        if error:
            logging.getLogger(LOGGER).error("crash:\n%s", error)
        final = {"reason": reason}
        if self.sim is not None:
            from engine.sim import triggers
            w = self.sim.world
            final.update(tick=w.tick, result=triggers.result(w), hash=w.dump_hash())
            if self.marks is not None:
                final["marks"] = self.marks
            self._write_commands()
        self._atomic("final.json", final)
        self.stop_logging()
        return final


def crash_text():
    return traceback.format_exc()


def load_session(path):
    p = os.path.join(path, "session.json") if os.path.isdir(path) else path
    with open(p, encoding="utf-8") as f:
        s = json.load(f)
    if s.get("format") != FORMAT:
        raise ValueError("%s: session format %r, expected %d" % (p, s.get("format"), FORMAT))
    s["commands"] = [(t, decode_command(c)) for t, c in s["commands"]]
    s["dir"] = os.path.dirname(p)
    return s


def replay_session(path, install=None, ticks=None, on_start=None, on_tick=None, step_crash=False):
    """Run a recorded session headless.  Returns `(world, final)` with `final` = tick / result / hash as `Recorder.finish`
    writes them; `on_start(world, assets, session)` and `on_tick(world, commands)` (after each step) are the hooks of the audio log: with `on_tick` the sound events are kept for the consumer
    (they are not part of the hash); `ticks` defaults to the recorded final tick (the last command's tick + 1 when there is no final.json).  `step_crash`: the
    run ended in an exception inside a step (a playtest crash): one more step is played and `got["crash"]` names the exception (`engine.playtest.checks.crash_key`)."""
    from engine.sim import triggers
    s = load_session(path)
    final_path = os.path.join(s["dir"], "final.json")
    recorded = None
    if os.path.exists(final_path):
        with open(final_path, encoding="utf-8") as f:
            recorded = json.load(f)
    snap = os.path.join(s["dir"], "campaign.pkl")
    if s.get("start"):                                              # a resumed mission: its world at the session start, tick and RNG as they were
        from engine import missionsave
        with open(os.path.join(s["dir"], s["start"]), "rb") as f:
            loaded = missionsave.world_from_save(f.read(), install=install)
        world, assets = loaded.world, loaded.assets
    elif s.get("campaign") and os.path.exists(snap):                  # a campaign mission: the carried party and the campaign's variables (campaign.md)
        from engine.campaign import CampaignGame
        with open(snap, "rb") as f:
            game = CampaignGame.from_snapshot(f.read(), install)
        world, assets = game.start_mission(int(s["map"]), seed=s["seed"], vision=True)
    else:
        world, assets = build_game(s["map"], install, seed=s["seed"], difficulty=s["difficulty"], vision=True)
    sim = Simulation(world, triggers=True, vision=True, keep_sound_events=on_tick is not None)     # play runs with fog and the dump holds the fog bits
    if s.get("immortal"):                                           # the playtest's oracle option: the same refill system, before the marks
        from engine.playtest import immortal_system
        sim.systems.append(immortal_system)
    marks = [] if s.get("marks_every") else None
    if marks is not None:
        sim.systems.append(mark_system(marks, s["marks_every"]))
    if on_start is not None:
        on_start(world, assets, s)
    start = world.tick
    end = recorded["tick"] if recorded and "tick" in recorded else max((t for t, _ in s["commands"]), default=0) + 1       # an absolute tick
    n = ticks if ticks is not None else max(0, end - start)                   # a resumed mission starts past tick 0
    replay(sim, s["commands"], n, on_tick)
    got = {"tick": world.tick, "result": triggers.result(world), "hash": world.dump_hash(), "marks": marks, "start": start}
    if step_crash:
        from engine.playtest.checks import crash_key
        try:
            replay(sim, s["commands"], 1, on_tick)
        except Exception as e:
            got["crash"] = crash_key(e)
    return world, got, recorded
