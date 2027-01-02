"""A streaming recogniser as the first pass (server/first_pass.py, services/nemotron-stt): its words reach the
translation as they come, Whisper still hears the whole turn at the end, and when the service dies, stalls or falls
behind in the middle of a turn, Whisper's passes go on from there and nothing said is lost."""
import asyncio
import json
import os
import sys
import threading
import time
import types

import numpy as np
import pytest

import support

websockets = pytest.importorskip("websockets")
support.stack_server()
import first_pass  # noqa: E402
import rooms  # noqa: E402
from first_pass import FirstPass, closed, full_stops  # noqa: E402

BLOCK = 1536                    # 96 ms, as AudioIn gives them


# ---------------------------------------------------------------- the rules

def test_only_english_rooms_of_the_alignatt_policy_and_only_when_it_runs(monkeypatch):
    monkeypatch.delenv("NEMOTRON_URL", raising=False)
    assert first_pass.wanted("en", "alignatt") is None                 # off by default
    monkeypatch.setenv("NEMOTRON_URL", "http://127.0.0.1:1")
    assert first_pass.wanted("en", "alignatt")
    assert not [s for s in ("auto", "es", "km") if first_pass.wanted(s, "alignatt")]
    assert not [p for p in ("clause", "sentence", "agree") if first_pass.wanted("en", p)]


def test_the_newest_word_waits_until_it_is_closed():
    words = [("nineteen", .1, .5), ("years", .6, .9), ("la", 1.0, 1.1)]
    assert closed(words, 1.2) == ["nineteen", "years"]
    words[-1] = ("later.", 1.0, 1.4)
    assert closed(words, 1.5) == ["nineteen", "years"]
    assert closed(words, 1.8) == ["nineteen", "years", "later."]
    assert closed([], 1.0) == []


def test_full_stops_only_between_words_that_both_heard_alike():
    def put(words, whisper):
        ws = words.split()
        return " ".join(closed([(w, 0, 0) for w in ws], 9, full_stops(ws, whisper.split())))
    assert put("we sold it then we left", "We sold it. Then we left.") == "we sold it. then we left"     # not the last
    assert put("is it sold, then we left", "Is it sold? Then we") == "is it sold? then we left"
    assert put("we told it then we left", "We sold it. Then we") == "we told it. then we left"
    assert put("we sold her then we left", "We sold it. Then we left") == "we sold her then we left"
    assert put("we sold it when we left", "We sold it. Then we left") == "we sold it when we left"
    assert put("we met dr lee and left", "We met Dr. Lee and left") == "we met dr lee and left"
    assert put("we sold it then we left", "We sold it... then we left") == "we sold it then we left"
    assert put("we sold it! then we", "We sold it. Then we") == "we sold it! then we"
    assert put("", "We sold it. Then") == "" == put("", "")


def test_full_stops_are_off_unless_asked_for(monkeypatch):
    monkeypatch.delenv("NEMOTRON_STOPS_S", raising=False)
    assert first_pass.stops_s() == 0
    monkeypatch.setenv("NEMOTRON_STOPS_S", "2.7")
    assert first_pass.stops_s() == 2.7


def test_whisper_adds_full_stops_and_no_words(fake, capfd):
    f, _, given = fake
    hears = ["We sold the boat. Then we"]

    async def go():
        f.loop = asyncio.get_running_loop()
        f.begin(np.zeros(16000))
        assert not f.due()                              # off
        f.every = 2.7
        assert not f.due()
        f.block(np.zeros(32000), True)
        assert f.due()
        f._words(1, 3, 0, [[w, .1, .2] for w in "we sold a boat then we".split()])
        await f.listen(lambda audio: hears[0].split(), np.zeros(48000))
        assert given[-1] == "we sold a boat. then we".split() and not f.due()
        n = len(given)
        await f.listen(lambda audio: 1 / 0, np.zeros(48000))            # Whisper fails: the words go on
        f._words(1, 3.2, 6, [["left", 2, 2.5]])
        assert given[-1] == "we sold a boat. then we left".split() and len(given) == n + 1

        def late(audio):
            f.loop.call_soon_threadsafe(f.end)
            time.sleep(.1)
            return hears[0].split()
        await f.listen(late, np.zeros(48000))                           # the turn ended meanwhile
        assert len(given) == n + 1 and f.stops == {}
    asyncio.run(go())
    out = capfd.readouterr().out
    assert "for full stops in" in out and ": 1 new" in out and "boat" not in out


class FakeStream:
    made = []

    def __init__(self, url, token, on_words, on_fail):
        self.on_words, self.on_fail, self.said, self.samples, self.closed = on_words, on_fail, [], 0, False
        FakeStream.made.append(self)

    def say(self, **m):
        self.said.append(m)

    def feed(self, audio):
        self.samples += len(audio)

    def close(self):
        self.closed = True


@pytest.fixture
def fake(monkeypatch):
    FakeStream.made = []
    monkeypatch.setattr(first_pass, "WordStream", FakeStream)
    now = [100.0]
    given = []
    loop = types.SimpleNamespace(call_soon_threadsafe=lambda f: f())
    return FirstPass("u", "t", loop, given.append, clock=lambda: now[0]), now, given


def test_each_turn_has_its_own_words(fake):
    f, _, given = fake
    f.begin(np.zeros(BLOCK))
    s = FakeStream.made[0]
    s.on_words(1, .5, 0, [["Good", .1, .2], ["mor", .3, .4]])
    s.on_words(1, .6, 1, [["morning", .3, .5]])
    s.on_words(1, .9, 2, [])
    assert given == [["Good"], ["Good", "morning"]]
    f.end()
    s.on_words(1, 1.2, 2, [["late", 1, 1.1]])           # the turn is over: Whisper has its audio
    f.begin(np.zeros(BLOCK))
    s.on_words(1, 1.3, 2, [["later", 1, 1.1]])
    s.on_words(2, 1.0, 0, [["All", .1, .2]])
    assert given[2:] == [["All"]] and len(FakeStream.made) == 1
    assert [m["type"] for m in s.said] == ["start", "stop", "start"] and s.samples == 2 * BLOCK
    f.end(again=True)                                   # a cut: what comes next was heard once already
    f.begin(np.zeros(BLOCK))
    assert [m["fresh"] for m in s.said if m["type"] == "start"] == [False, False, True]


def test_a_service_that_falls_behind_or_falls_silent_is_left(fake):
    f, now, _ = fake
    f.begin(np.zeros(16000 * 5))                        # what a forced cut left: it may take a moment
    f.block(np.zeros(BLOCK), True)
    assert f.hearing
    now[0] += 3
    f.block(np.zeros(BLOCK), True)                      # still nothing heard
    assert not f.hearing and FakeStream.made[0].closed
    f.end()
    f.begin(np.zeros(BLOCK))
    assert not f.hearing and len(FakeStream.made) == 1  # not again so soon
    f.end()
    now[0] += first_pass.RETRY_S
    f.begin(np.zeros(BLOCK))
    assert f.hearing and len(FakeStream.made) == 2
    s, n = FakeStream.made[1], 0
    while f.hearing and n < 100:                        # it answers, but without a word, while somebody speaks
        n += 1
        f.block(np.zeros(BLOCK), True)
        s.on_words(f.turn, f.fed, 0, [])
    assert n * .096 == pytest.approx(first_pass.SILENT_S, abs=.2)
    f.end()
    now[0] += first_pass.RETRY_S
    f.begin(np.zeros(BLOCK))
    for _ in range(100):                                # a pause is not its fault
        f.block(np.zeros(BLOCK), False)
        FakeStream.made[2].on_words(f.turn, f.fed, 0, [])
    assert f.hearing


# ---------------------------------------------------------------- a room, with a service that can die

SAID = [f"w{i}" for i in range(24)]         # a word each 0.4 s
SAID_BY_WHISPER = SAID


class Service:
    """services/nemotron-stt's own server with a model that hears the n-th word once n * 0.4 s are there.
    `breaks`: after so many seconds of a turn: "die" (the socket goes), "stall" (no more answers)."""

    def __init__(self, breaks=None, how=None):
        self.breaks, self.how, self.turns = breaks, how, 0
        self.ready = threading.Event()
        threading.Thread(target=lambda: asyncio.run(self._run()), daemon=True).start()
        assert self.ready.wait(10)
        self.url = f"http://127.0.0.1:{self.port}"

    def turn(self, before=None):
        self.turns += 1
        me = self

        class Turn:
            def __init__(self):
                self.words, self.n, self.heard = [], 0, 0.0

            def feed(self, a):
                self.n += len(a)

            def ready(self):
                return self.n / 16000 >= self.heard + .16

            def step(self):
                self.heard += .16
                if me.breaks and self.heard > me.breaks:
                    if me.how == "die":
                        raise RuntimeError("no more memory")
                    time.sleep(3)
                at = len(self.words)
                while len(self.words) < min(len(SAID), int(self.heard / .4)):
                    i = len(self.words)
                    self.words.append([SAID[i], i * .4, i * .4 + .05, self.heard])
                return at if len(self.words) > at else None
        return Turn()

    async def _run(self):
        path = os.path.join(support.ROOT, "services", "nemotron-stt")
        sys.path.insert(0, path)
        try:
            server = support.load("nemotron_server", os.path.join(path, "server.py"))
        finally:
            sys.path.remove(path)
        self.module = server
        self.service = server.Service(types.SimpleNamespace(turn=self.turn, delay_ms=160), limit=1)
        async with websockets.serve(lambda ws: server.handle(ws, self.service, "t"), "127.0.0.1", 0) as s:
            self.port = s.sockets[0].getsockname()[1]
            self.ready.set()
            await asyncio.Future()


class Listener:
    def __init__(self):
        self.sent = []

    async def send(self, m):
        self.sent.append(m)


class Microphone(Listener):
    """The room's primary, five times as fast as life."""

    def __init__(self, seconds, room_of, pace=.02):
        super().__init__()
        self.seconds, self.room_of, self.pace = seconds, room_of, pace

    async def __aiter__(self):
        for i in range(int(self.seconds / .096)):
            yield np.full(BLOCK, 3000 if i * .096 < len(SAID) * .4 else 0, dtype="<i2").tobytes()
            await asyncio.sleep(self.pace)
        await asyncio.sleep(.5)
        await self.room_of().drain()


class Turns:
    """Stands in for AlignTurn: says each word it is given once, and at the end whatever is left."""
    made = []

    def __init__(self):
        self.spoken, self.steps = [], []
        Turns.made.append(self)

    def step(self, words):
        self.steps.append(len(words))
        new = words[len(self.spoken):]
        self.spoken += new
        return " ".join(new)

    def finish(self, text, whole):
        new = text.split()[len(self.spoken):]
        self.spoken += new
        return " ".join(new)


def room_run(monkeypatch, service, whisper_says=None, seconds=12):
    """(what the listener was told to hear, [(final, words)] of Whisper's passes)"""
    import audio_in
    Turns.made, passes, spoken = [], [], []
    monkeypatch.setenv("NEMOTRON_URL", service.url)
    monkeypatch.setenv("LIVE_STT_TOKEN", "t")
    monkeypatch.setattr(first_pass, "BEHIND_S", 1.0)
    monkeypatch.setattr(audio_in, "vad_block", lambda vad, x: float(np.abs(x).max() > .01))
    monkeypatch.setattr(rooms, "endpointing", lambda src: (900, 30.0, 900, 60.0))
    monkeypatch.setattr(audio_in, "AudioIn", lambda *a: types.SimpleNamespace(
        feed=lambda m: [np.frombuffer(m, dtype="<i2").astype(np.float32) / 32768]))

    def transcribe(audio, src, want_segments=False, confidence=None):
        words = SAID_BY_WHISPER[:round(float((np.abs(audio) > .01).sum()) / 16000 / .4)]
        passes.append((want_segments and confidence is None, len(words)))
        if confidence is not None:
            confidence += [1.0] * len(words)
        elif whisper_says is not None:
            words = whisper_says
        return (" ".join(words), []) if want_segments else " ".join(words)

    async def speak(pipe, room, lg, w, tr, end=" ", pace=None, piece=False):
        if tr:
            spoken.append(tr)
    monkeypatch.setattr(rooms, "room_speak", speak)
    pipe = types.SimpleNamespace(new_vad=lambda: None, live_for=lambda *a: None, transcribe=transcribe,
                                 align_turn=lambda *a: Turns(), translate_batch=lambda *a, **k: ["?"])

    async def run():
        key = ("t", "r", None)
        mic = Microphone(seconds, lambda: rooms.ROOMS[key])
        await rooms.handle_room(mic, pipe, key, "es", "en", stream=True, policy="alignatt")
    asyncio.run(run())
    return spoken, passes


def test_a_pause_ends_the_sentence_that_has_no_full_stop(monkeypatch):
    """The words come without one; the turn ends at the pause and Whisper's hearing of it brings the full stop."""
    ends = [*SAID[:-1], SAID[-1] + "."]
    finished = []
    monkeypatch.setattr(Turns, "finish", lambda self, text, whole: finished.append(text) or "")
    room_run(monkeypatch, Service(), whisper_says=ends)
    assert finished == [" ".join(ends)]


def test_words_are_used_as_they_come_and_whisper_hears_the_turn_once(monkeypatch):
    s = Service()
    spoken, passes = room_run(monkeypatch, s)
    assert " ".join(spoken).split() == SAID and len(spoken) > 10
    assert [final for final, _ in passes] == [True] and s.turns == 1


@pytest.mark.parametrize("how", ["die", "stall"])
def test_whisper_goes_on_when_the_service_fails_inside_a_turn(monkeypatch, how, capfd):
    spoken, passes = room_run(monkeypatch, Service(breaks=4.0, how=how))
    assert " ".join(spoken).split() == SAID             # every word, once, in order
    assert [final for final, _ in passes].count(True) == 1
    interim = [n for final, n in passes if not final]
    assert len(interim) >= 2 and interim[0] >= 9        # from where the turn was, not from its start again
    out = capfd.readouterr().out
    assert "nemotron stopped" in out and not any(w in out for w in SAID)


def test_a_room_puts_whispers_full_stops_on_the_words(monkeypatch):
    """Passes for full stops: a few in a turn, beside the words, which all come from the service. The turn's end is
    Whisper's as before."""
    monkeypatch.setenv("NEMOTRON_STOPS_S", "2.7")
    monkeypatch.setattr(sys.modules[__name__], "SAID_BY_WHISPER", [w + "." if w == "w5" else w for w in SAID])
    steps = []
    step = Turns.step
    monkeypatch.setattr(Turns, "step", lambda self, words: steps.append(words) or step(self, words))
    spoken, passes = room_run(monkeypatch, Service())
    assert [w.strip(".") for w in " ".join(spoken).split()] == SAID
    assert 2 <= len(passes) - 1 <= 4 and steps[-1][5] == "w5." and steps[-1][:5] == SAID[:5]


@pytest.mark.parametrize("how", ["die", "stall"])
def test_the_fallback_is_the_same_with_passes_for_full_stops(monkeypatch, how):
    monkeypatch.setenv("NEMOTRON_STOPS_S", "1.5")
    spoken, _ = room_run(monkeypatch, Service(breaks=4.0, how=how))
    assert " ".join(spoken).split() == SAID


def test_no_service_at_all_changes_nothing(monkeypatch):
    spoken, passes = room_run(monkeypatch, types.SimpleNamespace(url="http://127.0.0.1:9"))
    assert " ".join(spoken).split() == SAID
    assert [final for final, _ in passes].count(False) >= 5


def test_a_second_room_is_refused_and_keeps_whisper(monkeypatch):
    s = Service()
    s.service.live = 1                                  # its limit
    spoken, passes = room_run(monkeypatch, s)
    assert " ".join(spoken).split() == SAID and [f for f, _ in passes].count(False) >= 5


def test_what_has_begun_is_finished_when_whisper_hears_only_noise(monkeypatch):
    spoken, _ = room_run(monkeypatch, Service(), whisper_says=[])
    assert " ".join(spoken).split() == SAID[:len(" ".join(spoken).split())] and len(" ".join(spoken).split()) >= 23


def test_the_service_refuses_strangers_and_other_languages():
    s = Service()
    from websockets.sync.client import connect

    def code(path, token):
        with connect(s.url.replace("http", "ws") + path, additional_headers={"Authorization": f"Bearer {token}"}) as ws:
            try:
                return json.loads(ws.recv(timeout=5))["type"]
            except websockets.ConnectionClosed as e:
                return e.rcvd.code
    assert code("/listen?lang=en&rate=16000", "t") == "hello"
    assert code("/listen?lang=en", "x") == 4401 and code("/listen?lang=es", "t") == 4400 and code("/speak", "t") == 4400
    s.service.steps += [(.001, .01), (.002, .03)]
    assert s.service.info()["step_ms"]["max"] == 30.0


# ---------------------------------------------------------------- the model's tokens -> words

def test_pieces_become_words():
    path = os.path.join(support.ROOT, "services", "nemotron-stt", "hearing.py")
    hearing = support.load("nemotron_hearing", path)
    names = {1: "\u2581nine", 2: "teen", 3: "\u2581years", 4: ".", 9: "<blank>"}
    model = types.SimpleNamespace(silent={9}, pieces=lambda ts: [names[t] for t in ts])
    t = hearing.Turn(model)
    t.heard = .25
    assert t.add([(0, 1)]) == 0
    t.frames, t.heard = 2, .41
    assert t.add([(0, 2), (1, 3), (1, 9)]) == 0
    t.frames, t.heard = 4, .57
    assert t.add([]) is None and t.add([(1, 4)]) == 1
    assert t.words == [["nineteen", .08, .24, .41], ["years.", .32, .48, .57]]


def test_a_turn_goes_on_in_the_stream_of_the_one_before():
    hearing = support.load("nemotron_hearing", os.path.join(support.ROOT, "services", "nemotron-stt", "hearing.py"))
    names = {1: "\u2581home", 2: ".", 3: "\u2581He"}
    model = types.SimpleNamespace(silent=set(), pieces=lambda ts: [names[t] for t in ts])
    one = hearing.Turn(model)
    one.feed(np.zeros(16000))
    one.add([(0, 1)])
    one.state["cache"], one.frames = "kept", 12
    two = hearing.Turn(model, one)
    assert two.state is one.state and two.begun == 16000 and len(two.audio) == 16000      # some of it still to be heard
    two.frames = 11
    assert two.add([(0, 1)]) is None                    # at 0.96 s of the stream: the turn before said it
    two.frames = 14
    assert two.add([(0, 2), (2, 3)]) == 0               # and its full stop comes late
    assert [w[:2] for w in two.words] == [["He", .36]] and hearing.Turn(model).state == {}


def test_what_is_started_is_what_was_checked():
    import model_lock
    lock = model_lock.read()["nemotron"]
    with open(os.path.join(support.ROOT, "services", "nemotron-stt", "hearing.py")) as f:
        assert f'REVISION = "{lock.revision}"' in f.read()
    env = {"LANGS": "en,es", "SRCS": "en"}
    assert "nemotron" not in model_lock.needed(model_lock.read(), env)[0]
    assert "nemotron" in model_lock.needed(model_lock.read(), {**env, "NEMOTRON": "1"})[0]
