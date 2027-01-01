"""A language that is slower than the speaker holds nobody else: the translators run side by side (engines/manager.py),
each language of a room is translated and spoken on its own (server/lanes.py), and callers of one model share its
batches instead of queueing (engines/batcher.py). Translators are stand-ins that take a given time; no GPU.

    python -m pytest tests/test_lanes.py
"""
import asyncio
import json
import random
import re
import threading
import time
from concurrent.futures import Future

import numpy as np
import pytest

import agree
from engines.batcher import PRIORITY, Batcher
from test_engines import FakeMadlad, make_set

SLOW = 0.4


class Ws:
    def __init__(self, lang, log):
        self.lang, self.log = lang, log

    async def send(self, data):
        self.log.append((self.lang, json.loads(data)["delta"].strip() if isinstance(data, str) and '"delta"' in data
                         else data, time.monotonic()))


class Pipe:
    """km takes SLOW seconds a piece, every other language none. `seen`: (lang, text, context) as translated."""

    def __init__(self, slow=SLOW):
        self.slow, self.seen, self.heard = slow, [], 0

    def transcribe(self, audio, src, want_segments=False):
        self.heard += 1
        text = f"Sentence number {self.heard} is here."
        return (text, []) if want_segments else text

    def translate_batch(self, text, langs, src=None, context=None, edition=None, priority=False):
        (lang,) = langs
        self.seen.append((lang, text, context))
        if lang == "km":
            time.sleep(self.slow)
        if "BROKEN" in text and lang == "fr":
            raise RuntimeError("no")
        return [f"{lang}<{text}>"]

    def agree_turn(self, src, lang, context=None, edition=None):
        return None

    def synthesise_futures(self, text, lang, edition=None):
        f = Future()
        f.set_result(f"audio {text}".encode())
        return [f]


def room_of(srv, langs, **context):
    log = []
    room = srv.Room()
    room.members = {Ws(lg, log): lg for lg in langs}
    room.context = srv.TranslationMemory(**context)
    return room, log


def texts(log, lang):
    return [x for lg, x, _ in log if lg == lang and isinstance(x, str) and "<" in x]


def said(log, lang):
    """The sentences' numbers as `lang` got them. In simultaneous mode clauses that wait are translated as one piece,
    in any language whose thread was not quick enough, so how many pieces there are is a matter of timing."""
    return [int(n) for n in re.findall(r"number (\d+)", " ".join(texts(log, lang)))]


AUDIO = np.zeros(32000, dtype=np.float32)


@pytest.mark.parametrize("mode", ["utterance", "simultaneous"])
def test_a_slow_language_makes_only_itself_late(srv, mode):
    pipe = Pipe()

    async def run():
        room, log = room_of(srv, ["es", "km", "fr"])
        t0 = time.monotonic()
        for _ in range(3):
            if mode == "utterance":
                await srv.room_utterance(pipe, room, AUDIO, "en")
            else:
                await srv.room_pass(pipe, room, AUDIO, "en", True)
        heard = time.monotonic() - t0
        await room.drain()
        room.close_lanes()
        return log, heard, t0
    log, heard, t0 = asyncio.run(run())
    assert heard < SLOW / 2                                    # the recogniser's passes waited for nobody
    for lg in ("es", "fr"):
        at = [t - t0 for x, _, t in log if x == lg]
        assert said(log, lg) == [1, 2, 3] and max(at) < SLOW / 2, at       # all of it said before Khmer's first
    want = [f"Sentence number {n} is here." for n in (1, 2, 3)]
    if mode == "utterance":
        for lg in ("es", "km", "fr"):
            assert texts(log, lg) == [f"{lg}<{x}>" for x in want]
    else:       # it caught up: the clauses that waited went as one
        assert texts(log, "km") == [f"km<{want[0]}>", f"km<{want[1]} {want[2]}>"] or \
            texts(log, "km") == [f"km<{' '.join(want)}>"]
    # each text is followed by its own speech
    for lg in ("es", "km", "fr"):
        mine = [x for l, x, _ in log if l == lg and (isinstance(x, bytes) or "<" in x)]
        assert all(b == f"audio {a}".encode() for a, b in zip(mine[::2], mine[1::2])) and len(mine) % 2 == 0


@pytest.mark.parametrize("seed", range(20))
def test_no_words_are_lost_or_said_twice_whatever_the_timing(srv, seed):
    """Simultaneous mode, each translation taking a random while: fewer clauses than may wait, so none is dropped."""
    rnd = random.Random(seed)

    class P(Pipe):
        def translate_batch(self, text, langs, src=None, context=None, edition=None, priority=False):
            time.sleep(rnd.choice([0, 0, 0.001, 0.004, 0.012]))
            return [f"{langs[0]}<{text}>"]

    async def run():
        room, log = room_of(srv, ["es", "km", "fr"])
        pipe = P()
        for _ in range(10):
            await srv.room_pass(pipe, room, AUDIO, "en", True)
            await asyncio.sleep(rnd.choice([0, 0, 0.003]))
        await room.drain()
        room.close_lanes()
        return log
    log = asyncio.run(run())
    for lg in ("es", "km", "fr"):
        assert said(log, lg) == list(range(1, 11)), texts(log, lg)


def test_a_language_too_far_behind_drops_its_own_oldest(srv, capsys):
    pipe = Pipe(slow=0.1)

    async def run():
        room, log = room_of(srv, ["es", "km"])
        for _ in range(8):
            await srv.room_utterance(pipe, room, AUDIO, "en")
            await asyncio.sleep(0.01)
        await room.drain()
        room.close_lanes()
        return log
    log = asyncio.run(run())
    assert len(texts(log, "es")) == 8
    km = texts(log, "km")
    assert km[0] == "km<Sentence number 1 is here.>" and km[-1] == "km<Sentence number 8 is here.>" and len(km) == 4
    out = capsys.readouterr().out
    assert out.count("km behind, dropped 2.0s utterance") == 4 and "es behind" not in out and "Sentence" not in out
    assert out.count("[stack] utterance 2.0s speech |") == 8            # the timing line, once per utterance


def test_each_language_gets_its_own_last_pair_as_context(srv):
    """?context=1 while Khmer is behind and drops a piece: what it is shown as its last translation is its own, of
    the piece shown above it."""
    pipe = Pipe(slow=0.1)

    async def run():
        room, _ = room_of(srv, ["es", "km"], enabled=True)
        for _ in range(6):
            await srv.room_utterance(pipe, room, AUDIO, "en")
            await asyncio.sleep(0.01)
        await room.drain()
        room.close_lanes()
    asyncio.run(run())
    for lang in ("es", "km"):
        mine = [(t, c) for lg, t, c in pipe.seen if lg == lang]
        assert mine[0][1] is None and len(mine) == (6 if lang == "es" else 4)
        for (before, _), (_, c) in zip(mine, mine[1:]):
            assert c["pieces"][-1] == before and c["translations"] == {lang: f"{lang}<{before}>"}


def test_agree_steps_wait_for_nobody_and_use_the_newest_words(srv, monkeypatch):
    asked = []

    def ask(prompt):
        asked.append(prompt)
        time.sleep(0.1)
        return "Hola a todos"

    class Agree(Pipe):
        def agree_turn(self, src, lang, context=None, edition=None):
            return agree.AgreeTurn(ask, "English", "Spanish") if lang == "es" else None
    pipe = Agree()

    async def run():
        room, log = room_of(srv, ["es", "fr"])
        room.policy, room.turn_src = "agree", "en"
        words = "Hello everyone and welcome to all of this.".split()
        t0 = time.monotonic()
        for n in range(1, len(words)):
            await srv.room_flush(pipe, room, words[:n], False)
            await asyncio.sleep(0.005)
        await srv.room_flush(pipe, room, words, True)
        took = time.monotonic() - t0
        await room.drain()
        room.close_lanes()
        return log, took
    log, took = asyncio.run(run())
    assert took < 0.1 and len(asked) <= 2                   # one under way; what came meanwhile became one, the end
    assert [x for lg, x, _ in log if lg == "es" and isinstance(x, str)]
    assert texts(log, "fr") == ["fr<Hello everyone and welcome to all of this.>"]


def clip(lead, tail, speech=300):
    """A voice's clip: a tone with silence around it, in ms at 24 kHz."""
    tone = (12000 * np.sin(np.arange(24 * speech) / 5)).astype("<i2")
    return np.concatenate([np.zeros(24 * lead, "<i2"), tone, np.zeros(24 * tail, "<i2")]).tobytes()


@pytest.mark.parametrize("stream", [True, False])
def test_pieces_of_a_sentence_follow_one_another_without_the_voices_silence(srv, stream):
    from engines.common import voice_sentences

    class Voiced(Pipe):
        def translate_batch(self, text, langs, *a, **kw):
            return [text]

        def synthesise_futures(self, text, lang, edition=None):
            out = []
            for _ in voice_sentences(text):
                out.append(Future())
                out[-1].set_result(clip(380, 400))
            return out

    async def run(text):
        room, log = room_of(srv, ["fr"])
        room.turn_src = "en"
        if stream:
            await srv.room_flush(Voiced(), room, text.split(), True)
        else:
            await srv.room_utterance(Voiced(), room, AUDIO, "en", heard=text)
        await room.drain()
        room.close_lanes()
        return [len(x) / 48 for _, x, _ in log if isinstance(x, bytes)]
    ms = asyncio.run(run("when they live")) + asyncio.run(run("They live. And when"))
    if stream:
        want = [60 + 300 + 80, 60 + 300 + 400, 60 + 300 + 80]       # the pause after a sentence stays
        assert all(abs(a - b) <= 10 for a, b in zip(ms, want)) and len(ms) == 3, ms
    else:
        assert ms == [1080, 1080, 1080]


def test_a_failed_piece_costs_its_language_that_piece(srv, capsys):
    pipe = Pipe(slow=0)

    async def run():
        room, log = room_of(srv, ["es", "fr"])
        for text in ("This is BROKEN now.", "This one works."):
            room.turn_src, room.spoken_words = "en", []
            await srv.room_flush(pipe, room, text.split(), True)
            await room.drain()
        room.close_lanes()
        return log
    log = asyncio.run(run())
    assert texts(log, "fr") == ["fr<This one works.>"] and len(texts(log, "es")) == 2
    assert "translation failed (fr)" in capsys.readouterr().out


# ---------------------------------------------------------------- the engines

def test_the_translators_run_at_the_same_time():
    from engines.hymt import HyMT
    both = threading.Barrier(2, timeout=5)           # broken, and an error, unless both are in it at once

    class Mad(FakeMadlad):
        def translate(self, sentences, src, targets, text=None):
            both.wait()
            return {t: "m" for t in targets}

    class Hy(HyMT):
        enabled = classmethod(lambda cls, ctx: True)

        def load(self):
            self.available = True

        def translate(self, sentences, src, targets, text=None, context=None):
            both.wait()
            return {t: "h" for t in targets}
    es = make_set(translators={"madlad": Mad, "hymt": Hy}, langs=("es", "ro"))
    assert es.translate_batch("Hello.", ["ro", "es"]) == ["m", "h"]


def test_two_rooms_share_a_batch_and_each_answer_comes_at_its_own_end():
    batches, started, go = [], threading.Event(), threading.Event()

    def run(items, done):
        batches.append(list(items))
        started.set()
        go.wait(5)
        done(0, items[0].upper())
        if "slow" in items:
            time.sleep(0.3)
        return [x.upper() for x in items]
    b, got = Batcher(run, "test"), {}

    def room(name, items):
        got[name] = (b.call(items), time.monotonic())
    first = threading.Thread(target=room, args=("first", ["a"]))
    first.start()
    started.wait(5)
    others = [threading.Thread(target=room, args=(n, [n])) for n in ("quick", "slow")]
    for t in others:
        t.start()
        time.sleep(0.02)
    go.set()
    for t in [first, *others]:
        t.join()
    assert batches == [["a"], ["quick", "slow"]]              # what waited went together
    assert got["quick"][0] == ["QUICK"] and got["slow"][1] - got["quick"][1] > 0.2


def test_priority_work_goes_first_and_alone():
    batches, go = [], threading.Event()

    def run(items, done):
        batches.append(list(items))
        go.wait(5)
        return items
    b = Batcher(run, "test")

    def call(x, urgent):
        PRIORITY.set(urgent)
        b.call([x])
    ts = [threading.Thread(target=call, args=a) for a in (("running", False), ("rest", False), ("pa", True))]
    for t in ts:
        t.start()
        time.sleep(0.03)
    go.set()
    for t in ts:
        t.join()
    assert batches == [["running"], ["pa"], ["rest"]]


def test_one_callers_bad_input_does_not_fail_the_batch():
    def run(items, done):
        if "bad" in items:
            raise ValueError("bad")
        return items
    b = Batcher(run, "test", gather_s=0.1)
    got = {}

    def call(x):
        try:
            got[x] = b.call([x])
        except ValueError as e:
            got[x] = str(e)
    ts = [threading.Thread(target=call, args=(x,)) for x in ("good", "bad")]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert got == {"good": ["good"], "bad": "bad"}


def hymt(eos):
    """The engine around a real transformers model: two random layers, and a tokenizer of letters."""
    torch = pytest.importorskip("torch")
    transformers = pytest.importorskip("transformers")
    from engines.hymt import HyMT
    torch.manual_seed(0)
    model = transformers.LlamaForCausalLM(transformers.LlamaConfig(
        vocab_size=64, hidden_size=32, intermediate_size=32, num_hidden_layers=2, num_attention_heads=2,
        eos_token_id=eos, pad_token_id=0, bos_token_id=1)).eval()

    class Tok:
        def encode(self, x, add_special_tokens=False):
            return [3 + ord(ch) % 60 for ch in x]

        def apply_chat_template(self, messages, **kw):
            return messages[0]["content"]

        def __call__(self, prompts, **kw):
            rows = [self.encode(p) for p in prompts]
            n = max(map(len, rows))
            pad = lambda row, x: [x] * (n - len(row))  # noqa: E731
            return transformers.BatchEncoding({
                "input_ids": torch.tensor([pad(r, 0) + r for r in rows]),
                "attention_mask": torch.tensor([pad(r, 0) + [1] * len(r) for r in rows])})

        def decode(self, ids, skip_special_tokens=True):
            return " ".join(str(i) for i in ids.tolist() if i not in (0, 1, *eos))
    e = HyMT(type("Ctx", (), {"options": {}})())
    e.hymt, e.available = (Tok(), model), True
    return e


def test_hymt_hands_back_each_sentence_at_its_own_end_with_the_same_text():
    """Against transformers itself: a batch gives every prompt the tokens it gets alone, up to its own cap or its
    end, and the short ones before the batch is over."""
    eos = [7, 9]
    e = hymt(eos)
    tok, model = e.hymt
    items = [("translate a", 4), ("translate this other one", 60), ("bb", 25)]
    order = []
    out = e.generate(items, lambda i, text: order.append((i, text)))
    for (p, cap), got in zip(items, out):
        inp = tok([p])
        alone = model.generate(**inp, max_new_tokens=cap, do_sample=False, repetition_penalty=1.05)
        assert got == tok.decode(alone[0][inp["input_ids"].shape[1]:])
    assert dict(order) == dict(enumerate(out)) and order[-1][0] == 1 and len(order) == 3 and out[0] and out[1]


def test_hymt_keeps_khmer_out_of_the_other_languages_batch(monkeypatch):
    from engines.hymt import HyMT
    release, batches = threading.Event(), []

    def generate(self, items, done):
        batches.append([p for p, _ in items])
        if any("Khmer" in p for p, _ in items):
            release.wait(5)
        return ["x"] * len(items)
    monkeypatch.setattr(HyMT, "generate", generate)
    e = HyMT(type("Ctx", (), {"options": {}})())
    e.hymt = (type("Tok", (), {"encode": lambda s, x, **k: x.split(),
                               "apply_chat_template": lambda s, m, **k: m[0]["content"]})(), None)
    got = {}
    km = threading.Thread(target=lambda: got.update(e.translate(["Hello there."], "en", ["km"])))
    km.start()
    time.sleep(0.05)
    assert e.translate(["Hello there."], "en", ["es", "fr"]) == {"es": "x", "fr": "x"}     # while Khmer still runs
    assert got == {}
    release.set()
    km.join()
    assert got == {"km": "x"} and sorted(map(len, batches)) == [1, 2]


def test_every_language_on_one_slow_translator_does_not_hold_the_recogniser(srv):
    """MADLAD alone (HYMT=0 before Gemma answers): one batch at a time for ten languages and two rooms. What is said
    is still heard at once, and each batch takes what has gathered, so the lag does not grow with the languages."""
    langs = ["es", "fr", "pt", "de", "ru", "uk", "it", "vi", "ko", "km"]
    batches, heard = [], []

    def decode(items, done):
        batches.append(len(items))
        time.sleep(0.15)
        return [f"<{x}>" for x in items]
    b = Batcher(decode, "madlad")

    class P(Pipe):
        def translate_batch(self, text, langs_, src=None, context=None, edition=None, priority=False):
            return b.call([f"{langs_[0]} {text}"])

    async def speak(room):
        for _ in range(3):
            t0 = time.monotonic()
            await srv.room_utterance(P(), room, AUDIO, "en")
            heard.append(time.monotonic() - t0)
            await asyncio.sleep(0.02)

    async def run():
        rooms = [room_of(srv, langs) for _ in range(2)]
        t0 = time.monotonic()
        await asyncio.gather(*(speak(r) for r, _ in rooms))
        for r, _ in rooms:
            await r.drain()
            r.close_lanes()
        return [log for _, log in rooms], time.monotonic() - t0
    logs, took = asyncio.run(run())
    assert max(heard) < 0.1, heard
    assert all(len(texts(log, lg)) == 3 for log in logs for lg in langs)
    assert sum(batches) == 60 and len(batches) <= 8 and took < 1.6, (batches, took)
