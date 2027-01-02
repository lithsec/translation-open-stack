"""tools/gemma_heads.py: which pairs it knows, how it cuts words, and how it chooses layers and heads."""
import os
import sys

import pytest

from support import ROOT

sys.path.insert(0, os.path.join(ROOT, "tools"))
import gemma_heads as tool                                                       # noqa: E402

torch = pytest.importorskip("torch")
sys.path.insert(0, os.path.join(ROOT, "services", "gemma-attention"))


def test_all_means_both_directions_of_every_language():
    pairs = tool.pairs_of("all")
    assert {"en-pt", "de-en", "en-ht", "km-en", "en-lo"} <= set(pairs) and len(pairs) == len(set(pairs))
    with pytest.raises(SystemExit):
        tool.pairs_of("es-fr")
    with pytest.raises(SystemExit):
        tool.pairs_of("en-xx")


def test_words_are_cut_by_spaces_or_by_letters_with_their_marks():
    assert tool.cut("la casa vieja.", "es") == ["la", "casa", "vieja."]
    assert tool.cut("ខ្មែរ ល្អ", "km") == ["ខ្មែ", "រ", "ល្អ"]                       # a letter written under another stays with it
    assert tool.cut("房子 旧", "zh") == ["房", "子", "旧"]


class Tokens:
    """Two letters to a token."""
    def __call__(self, text, **_):
        at = [(i, min(i + 2, len(text))) for i in range(0, len(text), 2)]
        return type("E", (), {"input_ids": [hash(text[a:b]) for a, b in at], "offset_mapping": at})


def test_every_token_has_the_word_it_ends_in():
    assert tool.places(Tokens(), "abc de fgh", ["abc", "de", "fgh"])[1] == [0, 1, 1, 2, 2]


def case(reads, layers=4, heads=2, good=(2, 1)):
    """A sentence of 4 source and 4 target words, a token each: the good head reads `reads`, the others the last word."""
    table = torch.zeros(layers, heads, 5, 4)
    table[:, :, :, 3] = 1
    table[good] = 0
    for t, r in enumerate(reads):
        table[good][t + 1, r] = 1
    return table, [0, 1, 2, 3], [0, 1, 2, 3], {j: {j} for j in range(3)}, [True] * 4


def test_the_layer_and_head_that_read_right_are_found():
    cases = [case([0, 1, 2, 3])] * 3
    scores = {"en-es": tool.head_scores(cases)}
    assert scores["en-es"]["self"][2, 1] == 1
    layers = tool.shared_layers(scores, 1)
    assert layers == [2]
    mine = [({(a, b): c[0][a, b] for a in range(4) for b in range(2)}, *c[1:]) for c in cases]
    assert tool.best_heads(scores["en-es"], layers, mine) == ("self", [(2, 1)])
    assert tool.together([(2, 1)], 1, mine) == (1.0, 0.0, 0.0)


def test_a_head_that_reads_too_little_does_not_pass():
    c = case([0, 0, 1, 3])
    right, early, late = tool.together([(2, 1)], 1, [({(2, 1): c[0][2, 1]}, *c[1:])])
    assert (round(right, 2), round(early, 2), late) == (.33, .67, 0) and not tool.passes(right, early)
    assert tool.passes(.86, .07) and not tool.passes(.86, .11) and not tool.passes(.77, .05)
