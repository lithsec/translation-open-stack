"""A voice that is behind catches up (server/pace.py): faster at the same pitch. No GPU.

    python -m pytest tests/test_pace.py
"""
import asyncio
import json
from concurrent.futures import Future

import numpy as np
import pytest

import pace
from engines.base import RATE, AudioStream, Voice
from test_engines import _Pool, make_set
from test_lanes import Ws

SECOND = b"\1\0" * RATE


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


def paced():
    clock = Clock()
    return pace.Pace(clock=clock), clock


# ---------------------------------------------------------------- how far behind, and how fast

def test_speed_goes_up_and_down_in_steps():
    p, clock = paced()
    assert p.speeds(["Uno."]) == [1.0]
    p.said(9, speed=1.0)
    assert p.behind() == 9
    assert p.speeds(["a" * 10] * 4) == [1.1, 1.2, 1.3, 1.3]        # not at once, and no further
    p.said(1, speed=1.3)
    clock.now += 9.5                                               # half a second left
    assert p.speeds(["a" * 10] * 4) == [1.2, 1.1, 1.0, 1.0]


def test_early_starts_sooner_and_stays_slower():
    clock = Clock()
    p = pace.Pace(clock=clock, early=True)
    p.said(0.9)
    assert p.speeds(["a"]) == [1.0]
    p.said(0.2)
    assert p.speeds(["a"]) == [1.1]
    p.said(20)
    assert p.speeds(["a" * 10] * 4) == [1.1, 1.2, 1.2, 1.2]


def test_clips_made_at_once_wait_for_each_other():
    p, _ = paced()
    assert p.speeds(["a" * 50] * 3) == [1.0, 1.1, 1.2]             # 3.5 s each: the third waits for nearly 7


def test_time_without_voice_is_not_owed():
    p, clock = paced()
    p.said(2)
    clock.now += 60
    assert p.behind() == 0
    p.said(3)
    assert p.behind() == 3


# ---------------------------------------------------------------- faster at the same pitch

def tone(hz, seconds):
    return (8000 * np.sin(2 * np.pi * hz * np.arange(int(RATE * seconds)) / RATE)).astype("<i2").tobytes()


def pitch(pcm):
    return np.argmax(np.abs(np.fft.rfft(pcm * np.hanning(len(pcm))))) * RATE / len(pcm)


@pytest.mark.parametrize("hz", [90, 220, 440])
@pytest.mark.parametrize("speed", [1.1, 1.2, 1.3])
def test_faster_at_the_same_pitch(hz, speed):
    audio = tone(hz, 3)
    out = np.frombuffer(pace.faster(audio, speed), dtype="<i2").astype(float)
    assert len(out) == pytest.approx(3 * RATE / speed, rel=0.03)
    assert pitch(out) == pytest.approx(hz, abs=1.5)
    level = np.sqrt((out[2400:-2400].reshape(-1, 1)[: (len(out) - 4800) // 480 * 480].reshape(-1, 480) ** 2).mean(axis=1))
    assert level.min() > 0.75 * level.max()                        # the frames meet: nothing cancels out


def test_any_chunks_the_same_sound():
    rng = np.random.default_rng(1)
    audio = (rng.normal(size=RATE * 2) * 3000).astype("<i2").tobytes()
    whole, closed = pace.faster(audio, 1.2), []

    def chunks():
        try:
            i = 0
            while i < len(audio):
                n = int(rng.integers(1, 9000))                     # half samples too
                yield audio[i:i + n]
                i += n
        finally:
            closed.append(True)
    out = pace.faster(AudioStream(chunks()), 1.2)
    assert b"".join(out.chunks) == whole and closed


def test_short_silent_and_untouched():
    assert pace.faster(None, 1.2) is None and pace.faster(b"", 1.2) == b""
    assert pace.faster(SECOND, 1.0) is SECOND
    assert pace.faster(b"\1\0" * 100, 1.3) == b"\1\0" * 100
    silence = pace.faster(b"\0\0" * RATE, 1.3)
    assert not any(silence) and len(silence) < 2 * RATE / 1.25


def test_each_sentence_of_any_voice_gets_its_speed():
    es = make_set()

    class Plain(Voice):
        name = "plain"

        def synthesise(self, text, lang):
            return SECOND
    es._chains["fr"] = [Plain(es.ctx)]
    got = [len(f.result()) for f in es.synthesise_futures("Un. Deux.", "fr", _Pool(), [1.0, 1.3])]
    assert got[0] == len(SECOND) and got[1] == pytest.approx(len(SECOND) / 1.3, rel=0.05)


# ---------------------------------------------------------------- in a room

class Pipe:
    """Every clip lasts three seconds at the voice's own speed."""

    def __init__(self):
        self.contexts, self.speeds = [], []

    def translate_batch(self, text, langs, src=None, context=None, edition=None, priority=False):
        self.contexts.append(context)
        return [f"{langs[0]} {text}"]

    def synthesise_futures(self, text, lang, edition=None, speeds=None):
        self.speeds += speeds or [None]
        f = Future()
        f.set_result(b"\1\0" * int(3 * RATE / (speeds or [1])[0]))
        return [f]


def spoken(srv, pipe, pieces, **switches):
    async def run():
        log, room = [], srv.Room()
        room.members = {Ws("es", log): "es"}
        room.turn_src = "en"
        for name, on in switches.items():
            setattr(room, name, on)
        for text in pieces:
            room.lane(pipe, "es").put(srv.rooms.Piece("en", text, list(room.members)))
            await room.drain()
        room.close_lanes()
        return [json.loads(x) if isinstance(x, str) and x.startswith("{") else x for _, x, _ in log]
    return asyncio.run(run())


PIECES = ["The ferry leaves at noon.", "It takes cars and bicycles.", "Tickets are sold on board.",
          "Dogs travel for free.", "The return trip is longer."]


def test_off_by_default(srv):
    pipe = Pipe()
    log = spoken(srv, pipe, PIECES)
    assert pipe.contexts == [None] * 5 and pipe.speeds == [None] * 5
    assert not [x for x in log if isinstance(x, dict)]


def test_a_room_catches_up(srv):
    pipe = Pipe()
    log = spoken(srv, pipe, PIECES, catch_up=True)
    assert pipe.speeds == [1.0, 1.1, 1.2, 1.3, 1.3] and pipe.contexts == [None] * 5
    assert [x["speed"] for x in log if isinstance(x, dict)] == [1.1, 1.2, 1.3]       # told when it changes


def test_a_room_catches_up_early(srv):
    pipe = Pipe()
    spoken(srv, pipe, PIECES, catch_up="early")
    assert pipe.speeds == [1.0, 1.1, 1.2, 1.2, 1.2]


@pytest.mark.parametrize("value, want", [("0", False), ("", False), ("false", False), ("1", True), ("early", "early")])
def test_what_the_switch_means(value, want):
    assert pace.switch(value) == want


@pytest.mark.parametrize("query, want", [({}, False), ({"catch_up": ["early"]}, "early"), ({"catch_up": ["1"]}, True), ({"catch_up": ["0"]}, False)])
def test_switch(srv, query, want):
    import handlers

    class Served:
        langs, srcs = ["es"], ["en"]
    assert handlers.parse_request({"lang": ["es"], **query}, Served())["catch_up"] == want
