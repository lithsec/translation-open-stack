"""Simultaneous mode's alignatt policy (server/alignatt.py): what may be spoken from what the heads read, what a piece
may end on, the end of a turn, and what happens when anything fails. Gemma is a stand-in; no GPU, no server.

    python -m pytest tests/test_alignatt.py
"""
import asyncio
import json
import os
import shutil
import tempfile

import pytest

import alignatt
from support import ROOT
from test_agree import play, text, turns_of


class Gemma:
    """Goes on from what was spoken with the next words of `target`, [(word, source word it reads)]; a word is two
    tokens, and the id of a token is its place."""

    def __init__(self, target, known=None):
        self.target, self.calls, self.known = target, [], known
        self.fail = None

    def go_on(self, head, source, spoken, limit, attention=True):
        self.calls.append((source, list(spoken), attention))
        if self.fail:
            raise self.fail
        out = []
        for n in range(len(spoken) // 2, len(self.target)):
            word, reads = self.target[n]
            out += [(2 * n, " " + word[:1] if n else word[:1], reads), (2 * n + 1, word[1:], reads)]
        return out[:limit], len(out) <= limit


def turn(target, **kw):
    said = []

    def whole(s):
        said.append(s)
        return f"<{s}>"
    t = alignatt.AlignTurn(Gemma(target), whole, "English", "Spanish", "es", **kw)
    t.whole_said = said
    return t


SOURCE = "We saw the old house near the river yesterday.".split()
TARGET = [("Vimos", 1), ("la", 2), ("casa", 4), ("vieja", 3), ("cerca", 5), ("del", 6), ("río", 7), ("ayer.", 8)]


def test_words_wait_for_the_source_words_they_read():
    t = turn(TARGET)
    assert t.step(SOURCE[:4]) == ""                     # too few to begin with: no call
    assert t.step(SOURCE[:5]) == "" and len(t.gemma.calls) == 1      # "casa" reads the newest word
    assert t.step(SOURCE[:5]) == "" and len(t.gemma.calls) == 1      # no new words: no call
    assert t.step(SOURCE[:6]) == "Vimos la casa vieja"
    assert t.step(SOURCE[:8]) == ""                     # "cerca del": short, and it leans on the next word
    assert t.gemma.calls[-1][1] == list(range(8))       # from exactly what was spoken
    assert t.finish(" ".join(SOURCE)) == "cerca del río ayer."
    assert t.spoken == [w for w, _ in TARGET] and not t.whole_said


def test_a_piece_does_not_end_on_a_word_that_leans_on_the_next():
    words = [(w, [0], 0) for w in "Vimos casas viejas cerca de la".split()]
    assert turn([]).piece(words) == 4 and turn([]).piece(words[:3]) == 0
    words = [(w, [0], 0) for w in "Sí, gracias. Vimos la".split()]
    assert turn([]).piece(words) == 2                   # short, but the end of a sentence


def test_a_piece_ends_at_a_sentence_end_and_not_inside_a_name():
    def piece(text, following=""):
        t = turn([])
        t.following = following
        words = text.split()
        return " ".join(words[:t.piece([(w, [], 0) for w in words])])
    assert piece("la casa era muy vieja. Nosotros siempre") == "la casa era muy vieja."
    assert piece("la casa era vieja. Nosotros siempre vivimos cerca") == "la casa era vieja. Nosotros siempre vivimos cerca"
    assert piece("ayer por la noche vino Ana", "Torres") == "ayer por la noche vino"
    assert piece("ayer por la noche vino Ana T.", "Torres") == "ayer por la noche vino"
    assert piece("ayer por la noche dijo: «", "vamos") == "ayer por la noche dijo:"
    assert piece("ayer por la noche vino Ana", "con") == "ayer por la noche vino Ana"


def test_a_sentence_the_speaker_has_not_ended_is_not_ended():
    target = [("Vimos", 0), ("casas", 1), ("muy", 1), ("viejas", 2), ("allí.", 3)]
    t = turn(target)
    assert t.step("We saw old houses near the river".split()) == "Vimos casas muy viejas"
    t = turn(target)
    assert t.step("We saw old houses. Near the river".split()) == "Vimos casas muy viejas allí."


def test_comments_are_never_spoken():
    t = turn([("Vimos", 0), ("casas", 1), ("muy", 1), ("viejas.", 2), ("Note:", 3), ("the", 3), ("text", 3), ("is", 3)])
    assert t.step("We saw houses. And then we left the town".split()) == "Vimos casas muy viejas."
    t = turn([("Here", 0), ("is", 0), ("the", 0), ("translation:", 0), ("Vimos", 1), ("casas", 2)])
    source = "We saw old houses there. And then".split()
    assert t.step(source) == "<We saw old houses there.>" and t.failed      # whole sentences from here


def test_after_a_failure_whole_sentences_and_nothing_twice_or_lost():
    t = turn(TARGET)
    assert t.step(SOURCE[:6]) == "Vimos la casa vieja"
    t.gemma.fail = OSError("down")
    assert t.step(SOURCE[:8]) == "" and t.failed
    more = SOURCE + "We went home and".split()
    assert t.step(more) == "<near the river yesterday.>"
    assert t.finish(" ".join(more + ["slept."])) == "<We went home and slept.>"
    assert len(t.gemma.calls) == 2


@pytest.mark.parametrize("fail", [OSError("down"), None])
def test_an_end_that_fails_or_is_empty_is_translated_by_itself(fail):
    t = turn(TARGET)
    t.step(SOURCE[:6])
    t.gemma.fail, t.gemma.target = fail, TARGET[:4]     # down, or it thinks that all is said
    assert t.finish(" ".join(SOURCE)) == "<near the river yesterday.>"


def test_a_short_turn_is_translated_whole():
    t = turn(TARGET)
    assert t.step(["Thank"]) == "" and t.finish("Thank you.") == "<Thank you.>" and not t.gemma.calls


def test_words_from_tokens():
    out = [(1, ",", 0), (2, " l", 1), (3, "'", 9), (4, "été", 2), (5, " …", 3), (6, " fin", 4), (7, ".", 9)]
    assert alignatt.split_words(out, True) == [("l'été", [1, 2, 3, 4], 2), ("…", [5], 3), ("fin.", [6, 7], 4)]
    with pytest.raises(alignatt.HalfWord):
        alignatt.split_words([(1, "s", 0), (2, " y", 1)], True)
    t = turn([("s", 0)])
    t.spoken, t.ids = ["casa"], [5]
    t.gemma.go_on = lambda *a, **k: ([(1, "s", 0)], True)
    assert t.step(SOURCE) == "" and not t.failed


@pytest.fixture
def answers(monkeypatch):
    monkeypatch.syspath_prepend(os.path.join(ROOT, "services", "gemma-attention"))
    import answers as module
    monkeypatch.setattr(module, "WAIT_S", 0.1)
    folder = tempfile.mkdtemp(dir="/tmp")            # a socket's path must be short
    a = module.Answers(folder + "/s")
    yield a, folder + "/s"
    a.close()
    shutil.rmtree(folder)


def test_what_goes_to_gemma_and_comes_back(answers, monkeypatch):
    """The prompt in tokens, the span asked for, and the source words from the answer's rows."""
    sent, (kept, path) = [], answers

    def post(url, body, timeout=None):
        sent.append((url, body))
        if url.endswith("/tokenize"):
            n = {"Good morning all": (["Good", "▁mor", "ning", "▁all"], 10)}.get(body["prompt"], (["x", "y"], 50))
            return {"tokens": [n[1] + i for i in range(len(n[0]))], "token_strs": n[0]}
        share = [[.9, .1, 0, 0], [0, .4, .4, .2], [0, 0, 0, 1]]
        kept.put("cmpl-1", json.dumps({"share": share, "mass": [1, 1, 1]}).encode())
        return {"choices": [{"token_ids": [7, 8, 1], "logprobs": {"tokens": ["Buen", "os", "<turn|>"]},
                             "finish_reason": "stop"}], "kv_transfer_params": {"gemma_attention": [path, "cmpl-1"]}}
    monkeypatch.setattr(alignatt, "post", post)
    g = alignatt.Gemma("http://x/v1", "gemma", {"heads": "3.1", "row": "before"}, salt="s")
    assert g.go_on("head", "Good morning all", [5], 9) == ([(7, "Buen", 0), (8, "os", 1)], True)
    body = sent[-1][1]
    assert body["prompt"] == [50, 51, 10, 11, 12, 13, 50, 51, 5] and body["cache_salt"] == "s"
    assert body["kv_transfer_params"] == {"gemma_attention": {"heads": "3.1", "first": 8, "start": 2, "end": 6}}
    assert not kept.kept and sent[0][0] == "http://x/tokenize"
    g.heads = {"heads": "3.1", "row": "self"}
    assert g.go_on("head", "Good morning all", [5], 9)[0] == [(7, "Buen", 1), (8, "os", 2)]
    with pytest.raises(ValueError):
        g.answer([path, "another"])                  # none came
    with pytest.raises(ValueError):
        g.answer(None)
    assert alignatt.clean(["a<|turn>", "<|", "b"]) == "aturn> - b"


def test_only_calibrated_pairs_have_heads(tmp_path, monkeypatch):
    f = tmp_path / "h.json"
    f.write_text(json.dumps({"pairs": {"en-es": {"heads": "3.1"}}}))
    monkeypatch.setattr(alignatt, "HEADS_FILE", str(f))
    assert alignatt.heads_for("en", "es") and alignatt.heads_for("es", "en") is None and alignatt.heads_for(None, "es") is None


class Room:
    """es has heads and reads word for word; ht has none."""

    def __init__(self, slow=0.0, fail_after=None):
        self.slow, self.fail_after, self.log, self.calls = slow, fail_after, [], 0

    def go_on(self, head, source, spoken, limit, attention=True):
        self.calls += 1
        if self.fail_after is not None and self.calls > self.fail_after:
            raise OSError("down")
        words = source.upper().split()
        out = [(i, (" " if i else "") + w, i) for i, w in enumerate(words)][len(spoken):]
        return out[:limit], len(out) <= limit

    def align_turn(self, src, lang, context=None, edition=None, whole=None):
        return alignatt.AlignTurn(self, whole, "English", "Spanish", lang) if lang == "es" else None

    def translate_batch(self, text, langs, src=None, context=None, edition=None, **kw):
        return [text.upper()]


@pytest.mark.parametrize("fail_after", [None, 0, 1, 2, 3, 5])
def test_in_a_room_every_word_is_said_once_whenever_it_fails(srv, monkeypatch, fail_after):
    turns = turns_of(2) + [" ".join(f"long{i}" for i in range(22)) + "."]
    said = play(srv, monkeypatch, Room(fail_after=fail_after), ["es", "ht"], turns, policy="alignatt")
    want = " ".join(turns).upper()
    assert text(said, "es") == want and text(said, "ht") == want
    if fail_after is None:
        assert len(said["es"]) > len(said["ht"])         # sooner than whole sentences
