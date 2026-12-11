"""krama-stt's live Khmer hearing, without the network: the endpointer, the
growing re-decodes and the commit rule. server.py wires it to a socket and a
thread pool; tests/test_krama_stt.py drives it with a fake model.

The method is lithos-evals-church-bidirectional eval/2026-12-krama-live-km's
"K-live" (hear_krama_live.py, prep.mts), as measured there:

  - Silero VAD v6.2 (the app's model) on 32 ms frames, hysteresis ON 0.5 /
    OFF 0.35, as a causal endpointer. An utterance closes after SIL_MS (500)
    of non-speech once it holds MIN_S (3 s) of speech, or after LONE_MS (2 s)
    of silence if it is shorter. At MAX_S (12 s) it is cut at the longest pause
    (3+ frames under OFF) in its last CAP_BACK_MS (1 s), else at its quietest
    5 frames; the rest opens the next utterance. PAD_MS (100) of audio is kept
    before the first speech frame and after the last.
  - Every STEP_MS (500) of audio, the utterance so far is decoded greedily
    (CTC argmax), each character keeping its frame time. One decode per
    connection at a time: a tick that finds the connection's decode still
    running is skipped (the next one decodes the newer audio).
  - A partial keeps only characters that start at least EDGE_MS (500) before
    the audio heard: 3 in 4 revisions between consecutive decodes fall in the
    last 0.5 s, and the raw edge splits words.
  - The final is one greedy decode of the whole utterance (a beam-5 final
    segments words differently from the partials the cutter already cut).

What goes to the client (server.py, Protocol): `committed` (append-only text of
the utterance under way, never revised), `partial` (the latest held-back decode,
whole: committed text plus a revisable tail) and `final` (the text of record).

The commit rule. A held-back decode H that still starts with the committed text
C commits H's rest. One that rewrote part of C (10% of revisions reach back 3 s
or more) commits only its characters that start after C's last character ended
(plus one frame), so nothing is committed twice and nothing is taken back: the
final replaces it all, as for every streaming recogniser the app takes.

Nothing here logs audio or text.
"""
from __future__ import annotations

from dataclasses import dataclass, field

SR = 16000
FRAME = 512                     # Silero's frame at 16 kHz
FRAME_MS = FRAME * 1000 / SR    # 32 ms
ON, OFF = 0.5, 0.35
SIL_MS, LONE_MS, MIN_S, MAX_S = 500, 2000, 3.0, 12.0
STEP_MS, EDGE_MS, PAD_MS, CAP_BACK_MS = 500, 500, 100, 1000
MIN_DECODE_MS = 300             # no partial decode of less audio than this
SPIKE_MS = 80                   # a CTC character's end: at most 2 frames past its start (prep.mts)
ENC_FRAME_MS = 40               # the encoder's frame: the commit rule's margin


@dataclass
class Char:
    text: str
    start_ms: float   # on the connection clock
    end_ms: float


def ctc_chars(argmax, n_frames, seg_ms, base_ms, tokens, first_cluster_id=5):
    """Greedy CTC: the characters of one decode with their audio times (ms on
    the connection clock). `argmax`: the best token per encoder frame,
    `n_frames` of them valid, covering `seg_ms` of audio from `base_ms`."""
    fr_ms = seg_ms / max(1, n_frames)
    out: list[Char] = []
    prev = -1
    for f in range(n_frames):
        idx = int(argmax[f])
        if idx != prev and idx >= first_cluster_id:
            s = base_ms + f * fr_ms
            out.append(Char(tokens[idx], s, s + fr_ms))
        elif idx == prev and idx >= first_cluster_id and out:
            out[-1].end_ms = base_ms + (f + 1) * fr_ms
        prev = idx
    for c in out:
        c.end_ms = min(c.end_ms, c.start_ms + SPIKE_MS)
    return out


def text_of(chars):
    return "".join(c.text for c in chars)


@dataclass
class Utterance:
    """One utterance under way: its audio bounds and what has been sent."""
    n: int
    start_ms: float
    committed: list = field(default_factory=list)     # Char, in order
    next_tick_ms: float = 0.0
    held: str = ""                                    # the latest held-back decode's text

    @property
    def committed_text(self):
        return text_of(self.committed)

    def commit(self, chars, heard_ms, cut_ms=None):
        """The characters a decode of audio up to `heard_ms` lets us commit now
        (held EDGE_MS behind the edge, and before a cap cut at `cut_ms`), and
        the held-back text of that decode. Updates the committed text."""
        held = [c for c in chars if c.start_ms <= heard_ms - EDGE_MS and (cut_ms is None or c.start_ms < cut_ms)]
        self.held = text_of(held)
        done = self.committed_text
        if self.held.startswith(done):
            fresh = held[len(self.committed):] if text_of(held[:len(self.committed)]) == done else []
            if not fresh:
                # Same text, different character split (a cluster boundary moved): by characters.
                fresh = _after_text(held, done)
        else:
            last_end = self.committed[-1].end_ms if self.committed else -1e9
            fresh = [c for c in held if c.start_ms > last_end + ENC_FRAME_MS]
        self.committed.extend(fresh)
        return fresh


def _after_text(chars, prefix):
    """The characters of `chars` after the first len(prefix) letters."""
    n = 0
    for i, c in enumerate(chars):
        if n >= len(prefix):
            return chars[i:]
        n += len(c.text)
    return []


class Endpointer:
    """The causal endpointer, fed one Silero probability per 32 ms frame.

    feed(p) -> a list of events, each ("start", start_ms) or ("end", start_ms,
    end_ms, reason) with reason "pause" or "cap" (a cap cut's rest opens the
    next utterance at end_ms: a "start" follows in the same list). flush(now)
    closes the utterance under way."""

    def __init__(self, sil_ms=None, lone_ms=None):
        # sil_ms / lone_ms: SIL_MS / LONE_MS unless given (krama-stt's Haitian Creole route ends sooner).
        self.sil_ms = SIL_MS if sil_ms is None else sil_ms
        self.lone_ms = LONE_MS if lone_ms is None else lone_ms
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
        if not s and self.sil >= self.sil_ms and (self.last_sp - self.cur_start >= MIN_S * 1000 or self.sil >= self.lone_ms):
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
