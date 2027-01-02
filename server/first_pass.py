"""A streaming recogniser as the first pass of a simultaneous room: English words as they are spoken, each once, from
services/nemotron-stt (NEMOTRON=1 starts it; off by default). Only for rooms whose speaker's language is set to English
and whose policy is alignatt.

The room goes on as before: its own turns, its own buffer, and Whisper's hearing of the whole turn at the end, which
is what the translation is finished from. Only the passes in between, for which Whisper hears the turn again every 900
ms, give way to words that come once and stay. In 7,200 words of English the service gave half of them within 0.3 s of
being said and nine in ten within 0.6 s, and the newest waits up to CLOSED_S more; Whisper's, which must first agree
with itself, took 1.5 s and 2.4 s.

Each turn is heard from the same audio that Whisper will get, without the silence between turns. When the service
fails, falls more than BEHIND_S behind or gives no words for SILENT_S of speech, the room's next Whisper pass takes over
where the turn is, with everything that was said in it, and the service is tried again after LIVE_STT_RETRY_S, at the
start of a turn.

NEMOTRON_STOPS_S (0: off): every so many seconds of a turn Whisper hears it so far, and its full stops, never its words,
are put on the service's where both heard the same (full_stops).
"""
import json
import os
import time
from difflib import SequenceMatcher

from engines.base import VAD_RATE
from engines.common import ends_sentence, why
from engines.live_stt import LiveStream

RETRY_S = float(os.environ.get("LIVE_STT_RETRY_S", "30"))
BEHIND_S = 2.0                  # the audio a turn starts with (a cut leaves some of the last one) has as long to be heard
SILENT_S = 4.0
# The newest word counts once this much more was heard with nothing added to it: letters and punctuation come late.
CLOSED_S = 0.3


def stops_s():
    """Seconds between Whisper's passes for full stops, in a room that is opened now; 0: none."""
    return max(0.0, float(os.environ.get("NEMOTRON_STOPS_S") or 0))


def wanted(src, policy):
    """Where this service hears for a room that is opened now; None for the others."""
    url = os.environ.get("NEMOTRON_URL", "").strip()
    return url if url and src == "en" and policy == "alignatt" else None


class WordStream(LiveStream):
    """The service's socket for one room. on_words(turn, heard, at, words), on_fail(reason): from its own thread."""

    def __init__(self, url, token, on_words, on_fail):
        self.on_words = on_words
        super().__init__(url, token, "en", None, on_fail)

    def _take(self, m):
        if m.get("type") == "words":
            self.on_words(m["turn"], m["heard"], m["at"], m["words"])

    def say(self, **m):
        if self.failed is None and not self.closed:
            self.out.put(json.dumps(m))


def full_stops(words, whisper):
    """{place in `words`: . or ? or !} where Whisper, which heard the same audio, ends a sentence between two words that
    both have next to each other. Not at its last word: there it says only where the audio stopped."""
    bare = [["".join(c for c in w.lower() if c.isalnum()) for w in ws] for ws in (whisper, words)]
    found = {}
    for a, b, n in SequenceMatcher(None, *bare, autojunk=False).get_matching_blocks():
        for i in range(n - 1):
            mark = whisper[a + i].rstrip("\"'\u201d\u2019)]")
            if ends_sentence(mark) and mark[-1] in ".?!" and not mark.endswith(".."):
                found[b + i] = mark[-1]
    return found


def closed(words, heard, stops={}):
    """The words that will not change any more, as text. `words`: [text, from, to] in seconds, `heard` of the turn.
    `stops`: full_stops() so far, for words that have none of their own.

    The recogniser leaves out seven in ten full stops, most of them where the speaker pauses. That pause ends the turn
    (five in six of 215 sentences), and Whisper's hearing of it has the full stop. For the others nothing in the words
    tells: of the pauses of 0.5 s inside a turn with a capital behind them, none was the end of a sentence."""
    newest = len(words) - bool(words and heard - words[-1][2] < CLOSED_S)
    return [w[0].rstrip(",;:") + stops[i] if i in stops and not ends_sentence(w[0]) else w[0]
            for i, w in enumerate(words[:newest])]


class FirstPass:
    """One room's. `give(words)` is called on the event loop with the turn's words so far, whenever there are more."""

    def __init__(self, url, token, loop, give, name="?", clock=time.monotonic, every=0.0):
        self.url, self.token, self.loop, self.give, self.name, self.clock = url, token, loop, give, name, clock
        self.every = every          # seconds of a turn between Whisper's passes for full stops; 0: none
        self.listening = None       # the task of one
        self.stream, self.retry_at = None, 0.0
        self.turn = 0
        self.open = False           # a turn is under way, heard here or not
        self.again = False
        self._rest()

    def _rest(self):
        self.hearing = False        # and this service hears it
        self.words, self.given = [], []
        self.fed = self.heard = self.start = self.began = 0.0     # seconds of audio, and when it began
        self.silent = 0.0           # seconds of speech since the newest word
        self.stops, self.listened = {}, 0.0     # full_stops() so far, and the audio Whisper had for them

    def begin(self, audio):
        """A turn starts with this audio."""
        self._rest()
        self.turn += 1
        self.open = True
        if self.stream is None:
            if self.clock() < self.retry_at:
                return
            self.stream = self._connect()
        self.hearing, self.began = True, self.clock()
        self.stream.say(type="start", turn=self.turn, fresh=self.again)
        self._feed(audio)
        self.start = self.fed

    def _connect(self):
        stream = WordStream(
            self.url, self.token,
            lambda *a: self.loop.call_soon_threadsafe(lambda: self.stream is stream and self._words(*a)),
            lambda reason: self.loop.call_soon_threadsafe(lambda: self.stream is stream and self.fail(reason)))
        return stream

    def _feed(self, audio):
        self.stream.feed(audio)
        self.fed += len(audio) / VAD_RATE

    def block(self, audio, speech):
        """More of the turn; `speech`: whether the room's own detector hears a voice in it."""
        if not self.hearing:
            return
        self._feed(audio)
        self.silent += len(audio) / VAD_RATE if speech else 0.0
        behind = self.fed - self.heard
        if behind > BEHIND_S + (self.start if self.clock() - self.began < BEHIND_S else 0.0):
            self.fail(f"{behind:.1f}s behind")
        elif self.silent > SILENT_S:
            self.fail(f"no words in {self.silent:.1f}s of speech")

    def end(self, again=False):
        """The turn is over. `again`: the next one starts with audio that this one has heard (a cut without a pause)."""
        if self.hearing:
            self.stream.say(type="stop")
        self.open, self.again = False, again
        self._rest()

    def _words(self, turn, heard, at, words):
        if turn != self.turn or not self.hearing:
            return
        self.heard = heard
        if words:
            self.words[at:] = [tuple(w) for w in words]
            self.silent = 0.0
        self._say()

    def _say(self):
        said = closed(self.words, self.heard, self.stops)
        if said != self.given:
            self.given = said
            self.give(said)

    def due(self):
        """Whether Whisper should hear the turn so far now, for its full stops."""
        return bool(self.every and self.hearing and self.fed - self.listened >= self.every
                    and (self.listening is None or self.listening.done()))

    async def listen(self, hear, audio):
        """`hear(audio)`: Whisper's words, in a thread. What comes after the turn's end, or its failure, is dropped."""
        turn, self.listened, t0 = self.turn, self.fed, time.perf_counter()
        try:
            whisper = await self.loop.run_in_executor(None, hear, audio)
        except Exception as e:
            print(f"[stack] room {self.name}: no full stops from whisper: {why(e)}", flush=True)
            return
        took, new = time.perf_counter() - t0, {}
        if turn == self.turn and self.hearing:
            new = {i: m for i, m in full_stops([w[0] for w in self.words], whisper).items()
                   if i not in self.stops and not ends_sentence(self.words[i][0])}
            self.stops.update(new)
            self._say()
        print(f"[stack] room {self.name}: whisper heard {len(audio) / VAD_RATE:.1f}s for full stops in {took:.2f}s: "
              f"{len(new)} new", flush=True)

    def fail(self, reason):
        print(f"[stack] room {self.name}: nemotron stopped ({reason}): Whisper hears this turn from here, "
              f"nemotron again in {RETRY_S:.0f}s", flush=True)
        self.close()
        self.retry_at = self.clock() + RETRY_S

    def close(self):
        stream, self.stream = self.stream, None
        self._rest()
        if stream is not None:
            try:
                stream.close()
            except Exception as e:
                print(f"[stack] room {self.name}: nemotron: {why(e)}", flush=True)
