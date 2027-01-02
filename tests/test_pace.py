"""A voice that is behind catches up (server/pace.py): faster at the same pitch, and in fewer words. No GPU.

    python -m pytest tests/test_pace.py
"""
import asyncio
import json
from concurrent.futures import Future

import numpy as np
import pytest

import pace
from engines import llmmt
from engines.base import RATE, AudioStream, Voice
from test_engines import _Pool, make_set
from test_lanes import Ws

SECOND = b"\1\0" * RATE


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


def paced(**switches):
    clock = Clock()
    return pace.Pace(clock=clock, **switches), clock


# ---------------------------------------------------------------- how far behind, and how fast

def test_speed_goes_up_and_down_in_steps():
    p, clock = paced(catch_up=True)
    assert p.speeds(["Uno."]) == [1.0]
    p.said(9, speed=1.0)
    assert p.behind() == 9
    assert p.speeds(["a" * 10] * 4) == [1.1, 1.2, 1.3, 1.3]        # not at once, and no further
    p.said(1, speed=1.3)
    clock.now += 9.5                                               # half a second left
    assert p.speeds(["a" * 10] * 4) == [1.2, 1.1, 1.0, 1.0]


def test_clips_made_at_once_wait_for_each_other():
    p, _ = paced(catch_up=True)
    assert p.speeds(["a" * 50] * 3) == [1.0, 1.1, 1.2]             # 3.5 s each: the third waits for nearly 7


def test_time_without_voice_is_not_owed():
    p, clock = paced(catch_up=True)
    p.said(2)
    clock.now += 60
    assert p.behind() == 0
    p.said(3)
    assert p.behind() == 3


def test_shorter_from_four_seconds_until_two():
    p, clock = paced(tighten=True)
    p.said(3.9)
    assert not p.shorter()
    p.said(0.2)
    assert p.shorter()
    clock.now += 2
    assert p.shorter()                                             # 2.1 s
    clock.now += 0.2
    assert not p.shorter()
    p.said(1.5)
    assert not p.shorter()
    assert p.speeds(["a"]) == [1.0]                                # its own switch
    other, _ = paced(catch_up=True)
    other.said(30)
    assert not other.shorter()


@pytest.mark.parametrize("source, out, kept", [
    ("It cost 1,250 dollars in 1998.", "Costó 1.250 dólares en 1998.", True),
    ("It cost 1,250 dollars in 1998.", "Costó 1.250 dólares.", False),
    ("At 7:30, please.", "A las 7:30.", True),
    ("Nobody came.", "Nadie vino.", True)])
def test_numbers_stay(source, out, kept):
    assert pace.keeps_numbers(source, out) is kept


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


def test_a_voices_own_speed_is_used_where_it_has_one():
    es = make_set()
    asked = []

    class Own(Voice):
        name, paced = "own", True

        def synthesise(self, text, lang, speed=1.0):
            asked.append(speed)
            return SECOND

    class Plain(Own):
        name, paced = "plain", False

        def synthesise(self, text, lang):
            return SECOND
    es._chains["es"], es._chains["fr"] = [Own(es.ctx)], [Plain(es.ctx)]
    own = [f.result() for f in es.synthesise_futures("Uno. Dos.", "es", _Pool(), [1.1, 1.2])]
    assert asked == [1.1, 1.2] and own == [SECOND, SECOND]
    plain = [len(f.result()) for f in es.synthesise_futures("Un. Deux.", "fr", _Pool(), [1.0, 1.3])]
    assert plain[0] == len(SECOND) and plain[1] == pytest.approx(len(SECOND) / 1.3, rel=0.05)


# ---------------------------------------------------------------- in a room

class Pipe:
    """Every clip lasts three seconds at the voice's own speed."""

    def __init__(self, short="{lang} short"):
        self.contexts, self.speeds, self.short = [], [], short

    def translate_batch(self, text, langs, src=None, context=None, edition=None, priority=False):
        self.contexts.append(context)
        if (context or {}).get("tight"):
            return [self.short.format(lang=langs[0])]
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


def test_a_room_tightens(srv):
    pipe = Pipe()
    log = spoken(srv, pipe, PIECES, tighten=True)
    assert [bool((c or {}).get("tight")) for c in pipe.contexts] == [False, False, True, True, True]
    assert pipe.speeds == [None] * 5 and "es short" in log


def test_a_shorter_wording_that_lost_a_number_is_not_said(srv):
    pipe = Pipe()
    log = spoken(srv, pipe, PIECES[:2] + ["Boat 12 is late."], tighten=True)
    assert "es Boat 12 is late." in log and "es short" not in log


def test_what_gemma_is_asked():
    ask = lambda **c: llmmt.request("chat", "m", "The ferry leaves.", "en", "es", c or None)[1]["messages"][0]["content"]  # noqa: E731
    line = llmmt.TIGHT.format(b="Spanish")
    assert line in ask(tight=True) and ask(tight=True).replace(line, "") == ask()
    assert ask(tight=True).endswith("The ferry leaves.")


@pytest.mark.parametrize("query, want", [({}, (False, False)), ({"catch_up": ["1"]}, (True, False)),
                                         ({"tighten": ["1"]}, (False, True)), ({"catch_up": ["0"]}, (False, False))])
def test_switches(srv, query, want):
    import handlers

    class Served:
        langs, srcs = ["es"], ["en"]
    req = handlers.parse_request({"lang": ["es"], **query}, Served())
    assert (req["catch_up"], req["tighten"]) == want
