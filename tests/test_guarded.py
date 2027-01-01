"""Simultaneous mode's guarded policy (server/guarded.py): where a piece of English speech may end.

    python -m pytest tests/test_guarded.py
"""
import asyncio
import types

import pytest

import guarded
import support

rooms = support.stack_server().rooms


def cut(text, spoken=0, sure=None, times=None):
    """The words that may be spoken now, of a turn whose last words may still change."""
    words = text.split()
    at = guarded.cut(words, spoken, len(words) if sure is None else sure, 4, times)
    return " ".join(words[spoken:at])


def test_a_full_stop_counts_once_the_next_word_is_heard():
    assert cut("We walked to the river.") == ""
    assert cut("We walked to the river. The", sure=5) == "We walked to the river."
    assert cut("Yes. Then we", sure=3) == ""                       # too short to speak alone


def test_a_comma_from_five_words():
    assert cut("When the rain stopped, we") == ""
    assert cut("When the long rain stopped, we") == "When the long rain stopped,"
    assert cut("When the rain stopped. It was late, and we") == "When the rain stopped."      # a sentence end is better


def test_never_after_a_word_that_needs_the_next_one():
    words = "the boy carried the basket of apples and the bread to the"
    got = cut(words)
    assert got == "the boy carried the basket of apples and the bread"
    assert guarded.key(got.split()[-1]) not in guarded.NEEDS_NEXT
    assert cut("it is in the of to and with by the from a") == ""


def test_before_a_clause_only_when_enough_words_wait():
    assert cut("the children played outside because they") == ""
    assert cut("the children played outside yesterday because they were very") == "the children played outside yesterday"


def test_a_pause():
    words = "the children played outside yesterday morning together nearby"
    times = [(i, i + .9) for i in range(8)]
    assert cut(words, times=times) == ""
    times[5:] = [(i + .2, i + 1.1) for i in range(5, 8)]              # 0.3 s after "yesterday"
    assert cut(words, times=times) == "the children played outside yesterday"
    assert cut(words, sure=5, times=times) == ""                    # five words wait, not six
    assert cut(words, times=[None] * 8) == ""


def flush(policy, src, passes):
    got = []
    room = types.SimpleNamespace(policy=policy, turn_src=src, spoken_words=[], translated_n=0, agree={}, edition=None,
                                 groups=lambda: {"es": []},
                                 lane=lambda pipe, lg: types.SimpleNamespace(put=lambda p: got.append(p.text)))
    for heard, sure, final in passes:
        words = heard.split()
        asyncio.run(rooms.room_flush(None, room, words[:sure], final, words, None))
    return got


def test_in_a_room_nothing_is_lost_and_other_speech_waits_for_sentences():
    passes = [("We went down to the old river. And", 7, False),
              ("We went down to the old river because the water was low, and", 12, False),
              ("We went down to the old river because the water was low, and we swam.", 15, True)]
    assert flush("guarded", "en", passes) == ["We went down to the old river.", "because the water was low,", "and we swam."]
    assert flush("guarded", "es", passes) == flush("sentence", "es", passes)


@pytest.mark.parametrize("words,want", [
    ([(" We", 0, 1), (" don", 1, 2), ("'t", 2, 3)], [(0, 1), (1, 3)]),
    ([(" We", 0, 1)], [None, None]), (None, [None, None])])
def test_word_times_fit_the_text(words, want):
    from engines.whisper import word_times
    ws = words and [types.SimpleNamespace(word=w, start=a, end=b) for w, a, b in words]
    assert word_times(types.SimpleNamespace(text=" We don't", words=ws)) == want
