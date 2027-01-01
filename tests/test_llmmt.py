"""server/engines/llmmt.py against a stand-in OpenAI-compatible server: which
pairs go to which server, the two prompt styles, and what a failure leaves for
MADLAD. Standard library only.

    python -m pytest tests/test_llmmt.py
"""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import stack_config as c
from engines import llmmt
from engines.base import Context

SEEN = []
SCRIPT = []         # the next answers, when a test sets them (a number: seconds to keep one waiting)


class Fake(BaseHTTPRequestHandler):
    def do_GET(self):
        ids = getattr(self.server, "ids", None)
        if ids is None:
            self.send_error(501)
            return
        data = json.dumps({"object": "list", "data": [{"id": i} for i in ids]}).encode()
        self.send_response(200)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        SEEN.append((self.server.server_port, self.path, body))
        if "SLOW" in json.dumps(body):
            time.sleep(0.4)
        if SCRIPT:
            reply = SCRIPT.pop(0)
            if isinstance(reply, float):
                time.sleep(reply)
                reply = "late"
            data = json.dumps({"choices": [{"message": {"content": reply}, "text": reply}]}).encode()
            self.send_response(200)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            try:
                self.wfile.write(data)
            except OSError:
                pass                 # nobody waited
            return
        if "FAIL" in json.dumps(body):
            self.send_response(500)
            self.end_headers()
            return
        if self.path.endswith("/completions") and "prompt" in body:
            src = body["prompt"].split("\n")[-2].split(": ", 1)[1]   # the last source line
            reply = {"choices": [{"text": f" <{src}>\nignored"}]}
        else:
            src = body["messages"][0]["content"].rsplit("\n\n", 1)[1]   # the sentence comes last
            reply = {"choices": [{"message": {"content": f"[{src}]"}}]}
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


class Server(ThreadingHTTPServer):
    request_queue_size = 64   # llmmt sends every target at once; the default backlog of 5 refuses some


def serve(ids=None):
    srv = Server(("127.0.0.1", 0), Fake)
    srv.ids = ids
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_port


class FakeHyMT:
    available = True

    def supports_source(self, lang):
        return lang != "ht"

    takes_context = True
    got_context = None

    def translate(self, sentences, src, targets, text=None, context=None):
        FakeHyMT.got_context = context
        return {t: f"hymt:{' '.join(sentences)}" for t in targets}


def engine():
    a, b = serve(), serve()
    ctx = Context(table={"ht": {"translator": "llmmt", "llmmt": f"chat http://127.0.0.1:{a}/v1 g4"},
                         "lo": {"translator": "llmmt", "llmmt": f"milmmt http://127.0.0.1:{b}/v1 mi"},
                         "en": {"translator": "llmmt"}})
    ctx.engine = lambda kind, name: FakeHyMT() if name == "hymt" else None
    e = llmmt.LlmMT(ctx)
    e.load()
    return e, a, b


def test_a_pair_goes_to_the_server_its_non_english_side_names():
    e, a, b = engine()
    SEEN.clear()
    assert e.translate(["Bonjou.", "Mèsi."], "ht", ["en"]) == {"en": "[Bonjou.] [Mèsi.]"}
    assert {p for p, _, _ in SEEN} == {a}
    SEEN.clear()
    assert e.translate(["Hello."], "en", ["lo"]) == {"lo": "<Hello.>"}   # MiLMMT: the card's prompt, first line
    port, path, body = SEEN[0]
    assert port == b and path == "/v1/completions" and body["stop"] == ["\n"]
    assert body["prompt"] == "Translate this from English to Lao:\nEnglish: Hello.\nLao:"


def test_chat_style_sends_the_shootout_prompt_at_temperature_0():
    e, a, _ = engine()
    SEEN.clear()
    e.translate(["One dose, not two."], "en", ["ht"])
    _, path, body = SEEN[0]
    assert path == "/v1/chat/completions" and body["model"] == "g4" and body["temperature"] == 0
    assert body["messages"][0]["content"].startswith("Translate this English sentence into natural Haitian Creole.")


def test_a_pair_no_server_names_stays_with_hymt():
    e, _, _ = engine()
    SEEN.clear()
    assert e.translate(["Hola."], "es", ["en"]) == {"en": "hymt:Hola."}
    assert SEEN == []


def test_every_target_goes_to_the_server_at_once():
    a = serve()
    table = {t: {"translator": "llmmt", "llmmt": f"chat http://127.0.0.1:{a}/v1 g4"} for t in ("ht", "es", "fr", "de")}
    e = llmmt.LlmMT(Context(table=table))
    e.load()
    t0 = time.monotonic()
    got = e.translate(["SLOW one.", "SLOW two."], "en", ["ht", "es", "fr", "de"])
    took = time.monotonic() - t0
    assert set(got) == {"ht", "es", "fr", "de"}
    assert took < 1.2, took      # 8 calls of 0.4 s: about 0.4 s at once, 3.2 s one after another


def test_a_failed_sentence_leaves_the_target_to_madlad():
    e, _, _ = engine()
    assert e.translate(["fine", "FAIL"], "en", ["ht"]) == {}   # nothing half-translated


def test_a_bad_server_line_is_refused_by_the_config_check():
    assert llmmt.LlmMT.check_lang("ht", "chat not-a-url m")
    assert llmmt.LlmMT.check_lang("ht", "chat http://127.0.0.1:8101/v1 some/model") is None



CTX = {"pieces": ["Bonjou.", "Kijan ou ye?"], "translations": {"en": "Hello. How are you?", "lo": "ສະບາຍດີ"}}


def test_no_context_sends_exactly_the_old_prompts():
    for style in ("chat", "milmmt"):
        assert llmmt.request(style, "m", "Hi.", "en", "ht") == llmmt.request(style, "m", "Hi.", "en", "ht", None)
        assert llmmt.request(style, "m", "Hi.", "en", "ht", {}) == llmmt.request(style, "m", "Hi.", "en", "ht")


def test_chat_context_goes_above_the_instruction_and_the_sentence_stays_last():
    e, a, _ = engine()
    SEEN.clear()
    assert e.translate(["Mwen byen."], "ht", ["en"], context=CTX) == {"en": "[Mwen byen.]"}
    content = SEEN[0][2]["messages"][0]["content"]
    assert content.startswith("The Haitian Creole text before this one, for context only.")
    assert "Bonjou.\nKijan ou ye?" in content and "Hello. How are you?" in content
    assert content.index("Translate this Haitian Creole sentence") > content.index("Hello. How are you?")
    assert content.rsplit("\n\n", 1)[1] == "Mwen byen."


def test_context_keeps_at_most_two_pieces():
    _, body = llmmt.request("chat", "m", "x", "ht", "en", {"pieces": ["alpha", "beta", "gamma"]})
    content = body["messages"][0]["content"]
    assert "alpha" not in content and "beta\ngamma" in content


def test_milmmt_takes_the_previous_pair_as_one_earlier_exchange():
    _, body = llmmt.request("milmmt", "mi", "Thank you.", "en", "lo",
                            {"pieces": ["Hello."], "translations": {"lo": "ສະບາຍດີ"}})
    assert body["prompt"] == ("Translate this from English to Lao:\nEnglish: Hello.\nLao: ສະບາຍດີ\n"
                              "English: Thank you.\nLao:")
    _, body = llmmt.request("milmmt", "mi", "Thank you.", "en", "lo", {"pieces": ["Hello."]})   # nothing to pair
    assert body["prompt"] == "Translate this from English to Lao:\nEnglish: Thank you.\nLao:"


def test_a_repeated_previous_translation_is_dropped():
    class Rep(llmmt.LlmMT):
        def call(self, server, sentence, src, tgt, context=None):
            return "Hello. How are you? I am fine."
    e, _, _ = engine()
    r = Rep(e.ctx)
    r.load()
    assert r.translate(["Mwen byen."], "ht", ["en"], context=CTX) == {"en": "I am fine."}


def test_pairs_left_to_hymt_get_the_context_too():
    e, _, _ = engine()
    FakeHyMT.got_context = None
    fake = FakeHyMT()
    e.ctx.engine = lambda kind, name: fake if name == "hymt" else None
    assert e.translate(["Hola."], "es", ["en"], context=CTX) == {"en": "hymt:Hola."}
    assert FakeHyMT.got_context == CTX


def test_a_server_that_does_not_answer_is_not_offered(monkeypatch):
    """Health: a refused connection marks the server down, so the stack's
    translator list moves on; any HTTP answer (even 501 to GET) counts as up."""
    import socket
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    dead = sock.getsockname()[1]
    sock.close()                                   # nothing listens there now
    up = serve()
    ctx = Context(table={"ht": {"translator": ["llmmt", "madlad"], "llmmt": f"chat http://127.0.0.1:{dead}/v1 g4"},
                         "lo": {"translator": ["llmmt", "madlad"], "llmmt": f"milmmt http://127.0.0.1:{up}/v1 mi"}})
    ctx.engine = lambda kind, name: None
    e = llmmt.LlmMT(ctx)
    e.load()
    assert not e.supports_pair("en", "ht") and not e.supports_pair("ht", "en")
    assert e.supports_pair("en", "lo") and e.supports_pair("lo", "en")
    assert not e.supports_pair("en", "es")         # no server named for the pair
    monkeypatch.setenv("LLMMT_HEALTH", "0")       # checks off: every named server counts as up
    e2 = llmmt.LlmMT(ctx)
    e2.load()
    assert e2.supports_pair("en", "ht")



def _dead_port():
    import socket
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()                                   # nothing listens there now
    return port


def test_a_list_of_server_lines_is_checked_line_by_line():
    ok = ["milmmt http://127.0.0.1:8102/v1 mi", "chat http://127.0.0.1:8101/v1 g4"]
    assert llmmt.LlmMT.check_lang("lo", ok) is None
    assert llmmt.LlmMT.check_lang("lo", [ok[0], "chat not-a-url m"])
    assert llmmt.LlmMT.check_lang("lo", [])
    assert llmmt.LlmMT.check_lang("lo", [ok[0], ok[0]])
    assert llmmt.server_lines(ok[0]) == [ok[0]] and llmmt.server_lines(ok) == ok and llmmt.server_lines(None) == []


def test_the_first_server_line_that_answers_serves():
    """Lao names MiLMMT then Gemma: MiLMMT while it answers; Gemma while it doesn't (a pod that runs Gemma
    only); the next translator when neither does. The side that names servers decides, as with one line."""
    dead, up = _dead_port(), serve()
    mi, g4 = f"milmmt http://127.0.0.1:{up}/v1 mi", f"chat http://127.0.0.1:{up}/v1 g4"
    table = {"lo": {"translator": ["llmmt", "madlad"], "llmmt": [mi, g4]},
             "es": {"translator": ["llmmt", "hymt"], "llmmt": g4}}
    e = llmmt.LlmMT(Context(table=table))
    e.load()
    assert e.server_for("en", "lo")[2] == "mi" and e.server_for("lo", "es")[2] == "mi"
    assert e.server_for("es", "lo")[2] == "g4"           # the source's own line, as with one Lao line
    assert len(e._servers) == 2
    table["lo"]["llmmt"] = [f"milmmt http://127.0.0.1:{dead}/v1 mi", g4]
    e = llmmt.LlmMT(Context(table=table))
    e.load()
    for src, tgt in (("en", "lo"), ("lo", "en"), ("lo", "es")):
        assert e.supports_pair(src, tgt) and e.server_for(src, tgt)[2] == "g4", (src, tgt)
    SEEN.clear()
    assert e.translate(["Hello."], "en", ["lo"]) == {"lo": "[Hello.]"} and {p for p, _, _ in SEEN} == {up}
    table["lo"]["llmmt"] = [f"milmmt http://127.0.0.1:{dead}/v1 mi", f"chat http://127.0.0.1:{dead}/v1 g4"]
    e = llmmt.LlmMT(Context(table=table))
    e.load()
    assert not e.supports_pair("en", "lo") and e.server_for("en", "lo")[2] == "mi"


def test_a_server_that_stops_answering_hands_the_call_to_the_next_line():
    """A call that cannot connect marks its server down and goes to the next server line at once."""
    dead, up = _dead_port(), serve()
    table = {"lo": {"translator": ["llmmt", "madlad"],
                    "llmmt": [f"milmmt http://127.0.0.1:{dead}/v1 mi", f"chat http://127.0.0.1:{up}/v1 g4"]}}
    e = llmmt.LlmMT(Context(table=table))
    e.load()
    first = e.servers_for("en", "lo")[0]
    e._up[first] = True                                  # it answered the last health check, then went away
    SEEN.clear()
    assert e.translate(["Hello."], "en", ["lo"]) == {"lo": "[Hello.]"}
    assert {p for p, _, _ in SEEN} == {up} and e._up[first] is False
    assert e.server_for("en", "lo")[2] == "g4"


GEMMA = "google/gemma-4-31B-it-qat-w4a16-ct"       # the id both builds answer to


def khmer(ids):
    line = f"chat http://127.0.0.1:{serve(ids)}/v1 {GEMMA}"
    ctx = Context(table={"km": {"translator": ["llmmt", "hymt"], "llmmt": line, "llmmt_weights": "fp8"},
                         "es": {"translator": ["llmmt", "hymt"], "llmmt": line}})
    e = llmmt.LlmMT(ctx)
    e.load()
    return e


def test_an_agree_call_that_finds_the_server_gone_takes_it_out_at_once():
    """So the next turn of a room asks nobody, instead of failing until the next look (pipeline.agree_turn)."""
    e, a, _ = engine()
    e.ctx.table["es"] = {"llmmt": f"chat http://127.0.0.1:{_dead_port()}/v1 g4"}
    e.ctx.table["fr"] = {"llmmt": f"chat http://127.0.0.1:{a}/v1 g4"}
    for lang in ("es", "fr"):
        e._up[e.server_for("en", lang)] = True      # as the last look found it
    for lang, text in (("es", "x\n\nHello."), ("fr", "x\n\nFAIL")):
        assert e.supports_pair("en", lang)
        try:
            e.ask("en", lang, text)
        except Exception:
            pass
        else:
            raise AssertionError("the call should have failed")
    assert not e.supports_pair("en", "es")
    assert e.supports_pair("en", "fr")          # it answered, if with an error


def test_khmer_goes_to_gemma_only_with_its_8_bit_weights(monkeypatch):
    """By what the server says it serves, not by the id the line names; and only INTO Khmer."""
    fp8 = khmer([GEMMA, "RedHatAI/gemma-4-31B-it-FP8-dynamic"])
    assert fp8.supports_pair("en", "km") and fp8.supports_pair("es", "km")
    assert fp8.translate(["Hello."], "en", ["km", "es"]) == {"km": "[Hello.]", "es": "[Hello.]"}
    for ids in ([GEMMA], None):                     # the 4-bit build; a server that does not say
        e = khmer(ids)
        assert not e.supports_pair("en", "km") and not e.supports_pair("es", "km")
        assert e.supports_pair("en", "es") and e.supports_pair("km", "en") and e.supports_pair("km", "es")
    assert fp8.status() == [{"model": GEMMA, "up": True,
                             "serves": [GEMMA.lower(), "redhatai/gemma-4-31b-it-fp8-dynamic"]}]
    monkeypatch.setenv("LLMMT_HEALTH", "0")         # nobody asked the server: not known, so not used
    assert not khmer(["x-fp8"]).supports_pair("en", "km")


def test_the_weights_are_looked_at_again_at_every_check():
    srv = Server(("127.0.0.1", 0), Fake)
    srv.ids = [GEMMA]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    e = llmmt.LlmMT(Context(table={"km": {"llmmt": f"chat http://127.0.0.1:{srv.server_port}/v1 {GEMMA}",
                                          "llmmt_weights": "fp8"}}))
    e.load()
    assert not e.supports_pair("en", "km")
    srv.ids = [GEMMA, "RedHatAI/gemma-4-31B-it-FP8-dynamic"]
    e.check_servers()
    assert e.supports_pair("en", "km")


def test_status_says_which_translator_serves_what(srv, tmp_path, monkeypatch):
    from types import SimpleNamespace as NS
    from test_engines import direction_set
    es = direction_set(up={"es"})
    es.engines["translator"]["llmmt"].status = lambda: [{"model": "g", "up": True, "serves": []}]
    pipe = NS(langs=["en", "es", "km"], srcs=["en", "ja", "km"], engines=es, voice_sets={"nonprofit": es, "commercial": es})
    (tmp_path / "s").write_text("serving w4\n")
    monkeypatch.setenv("STACK_LLMMT_STATE", str(tmp_path / "s"))
    got = srv.status_report(pipe)
    assert got["into"]["commercial"] == {"es": "llmmt", "km": "hymt"} and got["gemma"] == "serving w4"
    assert got["from"]["nonprofit"] == {"ja": "hymt", "km": "hymt"}
    assert got["translators"] == {"madlad": True, "hymt": True, "llmmt": True}
    assert got["llm_servers"] == [{"model": "g", "up": True, "serves": []}]


def test_without_hymt_gemma_takes_its_directions_and_madlad_is_behind_it(monkeypatch):
    """HYMT=0 (scripts/start-llmmt.sh, with Gemma at 8 bits)."""
    with_, _ = c.load()
    monkeypatch.setenv("HYMT", "0")
    table, _ = c.load()
    for lang, e in table.items():
        before = with_[lang]
        for key in c.TRANSLATOR_KEYS:
            got, was = c.translator_choices(e, key), c.translator_choices(before, key) or (["hymt"] if key == "translator" else [])
            assert "hymt" not in got
            assert got == (["llmmt", "madlad"] if "hymt" in was else was), (lang, key)
    for ed in ("nonprofit", "commercial"):           # still a valid table, with Gemma in both directions
        t = c.apply_edition(table, ed, {})[0]
        for lang in ("es", "fr", "pt", "de", "uk", "km"):
            assert t[lang]["translator"] == t[lang]["translator_to_en"] == ["llmmt", "madlad"], (ed, lang)


def _waiting(srv, tmp_path, monkeypatch, state, limit="600", hymt="0"):
    from types import SimpleNamespace as NS
    up = {"up": False}
    llm = NS(status=lambda: [{"model": GEMMA, **up}, {"model": "xiaomi-research/MiLMMT", "up": True}])
    f = tmp_path / "state"
    if state:
        f.write_text(state + "\n")
    monkeypatch.setenv("STACK_LLMMT_STATE", str(f))
    monkeypatch.setenv("HYMT", hymt)
    monkeypatch.setenv("STACK_GEMMA_WAIT_S", limit)
    return srv.GemmaWait(NS(voice_sets={"nonprofit": NS(get=lambda kind, name: llm)})), up, f


def test_health_waits_for_gemma_without_hymt(srv, tmp_path, monkeypatch):
    for state in ("starting", "retrying", "serving fp8"):       # serving: our own check has not seen it yet
        w, up, f = _waiting(srv, tmp_path, monkeypatch, state)
        w.look()
        body = json.loads(w.body())
        assert not w.ready and body["status"] == "starting" and "refused" not in str(body)
        up["up"] = True
        w.look()
        assert w.ready
        up["up"] = False
        f.write_text("retrying\n")
        w.look()
        assert w.ready                                          # once ready, always


def test_health_does_not_wait_for_a_gemma_that_will_not_come(srv, tmp_path, monkeypatch):
    w, _, f = _waiting(srv, tmp_path, monkeypatch, "retrying")
    f.write_text("failed\n")                                    # the fourth try failed
    w.look()
    assert w.ready
    for state in ("failed", "off", "no room", ""):
        assert _waiting(srv, tmp_path / ("x" if not state else "."), monkeypatch, state)[0].ready, state
    assert _waiting(srv, tmp_path, monkeypatch, "starting", hymt="1")[0].ready
    assert _waiting(srv, tmp_path, monkeypatch, "starting", hymt="auto")[0].ready
    assert _waiting(srv, tmp_path, monkeypatch, "starting", limit="0")[0].ready     # the limit


# ------------------------------------------------- Latin letters in Khmer and Lao

KM, KM2 = "នាងជាគ្រូបង្រៀនថ្មី", "នាងជាគ្រូបង្រៀន"


def asked(tgt, text, *answers, src="en"):
    """(the translation, how many questions it took) when the server gives these answers."""
    e, a, _ = engine()
    e.ctx.table["km"] = {"llmmt": f"chat http://127.0.0.1:{a}/v1 g4"}
    SEEN.clear()
    SCRIPT[:] = answers
    try:
        return e.translate([text], src, [tgt])[tgt], len(SEEN)
    finally:
        SCRIPT.clear()


def test_latin_letters_in_khmer_are_asked_about_once():
    assert asked("km", "She is a new teacher.", KM + "professorថ្មី", KM) == (KM, 2)
    first, second = (b["messages"][0]["content"] for _, _, b in SEEN)
    assert "Latin" not in first and "Write every word in Khmer letters" in second
    assert second.endswith("\n\nShe is a new teacher.")
    assert asked("km", "She is a new teacher.", KM) == (KM, 1)


def test_names_and_acronyms_of_the_source_stay():
    for word in ("NASA", "Maria", "iPhone"):
        assert asked("km", f"{word} is here.", f"{KM} {word}", "unused") == (f"{KM} {word}", 1)
    assert asked("km", "Maria est là.", KM + " Maria", "unused", src="fr") == (KM + " Maria", 1)


def test_the_better_answer_is_kept():
    for second in (KM + " professora", "", "ខ", KM * 4):     # no better; nothing; cut short; ran on
        assert asked("km", "She is a new teacher.", KM + " professor", second) == (KM + " professor", 2)
    assert asked("km", "She is a new teacher.", KM + " professor nova", KM + " nova") == (KM + " nova", 2)


def test_the_second_question_is_short(monkeypatch, capsys):
    monkeypatch.setattr(llmmt, "LATIN_RETRY_S", 0.1)
    t0 = time.monotonic()
    assert asked("km", "She is a new teacher.", KM + " professor", 1.0) == (KM + " professor", 2)
    assert time.monotonic() - t0 < 0.8
    out = capsys.readouterr().out
    assert "kept the first" in out and "professor" not in out and "not answering" not in out    # the server stays up
    monkeypatch.setattr(llmmt, "LATIN_RETRY_S", 0)
    assert asked("km", "She is a new teacher.", KM + " professor")[1] == 1


def test_other_languages_and_milmmt_are_not_asked_again():
    assert asked("ht", "She is a new teacher.", "Li se yon pwofesè") == ("Li se yon pwofesè", 1)
    assert asked("lo", "She is a new teacher.", "ນາງ professor") == ("ນາງ professor", 1)          # engine(): MiLMMT


# ------------------------------------------------- answers that are not translations

def test_what_is_written_around_a_translation_is_cut():
    from engines.common import only_translation as cut
    for extra in ("\n\n***\n\n*(Note: it is polite.)*", " (Note: it is polite.)", "\n\nNote: it is polite.", "\n**Note:** polite",
                  " *(Nota: es formal.)*", "\n\nRemarque : c'est poli.", "\n---\nAnything", "\n\n# Notes", " Translator's note: x",
                  "\n* *Hola* is informal"):
        assert cut("Buenos días a todos." + extra, "Good morning, all.") == "Buenos días a todos.", extra
    assert cut("早上好。（注：正式）", "Good morning.") == "早上好。" and cut("***\n(Note: none.)", "Hi.") == ""
    # what a speaker says stays
    for text in ("Take note of the time.", "She sang one note: a high C.", "It is 5 - 3 = 2.", "They evolve at ****** and **** here.", "He came (not by car).", "A well-known (and noted) man.",
                 "Notable people came.", "Il a noté: rien.", "Nothing is missing.", "The notary (Mr. Brown) came."):
        assert cut(text, "x") == text, text
    # in front of it
    for opening in ("The text provided is in Arabic, not Haitian Creole. Translated into English, it reads: ",
                    "Here is the translation:\n\n", "Translation: ", "**English translation:** ", "Translated into English: ",
                    "This sentence appears to be in Spanish, not French. It means: ", "The given text is incomplete. It reads: "):
        assert cut(opening + "The bus leaves at nine.", "x") == "The bus leaves at nine.", opening
        assert cut(opening + '"The bus leaves at nine."', "x") == "The bus leaves at nine.", opening
    for only in ("The text provided is in Arabic, not Haitian Creole.", "I'm sorry, but I can't translate this.",
                 "I cannot provide a translation.", "The provided text is empty.",
                 "The provided text is not in Persian; it appears to be a mix of characters. Please provide the correct text."):
        assert cut(only, "x") == "", only
    for text in ("The text is short: read it.", "This sentence is long.", "I'm sorry that you could not come.", "Here is the book: take it.",
                 "I can't come today.", "The translation was good.", "He translated into the night.", "The source of the river is in Peru."):
        assert cut(text, "x") == text, text
    assert cut("Nota: traigan agua.", "Note: bring water.") == "Nota: traigan agua."


def test_an_answer_that_is_no_translation_goes_to_the_next_translator(capsys):
    assert asked("ht", "Hello.", "Bonjou.\n\n(Note: a greeting.)") == ("Bonjou.", 1)
    e, a, _ = engine()
    for bad in ("***\n(Note: nothing to translate.)", "I am sorry, but I can not translate this text. " * 5):
        SCRIPT[:] = [bad]
        assert e.translate(["Hello."], "en", ["ht"]) == {}            # the manager has MADLAD translate it
        assert "not a translation, not used" in capsys.readouterr().out
    SCRIPT.clear()
