"""
What happens to a room's words after they are heard: one Lane per listening language, which translates and
speaks them on its own. The room (rooms.py) hands each piece to every lane and goes back to listening, so:

- a language is sent and spoken as soon as its own translation is done, whatever the others take;
- within a language the pieces stay in order, and its context memory (?context=1, translation_context.py) pairs
  each piece it translated with its own translation of it;
- a language that is slower than the speaker falls behind alone. It catches up by taking the clauses that wait
  (simultaneous mode) as one piece; past MAX_PENDING_* it loses its oldest. The other languages and the
  recogniser notice nothing.

A lane is two tasks: one translates, one speaks, so the next piece is being translated while this one is spoken.
Part of the server (server/server.py is the entry point).
"""
import asyncio
import os
import time
from collections import deque

from engines.common import ends_sentence, unbracket, why
from pace import Pace
from pipeline import MT_POOL
from translation_context import TranslationMemory

# Utterances, and clauses of simultaneous mode, that may wait for one language before it drops the oldest.
MAX_PENDING_UTTERANCES = 3
MAX_PENDING_CLAUSES = 12
# Clauses that wait are translated as one piece, up to this many characters of them at a time.
CATCH_UP_CHARS = 600
# Translated pieces that may wait for their voice: past it the lane stops translating, and its waiting pieces count.
MAX_UNSPOKEN = 2
# A piece that reaches its voice later than this after it was heard gets a line in the log.
LATE_S = 5.0
# Simultaneous mode: tell a translator that reads context (Gemma) when a pause cut a piece off inside a sentence. Alone,
# "Not everyone who came early," was spoken as "Everyone who ..." (engines/llmmt.py UNFINISHED).
UNFINISHED = os.environ.get("LITHOS_UNFINISHED", "0").lower() not in ("0", "", "false")


class Utterance:
    """One utterance's timings over all its languages, printed once the last is done."""

    def __init__(self, speech_s, stage, t0, languages):
        self.speech_s, self.stage, self.t0, self.left = speech_s, stage, t0, languages

    def translated(self):
        now = time.perf_counter() - self.t0
        self.stage.setdefault("mt1", now)
        self.stage["mt"] = now            # the last language's, once all are through

    def finished(self, lang, first_audio):
        if first_audio:
            self.stage[f"tts1[{lang}]"] = first_audio - self.t0
        self.left -= 1
        if not self.left:
            self.stage["done"] = time.perf_counter() - self.t0
            self.print()

    def print(self):
        print("[stack] utterance %.1fs speech | " % self.speech_s
              + " ".join(f"{k} {v:.2f}s" for k, v in self.stage.items()), flush=True)


class Piece:
    """Words for one language. `words`, `final` and `turn`: a step of the agree or alignatt policy, whose turn's
    state is turn["turn"], made when its first step is translated; turn["begun"] from when that one is taken."""

    def __init__(self, src, text, ws, utterance=None, words=None, final=False, turn=None):
        self.src, self.text, self.ws, self.utterance = src, text, list(ws), utterance
        self.words, self.final, self.turn = words, final, turn
        self.at = time.perf_counter()


class Lane:
    def __init__(self, pipe, room, lang):
        self.pipe, self.room, self.lang = pipe, room, lang
        # This language's own: what it translated and how, whatever the others dropped.
        self.memory = TranslationMemory(room.context.enabled, setting=room.context.setting)
        self.pace = Pace(early=room.catch_up == "early") if room.catch_up else None
        self.waiting = deque()
        self.unfinished = 0
        self._wake = asyncio.Event()
        self._ready = asyncio.Queue(maxsize=MAX_UNSPOKEN)
        self._tasks = [asyncio.create_task(self._translate()), asyncio.create_task(self._speak())]

    def close(self):
        for t in self._tasks:
            t.cancel()

    def put(self, piece):
        last = self.waiting[-1] if self.waiting else None
        if last and piece.turn is not None and last.turn is piece.turn and not last.final:
            # The turn has gone on while this step waited: the newest words say it all.
            last.text, last.words, last.final, last.ws = piece.text, piece.words, piece.final, piece.ws
            return
        self.waiting.append(piece)
        self.unfinished += 1
        while len(self.waiting) > (MAX_PENDING_UTTERANCES if piece.utterance else MAX_PENDING_CLAUSES):
            # Not a turn of the agree policy that is under way (only one can be): its start may have been spoken, and
            # the piece that waits is its end.
            old = next(p for p in self.waiting if not (p.turn and p.turn.get("begun")))
            self.waiting.remove(old)
            print(f"[stack] room {self.room.name}: {self.lang} behind, dropped "
                  + (f"{old.utterance.speech_s:.1f}s utterance" if old.utterance else
                     f"{len(old.text.split())} words"), flush=True)
            self._finish(old)
        self._wake.set()

    def _finish(self, piece, first_audio=None):
        self.unfinished -= 1
        if piece.utterance:
            piece.utterance.finished(self.lang, first_audio)

    def _next(self):
        """The oldest piece, with the clauses behind it that can be translated as one with it."""
        piece = self.waiting.popleft()
        if piece.turn is not None:
            piece.turn["begun"] = True
        while (self.waiting and piece.utterance is None and piece.turn is None
               and self.waiting[0].utterance is None and self.waiting[0].turn is None
               and self.waiting[0].src == piece.src
               and len(piece.text) + len(self.waiting[0].text) < CATCH_UP_CHARS):
            more = self.waiting.popleft()
            piece.text += " " + more.text
            piece.ws += [w for w in more.ws if w not in piece.ws]
            self.unfinished -= 1
        return piece

    async def _translate(self):
        loop = asyncio.get_running_loop()
        while True:
            while not self.waiting:
                self._wake.clear()
                await self._wake.wait()
            piece, out = self._next(), None
            try:
                if any(w in self.room.members for w in piece.ws):
                    first = {"priority": True} if self.lang in self.room.priority else {}
                    out = await loop.run_in_executor(MT_POOL, self._work, piece, first)
            except Exception as e:
                print(f"[stack] translation failed ({self.lang}): {why(e)}", flush=True)
            if piece.utterance:
                piece.utterance.translated()
            if out:
                await self._ready.put((piece, out))
            else:
                self._finish(piece)

    def _work(self, piece, first):
        """Translate one piece (in a thread of MT_POOL), with this language's own context."""
        p, lang, room = piece, self.lang, self.room
        context = self.memory.before(p.src)

        def whole(text):
            return self.pipe.translate_batch(text, [lang], p.src, context, room.edition, **first)[0]
        if p.turn is None:
            if UNFINISHED and p.utterance is None and not ends_sentence(p.text):
                context = {**(context or {}), "unfinished": True}
            out = whole(p.text)
            self.memory.after(p.src, p.text, {lang: out})
            return out
        if "turn" not in p.turn:
            p.turn["turn"] = (self.pipe.align_turn(p.src, lang, context, room.edition, whole)
                              if p.turn.get("policy") == "alignatt" else
                              self.pipe.agree_turn(p.src, lang, context, room.edition))
        turn = p.turn["turn"]
        if not p.final:
            return unbracket(turn.step(p.words), p.text) if turn else ""
        out = unbracket(turn.finish(p.text, whole), p.text) if turn else whole(p.text)    # None: Gemma stopped answering
        self.memory.after(p.src, p.text, {lang: unbracket(" ".join(turn.spoken), p.text) if turn and turn.spoken else out})
        return out

    async def _speak(self):
        import rooms                     # room_speak: looked up there, and rooms.py imports this module
        while True:
            piece, text = await self._ready.get()
            late, first_audio = time.perf_counter() - piece.at, None
            if late > LATE_S:
                print(f"[stack] room {self.room.name}: {self.lang} {late:.1f}s behind, {len(self.waiting)} waiting",
                      flush=True)
            how = {"end": ""} if piece.utterance else {}
            if self.pace:
                how["pace"] = self.pace
            if piece.turn and piece.turn.get("policy") == "alignatt":
                how["piece"] = True
            try:
                first_audio = await rooms.room_speak(self.pipe, self.room, self.lang, piece.ws, text, **how)
            except Exception as e:
                print(f"[stack] speaking failed ({self.lang}): {why(e)}", flush=True)
            self._finish(piece, first_audio)
