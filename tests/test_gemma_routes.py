"""With Gemma's 8-bit weights served (HYMT=0, which scripts/start-llmmt.sh then sets), every direction of every language
goes to Gemma 4 first. Real routing (engines/manager.py, engines/llmmt.py) over the shipped languages.toml; which server
answers is set by hand. No GPU, no server.

    python -m pytest tests/test_gemma_routes.py
"""
import pytest

import stack_config as c
from engines import llmmt
from test_engines import FakeHyMT, FakeMadlad, make_set

GEMMA, MILMMT = llmmt.parse_server(c.GEMMA), llmmt.parse_server(c.MILMMT)
FP8 = [GEMMA[2], "RedHatAI/gemma-4-31B-it-FP8-dynamic"]

# (source, target) that something else translates although Gemma's 8-bit weights are served. Each needs a measured
# reason: a result that shows 8-bit Gemma clearly worse there, with its eval.
EXCEPTIONS = {}


def routes(monkeypatch, serving, hymt):
    """{(src, tgt): translator, or the model of its LLM server} with these servers answering ({server: ids})."""
    class Served(llmmt.LlmMT):
        def check_servers(self):
            for s in self._servers:
                self._models[s] = frozenset(i.lower() for i in serving.get(s, ()))
                self._up[s] = s in serving

    monkeypatch.setenv("LLMMT_HEALTH", "0")          # no watcher
    monkeypatch.setenv("HYMT", "1" if hymt else "0")
    table, _ = c.load()
    langs = sorted(table)
    translators = {"madlad": FakeMadlad, "llmmt": Served, **({"hymt": FakeHyMT} if hymt else {})}
    es = make_set(table, translators=translators, langs=langs, srcs=langs)
    out = {}
    for src in langs:
        for tgt in langs:
            if src != tgt:
                eng = es.translator_for(tgt, src)
                out[src, tgt] = eng.server_for(src, tgt)[2] if eng.name == "llmmt" else eng.name
    return out


def test_every_direction_is_gemmas_with_its_8_bit_weights(monkeypatch):
    got = routes(monkeypatch, {GEMMA: FP8}, hymt=False)
    n = len(c.load()[0])
    assert len(got) == n * (n - 1) and {"es", "ro", "km", "lo", "sw"} <= {s for s, _ in got}
    assert {d: t for d, t in got.items() if t != GEMMA[2]} == EXCEPTIONS


def test_lao_is_milmmts_where_it_runs(monkeypatch):
    """Nonprofit with MiLMMT started: clearly better there than any Gemma (major errors 4% against 18% out of English,
    7% against 18% into it, eval/2026-12-gemma-precision-domain)."""
    got = routes(monkeypatch, {GEMMA: FP8, MILMMT: [MILMMT[2]]}, hymt=False)
    assert got["en", "lo"] == got["lo", "en"] == MILMMT[2]
    assert all(t == GEMMA[2] for d, t in got.items() if "lo" not in d)


def test_without_gemma_everything_is_madlads(monkeypatch):
    assert set(routes(monkeypatch, {}, hymt=False).values()) == {"madlad"}


@pytest.mark.parametrize("gemma", ["w4", "none"])
def test_hymt_keeps_its_directions_beside_the_4_bit_weights(monkeypatch, gemma):
    got = routes(monkeypatch, {GEMMA: [GEMMA[2]]} if gemma == "w4" else {}, hymt=True)
    if gemma == "w4":
        into_en = {s for (s, t), e in got.items() if t == "en" and e == "hymt"}
        assert into_en == {"es", "fr", "pt", "de", "uk", "km", "sw"}
        assert {t for (s, t), e in got.items() if t != "en" and e != GEMMA[2]} == {"km"} and got["en", "km"] == "hymt"
        assert got["en", "ro"] == got["ro", "en"] == GEMMA[2]
    else:
        assert got["en", "ro"] == got["ro", "en"] == got["en", "sw"] == "madlad"
        assert got["en", "es"] == got["es", "en"] == got["en", "km"] == "hymt"
