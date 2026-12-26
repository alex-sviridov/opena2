"""Cutscenes (m1, docs/engine/cutscenes.md): the chapter videos and the start-up chain as pure data + a frame source.  No pygame, no clock:
the shell's `Cutscene` screen asks for frames and decides what to show.

`video_paths(fs, code)`: `video\\<cutpaths.txt line code>\\NN.smk` for NN = 1, 2, ... while the file exists (CONFIRMED `0x48f919`, shell.md 6).
`Fades`: the `.reg` fade records and the exe's per-frame palette scaling (CONFIRMED `0x4c38d1` / `0x4c4561`, shell.md 6).
`Pacer`: when a frame is due and when its picture is dropped (`smackw32.dll`, cutscenes.md 4.1); the clock and the sound position are arguments.
`Run`: one video, `step()` yields `CutFrame`s (pixels, the faded palette, the frame's audio) in order."""

from dataclasses import dataclass

import numpy as np

from allods2 import reg as regmod
from allods2.formats import smacker
from allods2.text import decode_text

CUTPATHS = "main/text/cutpaths.txt"
TITLES = "main/text/cutscene.txt"
LOGOS = ("video/logos/publisher.smk", "video/logos/nival.smk")       # the start-up chain: the intro (code 0) follows through `video_paths`
INTRO = 0


def cut_names(fs):
    """The directory names of the codes (`cutpaths.txt`, one per line)."""
    try:
        return [ln.strip() for ln in decode_text(fs.read(CUTPATHS)).splitlines() if ln.strip()]
    except (KeyError, OSError):
        return []


def cut_titles(fs):
    """The titles of the Cut Scenes list (`cutscene.txt`, one per code)."""
    try:
        return [ln.strip() for ln in decode_text(fs.read(TITLES)).splitlines() if ln.strip()]
    except (KeyError, OSError):
        return []


def video_paths(fs, code):
    """The files of chapter video `code`, in play order (NN = 1, 2, ... while the file exists)."""
    names = cut_names(fs)
    if not 0 <= code < len(names):
        return []
    out, n = [], 1
    while fs.exists("video/%s/%02d.smk" % (names[code], n)):
        out.append("video/%s/%02d.smk" % (names[code], n))
        n += 1
    return out


@dataclass(frozen=True)
class Fading:
    start: int
    end: int
    fade0: float
    fade1: float


def load_fadings(fs, path):
    """The `Fading<n>` records of the `.reg` next to `path` (`video/x/01.smk` -> `video/x/01.reg`); none when the file is missing."""
    rp = path[:-4] + ".reg"
    if not fs.exists(rp):
        return []
    r = regmod.load_reg(rp, fs)
    n = int(r.get("Common/nFadings", 0) or 0)
    out = []
    for i in range(1, n + 1):
        sec = "Fading%d/" % i
        out.append(Fading(int(r[sec + "startframe"]), int(r[sec + "endframe"]), float(r[sec + "startfade"]), float(r[sec + "endfade"])))
    return out


class Fades:
    """The fade engine of `0x4c399a`: per frame, a record whose `start` equals the frame starts (`fade = fade0`, `step = (fade1 - fade0) / len`,
    `len = end - start`); an active record then does `fade += step` (float32), `len -= 1` and the palette is `trunc(byte * fade)`; at 0 it stops and
    the last palette stays (nothing sets the raw one again until the Smacker palette changes)."""

    def __init__(self, fadings):
        self.fadings = list(fadings)
        self.active = False
        self.fade = np.float32(1.0)
        self.step = np.float32(0.0)
        self.left = 0
        self.held = None            # the palette a finished fade leaves on screen (None = the raw one)

    def palette(self, frame, raw, changed):
        """The palette to show on `frame` (0-based) when the Smacker palette is `raw` ((256, 3) uint8) and `changed` says whether this frame carried a new one."""
        for f in self.fadings:
            if f.start == frame:
                ln = f.end - f.start
                self.fade = np.float32(f.fade0)
                self.step = np.float32((np.float32(f.fade1) - np.float32(f.fade0)) / np.float32(ln)) if ln else np.float32(0.0)
                self.left = ln
                self.active = True
                self.held = None
        if self.active:
            self.fade = np.float32(self.fade + self.step)
            self.left -= 1
            out = (raw.astype(np.float32) * self.fade).astype(np.uint8)         # trunc toward zero; fade stays in 0..1
            if self.left <= 0:
                self.active = False
                self.held = out
            return out
        if self.held is not None and not changed:
            return self.held
        self.held = None
        return raw


class Pacer:
    """The frame timing of `smackw32.dll` (CONFIRMED, DLL addresses).  With sound the clock is the play position `pos` (sample frames played since the video began); without
    (`rate` 0) it is the wall clock `now_ms`.  Per frame: `due` until True, then `feed` with the length of the frame's sound, then `late`: True = drop the picture.

    Sound (`SmackWait 0x10007850`, feed `0x10005dd0`, late test `0x10006180`): frame k is due at `base + k * frame`, its picture is dropped at half a second and one frame
    after that or later (`track+0x28` starts at bytes per second * 512, in 1/1024 byte: `0x1000575b`).  There is no limit on the drops in a row and the last frame is not spared.
    When the sound ran dry, silence of `lead - n` goes in before the frame's own sound and moves `base` by as much, so the video is on time again instead of late.
    No sound (`0x100078ea`): a frame more than one frame time behind restarts the schedule from now (the lag is forgiven) and nothing is ever dropped."""

    UNIT = 1024                                             # the DLL counts in 1/1024 byte, here 1/1024 sample frame
    SLACK_BYTES = 8                                         # `SmackWait` adds 8 bytes to the position (`0x100078b7`)

    def __init__(self, frame_ms, rate=0, lead=0, sample_bytes=4):
        self.frame_ms = frame_ms
        self.rate = rate
        self.lead = lead                                    # the longest sound chunk in sample frames (`track+0x38`, the header's audio size): about a second
        self.slack = self.SLACK_BYTES // sample_bytes
        self.unit = int(rate * self.UNIT * frame_ms / 1000)         # one frame time (`track+0x1c`)
        self.nominal = 0                                    # `track+0x20`: the due time of the next frame after `base`
        self.margin = rate * self.UNIT // 2                 # `track+0x28` - `track+0x20`: half a second
        self.base = 0                                       # `track+0x24`
        self.queued = 0                                     # `track+0x2c`: all the sound given to the device so far
        self.next_ms = None                                 # `smk+0x420`, the wall clock

    def due(self, now_ms, pos=0):
        """The time of the next frame has come.  Without sound a True books the frame: ask once per frame."""
        if self.rate:
            return pos + self.slack >= self.base + self.nominal // self.UNIT
        if self.next_ms is None:                            # DECISION: the first frame shows at once (the DLL waits one frame time; every shipped video has sound)
            self.next_ms = now_ms + self.frame_ms
            return True
        if now_ms < self.next_ms:
            return False
        self.next_ms += self.frame_ms
        if now_ms - self.next_ms > self.frame_ms:
            self.next_ms = now_ms + self.frame_ms
        return True

    def feed(self, n, pos=0):
        """The frame brings `n` sample frames of sound while the device is at `pos`: returns the silence to queue before them."""
        if not self.rate:
            return 0
        self.nominal += self.unit
        pad = 0
        if n:
            if self.queued and pos >= self.queued:          # ran dry (`track+0x58`)
                pad = max(0, self.lead - n)
            self.base += pad
            self.queued += pad + n
        if self.base + self.nominal // self.UNIT > self.queued:             # less sound than video: the schedule goes on from the end of the sound (`0x10006162`)
            self.base, self.nominal = self.queued, 0
        return pad

    def late(self, n, pos=0):
        """After `feed`: the picture of this frame is dropped.  A frame without sound (`n` 0) never is (`0x100061b1`)."""
        return bool(self.rate and n) and pos >= self.base + (self.nominal + self.margin) // self.UNIT


@dataclass
class CutFrame:
    index: int
    pixels: np.ndarray                  # (h, w) uint8 palette indices
    palette: np.ndarray                 # (256, 3) uint8, after the fade
    audio: np.ndarray = None            # (n, 2) int16 at `Run.sample_rate`
    dropped: bool = False               # late: `pixels` is still the previous picture, `palette` is this frame's


class Run:
    """One video being played: `step()` decodes the next frame, None at the end.  `sound(audio)` is called between the sound and the picture of each frame; True drops the picture."""

    def __init__(self, fs, path, sound=None):
        self.path = path
        self.video = smacker.load(path, fs)
        self.fades = Fades(load_fadings(fs, path))
        self._it = self.video.decode(sound)
        self._pal = None
        self.frame = 0

    @property
    def width(self):
        return self.video.width

    @property
    def height(self):
        return self.video.height

    @property
    def frame_ms(self):
        return self.video.frame_ms

    @property
    def sample_rate(self):
        return self.video.sample_rate

    @property
    def lead(self):
        """The longest sound chunk of the first track in sample frames (the header's audio size)."""
        for size, word in zip(self.video.audio_size, self.video.audio_rate):
            if word & 0xFFFFFF:
                return (size & ~3) // self.sample_bytes
        return 0

    @property
    def sample_bytes(self):
        """Bytes of one sample frame of the first track as the DLL plays it (bit 29 = 16-bit, bit 28 = stereo)."""
        for word in self.video.audio_rate:
            if word & 0xFFFFFF:
                return (2 if word & 0x20000000 else 1) * (2 if word & 0x10000000 else 1)
        return 4

    @property
    def frames(self):
        return self.video.frames

    def step(self):
        f = next(self._it, None)
        if f is None:
            return None
        changed = self._pal is None or not np.array_equal(f.palette, self._pal)
        self._pal = f.palette
        pal = self.fades.palette(f.index, f.palette, changed)
        self.frame = f.index + 1
        return CutFrame(f.index, f.pixels, pal, f.audio, f.dropped)
