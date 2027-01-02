"""Catching up, for simultaneous rooms (?stream=1): ?catch_up=1 or LITHOS_CATCH_UP=1, off by default;
"early" instead of 1 starts sooner and stays slower.

A translation is often longer to say than its source, and each clip waits until the ones before it are over. So a
language's voice falls behind a speaker who does not pause, and it stays behind. A Pace, one per language of a room,
estimates how far: the seconds of voice sent that a listener who plays them one after another has still to hear. The
next clips are then made faster, by SPEEDS or EARLY, at the same pitch: the sound of every voice is cut into short
frames, which are laid closer together where they fit best (Stretch). One clip differs from the one before by STEP at
most.
"""
import os
import time

from engines.base import RATE, AudioStream


def switch(value):
    """What ?catch_up= or LITHOS_CATCH_UP asks for: False, True or "early"."""
    value = value.lower()
    return value if value == "early" else value not in ("0", "", "false")


CATCH_UP_DEFAULT = switch(os.environ.get("LITHOS_CATCH_UP", "0"))
# (seconds behind, speed): the last one reached counts. Faster than this is hard to follow.
SPEEDS = ((2.5, 1.1), (5.0, 1.2), (8.0, 1.3))
# For policies with many short pieces (alignatt): each waits a little, and few are ever 2.5 s behind.
EARLY = ((1.0, 1.1), (2.0, 1.2))
STEP = 0.1
# Seconds of voice for a character of text, until this language's own clips say better.
SECONDS_PER_CHAR = 0.07


def speed_for(behind, speeds=SPEEDS):
    return next((speed for s, speed in reversed(speeds) if behind >= s), 1.0)


class Pace:
    """How far one language's voice is behind, and how fast it speaks. `early`: by EARLY. `clock`: for tests."""

    def __init__(self, clock=time.perf_counter, early=False):
        self.clock, self.table = clock, EARLY if early else SPEEDS
        self.over_at = 0.0          # when a listener has heard everything sent
        self.speed = 1.0            # of the last clip
        self.per_char = SECONDS_PER_CHAR

    def behind(self):
        return max(0.0, self.over_at - self.clock())

    def speeds(self, texts):
        """The speed of each of these clips, which are made at once: each waits for those before it too."""
        out, behind, speed = [], self.behind(), self.speed
        for text in texts:
            want = speed_for(behind, self.table)
            speed = round(min(speed + STEP, max(speed - STEP, want)), 2)
            out.append(speed)
            behind += len(text) * self.per_char / speed
        return out

    def said(self, seconds, text="", speed=1.0, at=None):
        """A clip has been sent, from `at` (clock) on."""
        self.over_at = max(self.over_at, self.clock() if at is None else at) + seconds
        self.speed = speed
        if len(text) >= 20 and seconds:
            self.per_char += 0.2 * (seconds * speed / len(text) - self.per_char)


# ---------------------------------------------------------------- faster at the same pitch

class Stretch:
    """24 kHz PCM16 in, the same said `speed` times as fast out, in chunks of any size (feed, then flush). Half-
    overlapping frames are taken from the input every HOP * speed samples and laid HOP apart. Each is moved by up to
    REACH to where it continues the frame before it best, so that the waves meet and the pitch stays."""

    HOP = RATE // 50                # 20 ms: a frame is 40 ms
    REACH = RATE // 100             # 10 ms: a period of a voice of 100 Hz

    def __init__(self, speed):
        import numpy as np
        self.speed, self.odd = speed, b""
        self.pcm = np.zeros(0, dtype=np.float32)
        self.base = 0               # where self.pcm[0] is in the input
        self.frame = 0              # frames laid
        self.at = 0                 # where the input goes on from what was laid
        self.rise = np.sin(np.pi / 2 * (np.arange(self.HOP) + 0.5) / self.HOP).astype(np.float32) ** 2

    def feed(self, data):
        import numpy as np
        data = self.odd + data
        self.odd = data[len(data) & ~1:]
        self.pcm = np.concatenate([self.pcm, np.frombuffer(data[:len(data) & ~1], dtype="<i2").astype(np.float32)])
        hop, reach, out = self.HOP, self.REACH, []
        end = self.base + len(self.pcm)
        if self.frame == 0 and end >= hop:
            out.append(self.pcm[:hop])
            self.frame, self.at = 1, hop
        while self.frame:
            want = round(self.frame * hop * self.speed)
            if end < max(want + reach, self.at) + 2 * hop:
                break
            last = self.pcm[self.at - self.base:][:hop]             # how the sound would go on
            first = max(want - reach, self.base)
            near = self.pcm[first - self.base:want + reach + hop - self.base]
            power = np.concatenate([[0.0], np.cumsum(near.astype(np.float64) ** 2)])
            power = power[hop:] - power[:-hop]
            fit = np.correlate(near, last, "valid") / np.sqrt(power + hop)
            start = first + int(np.argmax(fit - 1e-6 * np.abs(np.arange(len(fit)) + first - want)))
            out.append(last * (1 - self.rise) + self.pcm[start - self.base:][:hop] * self.rise)
            self.frame, self.at = self.frame + 1, start + hop
            drop = min(self.at, round(self.frame * hop * self.speed) - reach) - self.base
            if drop > RATE:
                self.pcm, self.base = self.pcm[drop:], self.base + drop
        return self._bytes(out)

    def flush(self):
        """The end, as it is."""
        rest = self.pcm[self.at - self.base:]
        self.pcm, self.at = self.pcm[:0], self.base
        return self._bytes([rest])

    @staticmethod
    def _bytes(parts):
        import numpy as np
        if not parts:
            return b""
        return np.clip(np.rint(np.concatenate(parts)), -32768, 32767).astype("<i2").tobytes()


def faster(audio, speed):
    """Bytes, or an AudioStream, `speed` times as fast."""
    if not audio or speed == 1:
        return audio
    s = Stretch(speed)
    if not isinstance(audio, AudioStream):
        return s.feed(audio) + s.flush()

    def chunks():
        try:
            for chunk in audio.chunks:
                if out := s.feed(chunk):
                    yield out
            if out := s.flush():
                yield out
        finally:
            audio.chunks.close()
    return AudioStream(chunks())
