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
    t = alignatt.AlignTurn(Gemma(target), whole, "English", "Spanish", "en", "es", **kw)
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


def test_a_full_stop_that_comes_after_its_word_lets_the_sentence_end():
    """Nemotron's words with Whisper's full stops (first_pass.full_stops): no new word, but something new to say."""
    target = [("Vimos", 1), ("la", 2), ("casa.", 3), ("Nos", 4), ("gustó", 5), ("mucho", 7)]
    before, after = "We saw the house we liked it".split(), "We saw the house. we liked it".split()
    t = turn(target)
    assert t.step(before) == "" and t.step(before) == "" and len(t.gemma.calls) == 1
    assert t.step(after) == "Vimos la casa." and len(t.gemma.calls) == 2


def test_a_full_stop_that_comes_when_its_place_has_passed_ends_no_later_sentence():
    target = [("Vimos", 1), ("la", 2), ("casa", 3), ("nos", 4), ("gustó", 5), ("mucho", 6), ("ayer.", 8), ("Sí", 9)]
    before = "We saw the house we liked it very much".split()
    after = "We saw the house. we liked it very much yesterday evening".split()
    t = turn(target)
    assert t.step(before) == "Vimos la casa nos gustó mucho"
    assert t.step(after) == ""
    assert t.step([*after[:-1], "evening.", "Then", "we"]) == "ayer."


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
    assert piece("la casa era vieja. Nosotros siempre vivimos cerca") == "la casa era vieja."
    assert piece("ayer por la noche vino Ana", "Torres") == "ayer por la noche vino"
    assert piece("ayer por la noche vino Ana T.", "Torres") == "ayer por la noche vino"
    assert piece("ayer por la noche dijo: «", "vamos") == "ayer por la noche dijo:"
    assert piece("ayer por la noche vino Ana", "con") == "ayer por la noche vino Ana"


def settled(*hearings):
    """A word in brackets is one the recogniser is not sure of."""
    return " ".join(alignatt.settled([([w.strip("()") for w in h.split()], [0.3 if "(" in w else 0.9 for w in h.split()])
                                      for h in hearings]))


def test_words_settle_when_two_hearings_agree():
    assert settled("The boat") == ""
    assert settled("The boat", "The boat leaves") == "The boat"
    assert settled("the Boat,", "The boat leaves at") == "The boat"            # case and commas change nothing
    assert settled("The boat leaves", "The boat leaves") == "The boat leaves"


def test_a_word_heard_two_ways_waits_for_three():
    once = ["The goat is", "The boat is sold", "The goat sold the"]
    assert settled(*once[:2]) == "The"
    assert settled(*once, "The goat sold the farm") == "The"                   # twice, but it was a boat before
    assert settled(*once, *["The goat sold the farm"] * 2) == "The goat sold the farm"
    assert settled("The goat", "The boat leaves", "The boat leaves") == "The boat leaves"      # the end of a hearing


def test_a_word_that_comes_and_goes_holds_up_only_itself():
    heard = ["Yes. We sold the boat", "We sold the boat in", "Yes. We sold the boat in May", "Yes. We sold the boat in May"]
    assert settled(*heard[:3]) == settled(*heard) == ""
    assert settled(*heard, heard[3]) == "Yes. We sold the boat in May"
    assert settled(*heard[:2], *["We sold the boat in May"] * 2) == "We sold the boat in May"


def test_a_word_the_recogniser_is_not_sure_of_waits_for_four():
    assert settled("The (goat) is", "The goat is") == "The"
    assert settled("The goat is", "The (goat) is") == "The"
    assert settled("The (goat) is", "The goat is", "The goat is") == "The goat is"      # sure twice by now
    assert settled(*["The (goat) is"] * 3) == "The" and settled(*["The (goat) is"] * 4) == "The goat is"


def test_a_full_stop_that_comes_late_is_a_change():
    assert settled("We had tea", "We had tea.", "We had tea. Bread") == "We had tea."     # the audio stopped there
    list_ = "They brought us tea, bread and"
    assert settled(list_, list_) == list_
    late = "They brought us tea. Bread and butter"
    for n in (1, 2):
        assert settled(list_, list_, *[late] * n) == "They brought us"
    assert settled(list_, list_, *[late] * 3) == late
    assert settled("Meet Dr. Lee at", "Meet Dr. Lee at noon") == "Meet Dr. Lee at"


def test_an_editors_brackets_are_not_spoken():
    from engines.common import unbracket
    assert unbracket("Vieron [barcos] viejos", "They saw old ones") == "Vieron barcos viejos"
    assert unbracket("Vieron [barcos] viejos", "They saw old [boats]") == "Vieron [barcos] viejos"


def test_in_fewer_words_while_the_lane_says_so():
    t, asked = turn(TARGET), []
    go_on = t.gemma.go_on
    t.gemma.go_on = lambda head, *a, **k: asked.append(head) or go_on(head, *a, **k)
    t.step(SOURCE[:6])
    t.tight = True
    t.finish(" ".join(SOURCE))
    assert asked[0] == alignatt.instruction("English", "Spanish")
    assert asked[1] == alignatt.TIGHT.format(b="Spanish") + asked[0] and "negation" in asked[1]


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
    f.write_text(json.dumps({"pairs": {"en-es": {"heads": "3.1"}, "en-fr": {"heads": "3.1", "pass": False},
                                       "en-km": {"heads": "3.1", "pass": True}}}))
    monkeypatch.setattr(alignatt, "HEADS_FILE", str(f))
    assert alignatt.heads_for("en", "es") and alignatt.heads_for("es", "en") is None and alignatt.heads_for(None, "es") is None
    assert alignatt.heads_for("en", "fr") is None           # did not pass
    assert alignatt.heads_for("en", "km") is None           # its words are not written apart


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
        return alignatt.AlignTurn(self, whole, "English", "Spanish", src, lang) if lang == "es" else None

    def translate_batch(self, text, langs, src=None, context=None, edition=None, **kw):
        return [text.upper()]


@pytest.mark.parametrize("words, waits_for", [
    ("who came 19 years", [0, 1, 4, 4]),                            # "later" or "ago" is not there yet
    ("who came 19 years later", [0, 1, 4, 4, 4]),
    ("who came nineteen years, and", [0, 1, 3, 3, 5]),              # punctuation: nothing follows
    ("not everyone who saw", [1, 1, 2, 3]),
    ("near the end of the", [0, 2, 2, 5, 5]),
    ("she never", [0, 2]),
])
def test_a_source_word_can_wait_for_the_one_that_says_what_it_means(words, waits_for):
    assert alignatt.closes(words.split(), "en") == waits_for


def test_a_number_of_years_is_not_spoken_before_the_word_behind_it():
    source = "She has joined our choir 19 years later quite gladly.".split()
    target = [("Se", 2), ("unió", 2), ("al", 4), ("coro", 4), ("19", 5), ("años", 6), ("después,", 7), ("bastante", 8), ("contenta.", 9)]
    t = turn(target)
    assert "19" not in t.step(source[:7])                           # "19 years"
    assert t.step(source) == "19 años después, bastante"


@pytest.mark.parametrize("fail_after", [None, 0, 1, 2, 3, 5])
def test_in_a_room_every_word_is_said_once_whenever_it_fails(srv, monkeypatch, fail_after):
    turns = turns_of(2) + [" ".join(f"long{i}" for i in range(22)) + "."]
    said = play(srv, monkeypatch, Room(fail_after=fail_after), ["es", "ht"], turns, policy="alignatt")
    want = " ".join(turns).upper()
    assert text(said, "es") == want and text(said, "ht") == want
    if fail_after is None:
        assert len(said["es"]) > len(said["ht"])         # sooner than whole sentences


def test_a_room_speaks_only_settled_words(srv):
    """Hearings as a recogniser gives them: a wrong word that two in a row have, and an earlier one had not."""
    heard = ["They sold the boat at", "They sold the goat at", "They sold the goat at the", "They sold the goat at the old",
             "They sold the boat at the old harbour", "They sold the boat at the old harbour today."]
    log = []

    class Ws:
        async def send(self, data):
            if isinstance(data, str) and '"delta"' in data:
                log.append(json.loads(data)["delta"].strip())

    class Pipe(Room):
        def transcribe(self, audio, src, want_segments=False, confidence=None):
            assert (confidence is None) == (len(heard) == 1)            # not needed when the turn is over
            return heard.pop(0), []

        def synthesise_futures(self, text, lang, edition=None, **kw):
            return []

    async def go():
        import numpy as np
        room = srv.Room()
        room.stream, room.policy, room.members = True, "alignatt", {Ws(): "es"}
        while heard:
            await srv.room_pass(Pipe(), room, np.zeros(32000, dtype=np.float32), "en", len(heard) == 1)
            await room.drain()
        room.close_lanes()
        return room
    room = asyncio.run(go())
    assert " ".join(log) == "THEY SOLD THE BOAT AT THE OLD HARBOUR TODAY."
    assert room.hearings == []


def test_how_sure_whisper_is_of_each_word():
    from types import SimpleNamespace as N
    from engines.whisper import word_confidence
    parts = [N(word=" Ana", probability=0.9), N(word=" left", probability=0.8), N(word="-over", probability=0.4),
             N(word=" tea.", probability=0.7)]
    assert word_confidence(N(text=" Ana left-over tea.", words=parts)) == [0.9, 0.4, 0.7]
    assert word_confidence(N(text=" Ana left over tea.", words=parts)) == [1.0] * 4      # they do not add up
