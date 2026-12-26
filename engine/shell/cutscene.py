"""The cutscene player (m1, docs/engine/cutscenes.md 4; REA cutscenes-rea.md 1-3): plays videos back to back, then goes on to `then`.

Params: `codes` (chapter videos: each marks its seen-mask bit when it starts, then plays `video\\<cutpaths line>\\NN.smk`, `0x48f919`) or `paths` (the start-up
chain: `publisher`, `nival`, `intro`), `then` / `then_params` (the screen after the last frame or an abort).  A key press or a left / right button press aborts
**everything** still to play (`0x48fc2e` returns 0 and the callers stop; an abort in a logo also skips the intro).  The music is stopped first and not
restarted (the next screen asks for its own), the cursor is hidden, the screen is black around the picture, 640x360 pictures sit 60 px down
(`0x493df0`), the last frame ends the video at once.  The timing is `smackw32.dll`'s (`C.Pacer`, cutscenes.md 4.1): one frame per update at most, clocked by the
sound; more than half a second late a frame keeps its sound and palette but its picture is dropped.  Without the window focus the video stands still."""

import numpy as np

from engine import cutscene as C

from .events import Key, Press
from .scene import Scene, Video
from .screen import Screen


class Cutscene(Screen):
    name = "cutscene"

    def enter(self, codes=(), paths=(), then="menu", then_params=None, **params):
        self.then, self.then_params = then, then_params or {}
        self.queue = []                                     # [(seen-mask code or None, path)]
        fs = self.shell.fs
        for p in paths:
            self.queue.append((None, p))
        for code in codes:
            files = C.video_paths(fs, code) if fs is not None else []
            if fs is not None and files:
                self.queue.append((code, files[0]))
                self.queue.extend((None, f) for f in files[1:])
            elif fs is not None and not self.shell.services.video:
                self.shell.log("video skipped: code %d" % code)
        self.run = None
        self.frame = None                                   # the CutFrame on screen
        self.elapsed = 0.0                                  # wall time since the current video began, ms
        self.dropped = 0                                    # late pictures of the current video that were not decoded
        self.done = False
        self.shell.services.music(None)                     # step 1 of `0x48f919`: the hard stop, even when nothing plays
        self._next_video()

    def exit(self):
        self.shell.services.pcm_stop()

    # -- the queue -----------------------------------------------------------------------------------------------------------------
    def _next_video(self):
        if self.dropped:
            self.shell.log("video: late frames dropped: %d" % self.dropped)
        self.shell.services.pcm_stop()                      # `SmackClose` cuts the sound; the play position starts at 0 again
        while self.queue:
            code, path = self.queue.pop(0)
            if code is not None:                            # the seen bit is set and saved before the first frame (`0x48f988`, `0x440cd2`)
                st = self.shell.settings
                st.videos_seen |= 1 << code
                self.shell.services.save_settings(st)
            try:
                self.run = C.Run(self.shell.fs, path, self._sound)
            except (KeyError, OSError, ValueError) as e:
                self.shell.log("video failed: %s (%s)" % (path, e))
                continue
            self.shell.log("video: %s" % path)
            self.elapsed, self.dropped = 0.0, 0
            heard = not self.shell.settings.mute and self.shell.services.pcm_pos() is not None        # DECISION: muted or no device = the DLL's rule for a video without sound
            self.pacer = C.Pacer(self.run.frame_ms, self.run.sample_rate if heard else 0, self.run.lead, self.run.sample_bytes)
            return True
        self.run = None
        self.done = True
        return False

    def _finish(self):
        self.queue = []
        self.done = True
        return (self.then, self.then_params) if self.then_params else self.then

    # -- input / time --------------------------------------------------------------------------------------------------------------
    def event(self, ev):
        if isinstance(ev, (Key, Press)):                    # `WM_KEYDOWN` / `WM_SYSKEYDOWN` / left / right button down; releases, moves and the wheel do nothing
            self.shell.log("video aborted")
            return self._finish()
        return None

    def update(self, dt_ms):
        if self.run is None:
            return self._finish() if self.done else None
        self.elapsed += dt_ms
        svc = self.shell.services
        # `SmackBufferFocused` 0 (`0x4c39d8`): no palette, no frame, no new sound; what is queued plays out
        if not svc.focused() or not self.pacer.due(self.elapsed, self._pos()):
            svc.pcm(None, 22050)                            # keep the audio queue fed
            return None
        f = self.run.step()
        if f is not None:
            self.frame = f
            self.dropped += f.dropped
        if f is None or f.index + 1 >= self.run.frames:     # the last frame is shown and the video ends at once
            if not self._next_video():
                return self._finish()
        return None

    def _pos(self):
        return self.shell.services.pcm_pos() or 0

    def _sound(self, audio):
        """`SmackDoFrame` (`0x10005c70`): the frame's sound is always queued, then the late test decides on its picture."""
        n = 0 if audio is None else len(audio)
        pad = self.pacer.feed(n, self._pos())
        if n and not self.shell.settings.mute:
            if pad:
                audio = np.concatenate([np.zeros((pad, 2), np.int16), audio])
            self.shell.services.pcm(audio, self.run.sample_rate)
        return self.pacer.late(n, self._pos())

    def scene(self):
        if self.frame is None:
            return Scene([], cursor=False)
        h, w = self.frame.pixels.shape
        ox, oy = self.origin
        return Scene([Video(self.frame.pixels, self.frame.palette, ox + (640 - w) // 2, oy + (0 if h == 480 else 60))], cursor=False)
