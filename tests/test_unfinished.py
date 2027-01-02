"""A piece that a pause cut off inside a sentence (LITHOS_UNFINISHED): what its translator is told. No GPU.

    python -m pytest tests/test_unfinished.py
"""
import asyncio

import pytest

import lanes
from engines import llmmt
from test_lanes import Pipe, room_of

CUT, REST = "Not everyone who bought a ticket,", "will get a seat on the morning ferry."


def told(srv, monkeypatch, pieces, on=True, utterance=False, **context):
    """The context that the translator got with each piece."""
    monkeypatch.setattr(lanes, "UNFINISHED", on)

    async def run():
        pipe = Pipe()
        room, _ = room_of(srv, ["fr"], **context)
        for text in pieces:
            room.lane(pipe, "fr").put(lanes.Piece("en", text, list(room.members),
                                                  lanes.Utterance(1, {}, 0, 1) if utterance else None))
            await room.drain()
        room.close_lanes()
        return [c for _, _, c in pipe.seen]
    return asyncio.run(run())


def asked(sentence, context=None, src="en"):
    return llmmt.request("chat", "m", sentence, src, "fr", context)[1]["messages"][0]["content"]


def test_only_the_piece_that_stops_inside_a_sentence(srv, monkeypatch):
    assert told(srv, monkeypatch, [CUT, REST]) == [{"unfinished": True}, None]
    both = told(srv, monkeypatch, [CUT, REST], enabled=True)
    assert "unfinished" not in both[1] and both[1]["pieces"] == [CUT]


def test_off_by_default_and_for_utterances(srv, monkeypatch):
    assert lanes.UNFINISHED is False
    assert told(srv, monkeypatch, [CUT], on=False) == [None]
    assert told(srv, monkeypatch, [CUT], utterance=True) == [None]


def test_only_the_last_sentence_of_a_piece():
    c = {"pieces": ["x"], "unfinished": True}
    assert llmmt.sentence_contexts(c, 1) == [c]
    assert llmmt.sentence_contexts(c, 3) == [{"pieces": ["x"]}, {"pieces": ["x"]}, c]
    assert llmmt.sentence_contexts(None, 2) == [None, None]


@pytest.mark.parametrize("text", [CUT, "We don't sell tickets", "We don’t sell tickets", "It cannot leave without"])
def test_gemma_is_told_of_a_cut_negation(text):
    assert llmmt.UNFINISHED.format(a="English", b="French") in asked(text, {"unfinished": True})


@pytest.mark.parametrize("text, src", [("All who bought a ticket,", "en"), ("Nobles note the knot,", "en"),
                                       ("No todos los que compraron", "es")])
def test_every_other_request_stays_as_it_was(text, src):
    assert asked(text, {"unfinished": True}, src) == asked(text, None, src)
