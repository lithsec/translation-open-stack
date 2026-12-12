"""lao-stt's endpointer: krama-stt's (translation-open-stack services/krama-stt/krama_live.py), unchanged, which is
the 2026-12 church evals' Silero endpointer (krama-live-km and fc-live-lo cut utterances with it).

  - Silero VAD v6.2 (the app's model) on 32 ms frames, hysteresis ON 0.5 / OFF 0.35, as a causal endpointer.
  - An utterance closes after SIL_MS (500) of non-speech once it holds MIN_S (3 s) of speech, or after LONE_MS
    (2 s) of silence if it is shorter.
  - At MAX_S (12 s) it is cut at the longest pause (3+ frames under OFF) in its last CAP_BACK_MS (1 s), else at its
    quietest 5 frames; the rest opens the next utterance.
  - PAD_MS (100) of audio is kept before the first speech frame and after the last.

A copy rather than an import: krama-stt is a test-only service whose PR may never merge; this one must stand alone.
"""
from __future__ import annotations

import numpy as np

SR = 16000
FRAME = 512                     # Silero's frame at 16 kHz
FRAME_MS = FRAME * 1000 / SR    # 32 ms
ON, OFF = 0.5, 0.35
SIL_MS, LONE_MS, MIN_S, MAX_S = 500, 2000, 3.0, 12.0
PAD_MS, CAP_BACK_MS = 100, 1000


class Endpointer:
    """The causal endpointer, fed one Silero probability per 32 ms frame.

    feed(p) -> a list of events, each ("start", start_ms) or ("end", start_ms,
    end_ms, reason) with reason "pause" or "cap" (a cap cut's rest opens the
    next utterance at end_ms: a "start" follows in the same list). flush(now)
    closes the utterance under way."""

    def __init__(self):
        self.probs: list[float] = []      # since the utterance started (cap cuts look back 1 s)
        self.probs_from = 0               # frame index of probs[0]
        self.frame = 0
        self.on = False
        self.cur_start: float | None = None
        self.last_sp = 0.0
        self.sil = 0.0

    @property
    def open(self):
        return self.cur_start is not None

    def feed(self, p):
        i = self.frame
        self.frame += 1
        self.probs.append(p)
        self.on = p >= OFF if self.on else p >= ON
        s = self.on
        now = (i + 1) * FRAME_MS
        ev = []
        if self.cur_start is None:
            if s:
                self.cur_start = max(0.0, i * FRAME_MS - PAD_MS)
                self.last_sp = now
                self.sil = 0.0
                ev.append(("start", self.cur_start))
            else:
                self._trim(i)
            return ev
        if s:
            self.sil = 0.0
            self.last_sp = now
        else:
            self.sil += FRAME_MS
        length = now - self.cur_start
        if not s and self.sil >= SIL_MS and (self.last_sp - self.cur_start >= MIN_S * 1000 or self.sil >= LONE_MS):
            ev.append(("end", self.cur_start, min(now, self.last_sp + PAD_MS), "pause"))
            self.cur_start = None
            self._trim(i)
            return ev
        if length >= MAX_S * 1000:
            c = self._cap_cut(i, now)
            ev.append(("end", self.cur_start, c * FRAME_MS, "cap"))
            self.cur_start = c * FRAME_MS
            self.sil = 0.0
            ev.append(("start", self.cur_start))
            # Nothing before the new utterance is looked at again: an hour of speech without a pause stays small.
            if c > self.probs_from:
                self.probs = self.probs[c - self.probs_from:]
                self.probs_from = c
        return ev

    def _p(self, j):
        return self.probs[j - self.probs_from]

    def _cap_cut(self, b, now):
        a = int(max(self.cur_start + MIN_S * 1000, now - CAP_BACK_MS) / FRAME_MS)
        a = max(a, self.probs_from)
        runs = []
        j = a
        while j < b:
            if self._p(j) < OFF:
                q = j
                while q < b and self._p(q) < OFF:
                    q += 1
                if q - j >= 3:
                    runs.append((q - j, (j + q) // 2))
                j = q
            else:
                j += 1
        if runs:
            return max(runs)[1]
        window = [self._p(k) for k in range(a, b)]
        if len(window) < 5:
            return b
        sums = [sum(window[k:k + 5]) for k in range(len(window) - 4)]
        return a + 2 + sums.index(min(sums))

    def _trim(self, i):
        # Keep only what a cap cut could look back to.
        keep = int(CAP_BACK_MS / FRAME_MS) + 2
        if len(self.probs) > keep * 4:
            drop = len(self.probs) - keep
            self.probs = self.probs[drop:]
            self.probs_from += drop

    def flush(self, now_ms):
        if self.cur_start is None:
            return []
        ev = [("end", self.cur_start, now_ms, "flush")]
        self.cur_start = None
        return ev


class Vad:
    """Silero v6.2 on 512-sample frames with its 64-sample context, one connection's state (krama-stt's)."""

    def __init__(self, sess):
        self.sess = sess
        self.state = np.zeros((2, 1, 128), np.float32)
        self.ctx = np.zeros((1, 64), np.float32)
        self.sr = np.array(SR, np.int64)

    def prob(self, frame):
        fr = frame[None, :]
        out, self.state = self.sess.run(None, {"input": np.concatenate([self.ctx, fr], 1), "state": self.state, "sr": self.sr})
        self.ctx = fr[:, -64:]
        return float(out[0, 0])
