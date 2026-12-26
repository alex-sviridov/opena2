"""Video timing as `smackw32.dll` does it (docs/engine/cutscenes.md 4.1): the pacer on synthetic clocks, a made-up video through the decoder and the screen, the backend's position."""

import os
import struct
import time

import numpy as np
import pytest

from allods2.formats.smacker import Smacker
from engine import cutscene as C
from engine.audio.settings import Settings
from engine.shell import Services, Shell, Video

RATE, FRAME, LEAD = 1000, 100, 1000              # 1 sample frame = 1 ms, 10 fps, one second of sound in frame 0


def pacer(**kw):
    return C.Pacer(FRAME, RATE, LEAD, **kw)


def played(k):
    """A pacer after frames 0 .. k-1 were taken on time."""
    p = pacer()
    for i in range(k):
        pos = i * FRAME
        assert p.due(0, pos)
        assert p.feed(LEAD if i == 0 else FRAME, pos) == 0
        assert not p.late(FRAME, pos)
    return p


# -- the pacer -------------------------------------------------------------------------------------------------------------------------

def test_a_frame_is_due_8_bytes_before_its_time():
    p = played(3)
    assert not p.due(10 ** 9, 297) and p.due(0, 298)                     # 8 bytes = two 16-bit stereo sample frames; the wall clock does not matter


@pytest.mark.parametrize("over, dropped", [(599, False), (600, True), (700, True)])
def test_the_picture_is_dropped_at_half_a_second_plus_one_frame(over, dropped):
    p = played(3)
    assert p.feed(FRAME, 300 + over) == 0
    assert p.late(FRAME, 300 + over) is dropped


def test_drops_in_a_row_have_no_limit():
    p = pacer()
    p.feed(LEAD)
    out = []
    for i in range(1, 60):                                               # always 800 behind
        p.feed(FRAME, i * FRAME + 800)
        out.append(p.late(FRAME, i * FRAME + 800))
    assert all(out)


def test_a_frame_without_sound_is_never_dropped():
    p = played(3)
    p.feed(0, 1100)
    assert not p.late(0, 1100)


def test_sound_that_ran_dry_is_padded_back_to_the_lead():
    p = played(3)                                                        # 1200 queued
    assert p.queued == 1200
    pad = p.feed(FRAME, 1200)
    assert pad == LEAD - FRAME and p.queued == 2200
    assert not p.late(FRAME, 1200)                                       # on time again: the pause is forgiven
    assert not p.due(0, 1200) and p.due(0, 1300)                         # the next frame is 100 after the restart


def test_less_sound_than_video_moves_the_schedule_to_the_end_of_the_sound():
    p = pacer()
    p.feed(150)
    assert (p.base, p.nominal) == (0, FRAME * p.UNIT)
    p.feed(10, 100)                                                      # frame 2 would be due at 200, 160 are queued
    assert (p.base, p.nominal) == (160, 0)
    assert p.due(0, 158)


def test_without_sound_the_wall_clock_forgives_the_lag_and_nothing_is_dropped():
    p = C.Pacer(FRAME)
    assert p.due(0) and not p.due(99) and p.due(100)
    assert p.due(250) and p.due(300)                                     # less than a frame behind: the schedule stands
    assert p.due(5000)
    assert not p.due(5099) and p.due(5100)                               # restarted from 5000, no burst of 46 frames
    assert p.feed(FRAME, 9999) == 0 and not p.late(FRAME, 9999)


# -- a made-up video ---------------------------------------------------------------------------------------------------------------------

class Vid(Smacker):
    """Frame i: palette grey i + 1, 100 sample frames of sound (1000 in frame 0), a delta that paints pixel i with i + 1 and leaves the rest."""

    def __init__(self, frames, sound=True):
        self.width, self.height, self.frames, self.frame_ms = 32, 4, frames, float(FRAME)
        self.audio_size, self.audio_rate = (LEAD * 4,) + (0,) * 6, ((0xF0000000 | RATE) if sound else 0,) + (0,) * 6
        self.types, self.keys, self.data_pos = bytes([1 | (2 if sound else 0)] * frames), [False] * frames, 0
        chunks = []
        for i in range(frames):
            au = struct.pack("<IH", 6, LEAD if i == 0 else FRAME) if sound else b""
            chunks.append(bytes([1, 0, 0, i + 1]) + au + bytes([i]))
        self.sizes, self.data = [len(c) for c in chunks], b"".join(chunks)

    @staticmethod
    def _palette(buf, old):
        return np.full((256, 3), buf[2], np.uint8)

    @staticmethod
    def _audio(buf, word):
        return np.ones((struct.unpack("<H", buf)[0], 2), np.int16)

    def _video(self, buf, pix):
        pix.flat[buf[0]] = buf[0] + 1


def test_a_dropped_picture_is_never_decoded_and_later_deltas_paint_over_the_old_one():
    heard = []

    def sound(audio):
        heard.append(len(audio))
        return len(heard) in (2, 3)                                      # frames 1 and 2
    fr = list(Vid(5).decode(sound))
    assert heard == [LEAD] + [FRAME] * 4
    assert [f.dropped for f in fr] == [False, True, True, False, False]
    assert [f.pixels.flat[:5].tolist() for f in fr] == [[1, 0, 0, 0, 0]] * 3 + [[1, 0, 0, 4, 0], [1, 0, 0, 4, 5]]
    assert [int(f.palette[0, 0]) for f in fr] == [1, 2, 3, 4, 5]          # the palette is set on dropped frames too


class Device:
    """A sound device on a hand-moved clock: it plays what was queued and stops at the end of it."""

    def __init__(self):
        self.queued = self.pos = 0
        self.zeros = 0

    def pcm(self, a, rate=0):
        if a is not None:
            self.queued += len(a)
            self.zeros += int((a[:, 0] == 0).sum())

    def stop(self):
        self.queued = self.pos = 0

    def run(self, ms):
        self.pos = min(self.queued, self.pos + ms)


@pytest.fixture
def play(monkeypatch):
    def make(frames, sound=True, device=True, mute=False):
        monkeypatch.setattr(C.smacker, "load", lambda path, fs: Vid(frames, sound))
        monkeypatch.setattr(C, "load_fadings", lambda fs, path: [])
        dev, focus, logs = Device(), [True], []
        svc = Services(video=True, pcm=dev.pcm, pcm_stop=dev.stop, focused=lambda: focus[0], log=logs.append)
        if device:
            svc.pcm_pos = lambda: dev.pos
        st = Settings()
        st.mute = mute
        sh = Shell(None, (640, 480), st, svc)
        sh.dev, sh.focus, sh.logs, sh.left = dev, focus, logs, []
        scr = sh.screens["cutscene"]
        scr.enter(paths=["x.smk"], then="menu")
        scr.dev, scr.focus, scr.logs = dev, focus, logs

        def tick(ms):
            dev.run(ms)
            return scr.update(ms)
        scr.tick = tick
        return scr
    return make


def test_screen_on_time_shows_every_picture_and_one_frame_per_update(play):
    s = play(20)
    seen = []
    for _ in range(400):
        end = s.tick(10)
        if not seen or seen[-1] != s.frame.index:
            seen.append(s.frame.index)
        assert not s.frame.dropped
        if end:
            break
    assert end == "menu" and seen == list(range(20))


def test_screen_late_drops_pictures_but_not_sound_or_palette_and_catches_up(play):
    s = play(30)
    s.tick(0)
    s.tick(700)                                                          # frame 1 is due at 100: 600 late
    assert s.frame.index == 1 and s.frame.dropped and s.dropped == 1
    assert s.dev.queued == LEAD + FRAME
    v = [op for op in s.scene().ops if isinstance(op, Video)][0]
    assert v.pixels.flat[:3].tolist() == [1, 0, 0] and int(v.palette[0, 0]) == 2
    s.tick(0)                                                            # no time passes: frame 2 is 500 late, its picture is decoded
    assert s.frame.index == 2 and not s.frame.dropped and s.frame.pixels.flat[:3].tolist() == [1, 0, 3]
    for _ in range(5):
        s.tick(0)
    assert s.frame.index == 7                                            # caught up at 700
    s.tick(0)
    assert s.frame.index == 7


def test_screen_the_last_frame_is_not_spared(play):
    s = play(2)
    s.tick(0)
    f0 = s.frame
    assert s.tick(900) == "menu" and s.frame.dropped and (s.frame.pixels == f0.pixels).all()
    assert any("late frames dropped: 1" in ln for ln in s.logs)


def test_screen_stands_still_without_the_focus_while_the_sound_plays_out(play):
    s = play(30)
    s.tick(0)
    s.focus[0] = False
    for _ in range(50):
        s.tick(100)
    assert s.frame.index == 0 and s.dev.pos == LEAD and s.dev.queued == LEAD         # the lead ran out, nothing new came
    s.focus[0] = True
    s.tick(0)
    assert s.frame.index == 1 and not s.frame.dropped and s.dev.zeros == LEAD - FRAME            # silence restores the lead; no drop
    s.tick(0)
    assert s.frame.index == 1                                            # and no rush
    s.tick(100)
    assert s.frame.index == 2


@pytest.mark.parametrize("kw", [dict(sound=False), dict(device=False), dict(mute=True)])
def test_screen_without_a_sound_clock_never_drops(play, kw):
    s = play(10, **kw)
    s.tick(0)
    s.tick(5000)
    assert s.frame.index == 1 and not s.frame.dropped
    s.tick(50)
    assert s.frame.index == 1
    s.tick(50)
    assert s.frame.index == 2 and s.dropped == 0


# -- the backend's position ----------------------------------------------------------------------------------------------------------------

class NoFiles:
    def exists(self, path):
        return False

    def read(self, path):
        raise KeyError(path)


def test_backend_position_counts_the_played_sound_only():
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame = pytest.importorskip("pygame")
    from engine.backend_pygame import audio as A
    a = A.Audio(NoFiles())
    if not a.ok:
        assert a.pcm_pos() is None
        pytest.skip("no mixer")
    try:
        assert a.pcm_pos() == 0
        n = A.FREQUENCY // 10
        for _ in range(3):                                               # 0.3 s in three chunks
            a.pcm(np.zeros((n, 2), np.int16))
        last, end = 0, time.monotonic() + 5
        while time.monotonic() < end and last < 3 * n:
            a.pcm(None)
            pos = a.pcm_pos()
            assert last <= pos <= 3 * n
            last = pos
            time.sleep(0.01)
        assert last == 3 * n                                             # it stops at the end of the data
        time.sleep(0.05)
        assert a.pcm_pos() == 3 * n
        a.pcm_stop()
        assert a.pcm_pos() == 0
    finally:
        pygame.mixer.quit()
