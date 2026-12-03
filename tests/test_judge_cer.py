#!/usr/bin/env python3
"""eval/tools/judge.py cer(): zero-width and other Unicode format characters
(category Cf) don't count as characters, so a Khmer reference written with
U+200B between words scores like the same text without them.

    python -m pytest tests/test_judge_cer.py

Standard library only.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "eval", "tools"))
from judge import cer, norm_text  # noqa: E402

KM = "ខ្ញុំ ចង់ ទៅ"  # Khmer, three words


def test_zero_width_space_is_not_an_error():
    ref = KM.replace(" ", "​")
    assert cer(ref, KM) == 0.0
    assert cer(KM, ref) == 0.0


def test_other_format_characters_dropped():
    for ch in ("​", "‌", "‍", "⁠", "﻿", "­"):
        assert ch not in norm_text("a" + ch + "b")
    assert cer("ab‍c", "abc") == 0.0


def test_real_errors_still_count():
    ref = KM.replace(" ", "​")
    hyp = KM[:-1]  # last character missing
    letters = len("".join(KM.split()))
    assert cer(ref, hyp) == round(1 / letters, 3)
    assert cer("hello, world", "Hello world!") == 0.0
