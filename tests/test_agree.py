"""Simultaneous mode's agree policy (server/agree.py, and room_flush in server/rooms.py): what is spoken from
successive translations of the turn so far, the pending cap, the end of the turn, and a room that mixes agree and
clause-rule listeners. Gemma is a stand-in; no GPU, no server.

    python -m pytest tests/test_agree.py
"""
import asyncio
import time

import pytest

import agree


@pytest.fixture(autouse=True)
def word_by_word(monkeypatch):
    """Most of these tests follow single words; how many are spoken at a time has tests of its own."""
    monkeypatch.setattr(agree, "AGREE_MIN_WORDS", 1)


def scripted(*answers):
    """ask() that returns these translations in turn, and records the prompts."""
    it, seen = iter(answers), []

    def ask(prompt):
        seen.append(prompt)
        a = next(it)
        if isinstance(a, Exception):
            raise a
        return a
    ask.seen = seen
    return ask


def test_eligible_directions():
    assert agree.eligible("en", "es") and agree.eligible("en", "fr")
    assert not agree.eligible("fr", "en") and not agree.eligible("es", "en")     # unless LITHOS_AGREE_TO_EN names them
    assert not agree.eligible("en", "ja")          # verb-final: whole clauses
    assert not agree.eligible("en", "de")          # verb-late: 6.6 points below whole utterances live
    assert not agree.eligible("hi", "en")          # broke down into English (two prefixes agree on a guessed verb)
    assert not agree.eligible("es", "fr")          # neither side English


def test_speaks_only_what_two_translations_agree_on():
    ask = scripted("Hola a", "Hola a todos y", "Hola a todos y bienvenidos al", "unused")
    t = agree.AgreeTurn(ask, "English", "Spanish")
    assert t.step("Hello every".split()) == ""                 # nothing to agree with yet
    assert t.step("Hello everyone and".split()) == "Hola a"
    assert t.step("Hello everyone and".split()) == ""          # no new words: no call
    assert len(ask.seen) == 2
    assert t.step("Hello everyone and welcome to".split()) == "todos y"
    assert t.spoken == "Hola a todos y".split()


def test_a_rewritten_start_waits():
    ask = scripted("El perro", "El perro", "La perra corre", "La perra corre rápido")
    t = agree.AgreeTurn(ask, "English", "Spanish")
    t.step(["The"])
    assert t.step("The dog".split()) == "El perro"
    assert t.step("The dog runs".split()) == ""                 # contradicts what was spoken: never re-said
    assert t.step("The dog runs fast".split()) == ""
    assert t.spoken == ["El", "perro"]


def test_pending_cap_speaks_the_latest_translation():
    words = [f"w{i}" for i in range(agree.AGREE_MAX_PENDING + 2)]
    ask = scripted("a b", "c d", "x y z")
    t = agree.AgreeTurn(ask, "English", "Spanish")
    t.step(words[:1])
    t.step(words[:2])                                         # "a b" vs "c d": nothing agreed
    assert t.step(words) == "x y z"                           # over the cap: the latest translation, whole


def test_finish_completes_or_translates_whole():
    ask = scripted("Hola", "Hola a", '"todos."')
    t = agree.AgreeTurn(ask, "English", "Spanish")
    t.step(["Hello"]); t.step("Hello every".split())
    assert t.spoken == ["Hola"]
    assert t.finish("Hello everyone.", lambda s: "WHOLE") == "todos."   # quotes stripped
    assert 'Already spoken in Spanish for it: "Hola"' in ask.seen[-1]
    fresh = agree.AgreeTurn(scripted(), "English", "Spanish")
    assert fresh.finish("Hi.", lambda s: "Hola.") == "Hola."    # nothing spoken: the utterance translation


def test_a_failed_call_ends_agree_for_the_turn():
    ask = scripted(RuntimeError("down"))
    t = agree.AgreeTurn(ask, "English", "Spanish")
    assert t.step(["Hello"]) == "" and t.failed
    assert t.step("Hello there".split()) == ""                # no more calls this turn
    assert len(ask.seen) == 1
    assert t.finish("Hello there.", lambda s: "Hola.") == "Hola."


@pytest.mark.parametrize("answers, steps, want", [
    # the latest translation goes on from what was spoken: its rest, then the words it had not seen
    (("Hola", "Hola a todos"), ("Hello", "Hello everyone"), "a todos <and welcome.>"),
    (("Hola", "Hola a todos", OSError("down")), ("Hello", "Hello everyone", "Hello everyone and"),
     "a todos <and welcome.>"),
    # it rewrote what was spoken: the words since then
    (("Hola", "Hola", "Buenas a todos"), ("Hello", "Hello every", "Hello everyone and"), "<and welcome.>"),
])
def test_a_failed_finish_still_says_the_rest(answers, steps, want):
    t = agree.AgreeTurn(scripted(*answers, OSError("down")), "English", "Spanish")
    for s in steps:
        t.step(s.split())
    assert t.spoken == ["Hola"]
    assert t.finish("Hello everyone and welcome.", lambda s: f"<{s}>") == want
    assert " ".join(t.spoken) == f"Hola {want}"


def test_call_cap():
    ask = scripted(*["Hola"] * 50)
    t = agree.AgreeTurn(ask, "English", "Spanish")
    for n in range(1, 30):
        t.step(["w"] * n)
    assert len(ask.seen) == agree.AGREE_MAX_CALLS


def test_context_head_goes_first():
    ask = scripted("Hola")
    agree.AgreeTurn(ask, "English", "Spanish", head="CONTEXT\n").step(["Hello"])
    assert ask.seen[0].startswith("CONTEXT\n") and "Prefix: Hello" in ask.seen[0]


# ------------------------------------------------------------------ the room

class FakePipe:
    """es agrees (a scripted Gemma), ja keeps the clause rule (translate_batch tags the text)."""

    def __init__(self, gemma):
        self.gemma, self.batches, self.editions = gemma, [], set()

    def agree_turn(self, src, lang, context=None, edition=None):
        self.editions.add(edition)
        return agree.AgreeTurn(self.gemma, "English", "Spanish") if lang == "es" else None

    def translate_batch(self, text, langs, src=None, context=None, edition=None):
        self.editions.add(edition)
        self.batches.append((text, tuple(langs)))
        return [f"[{lg}] {text}" for lg in langs]


def test_room_mixes_agree_and_clause_members(srv, monkeypatch):
    said = []

    async def fake_speak(pipe, room, lg, w, tr, piece=False):
        said.append((lg, tr))
    # On rooms.py, where room_agree_flush and room_clause_flush look it up (srv.room_speak is a re-export).
    monkeypatch.setattr(srv.rooms, "room_speak", fake_speak)
    room = srv.Room("commercial")
    room.policy, room.turn_src = "agree", "en"
    room.members = {"ws-es": "es", "ws-ja": "ja", "ws-en": "en"}
    pipe = FakePipe(scripted("Hola a", "Hola a todos", "y bienvenidos."))

    async def turn():
        for words, final in (("Hello every", False), ("Hello everyone and", False), ("Hello everyone and welcome.", True)):
            await srv.room_flush(pipe, room, words.split(), final)
            await room.drain()
    asyncio.run(turn())
    es = [tr for lg, tr in said if lg == "es"]
    ja = [tr for lg, tr in said if lg == "ja"]
    assert es == ["Hola a", "y bienvenidos."], es
    assert ja == ["[ja] Hello everyone and welcome."], ja        # the clause rule, alone
    assert all(lg != "en" for lg, _ in said)                      # the speaker's own language: the relay, not this
    assert all(langs == ("ja",) for _, langs in pipe.batches)
    assert pipe.editions == {"commercial"}                        # translated in the room's edition


def test_policy_default_is_clause(srv):
    assert srv.Room().policy == "clause" and srv.STREAM_POLICY == "clause"



# ------------------------------------------------- the languages that cannot agree

def words_of(srv, turns, rest, policy="agree", monkeypatch=None):
    """What ja, which never agrees, is given to translate as each of these passes (words, final) commits."""
    monkeypatch.setattr(srv.rooms, "STREAM_REST", rest)
    pipe = FakePipe(scripted())

    async def run():
        room = srv.Room()
        room.policy, room.turn_src, room.members = policy, "en", {"ws-ja": "ja"}
        for words, final in turns:
            await srv.room_flush(pipe, room, words.split(), final)
            await room.drain()
        room.close_lanes()
    asyncio.run(run())
    return [text for text, _ in pipe.batches]


LONG = "We met with Dr. Smith in the morning, and then we all went home again to rest."


def test_sentence_rest_waits_for_the_sentence(srv, monkeypatch):
    n = LONG.split()
    passes = [(" ".join(n[:i]), False) for i in range(1, len(n) + 1)] + [(LONG + " It", False), (LONG + " It rained.", True)]
    assert words_of(srv, passes, "sentence", monkeypatch=monkeypatch) == [LONG, "It rained."]
    assert words_of(srv, passes, "clause", monkeypatch=monkeypatch)[0] != LONG
    # a room on the clause rule is not changed by it
    assert words_of(srv, passes, "sentence", "clause", monkeypatch) == words_of(srv, passes, "clause", "clause", monkeypatch)


def test_sentence_end_of_the_committed_words(srv):
    end = lambda text: srv.rooms.sentence_end(text.split())  # noqa: E731
    assert end("It is late. We") == 3 and end("It is late.") == 0          # the last word's full stop may go again
    assert end("He said \"go.\" Then") == 3 and end("Ask Dr. Lee now") == 0
    assert end("यह ठीक है। और") == 3 and end("no end, here yet") == 0


@pytest.mark.parametrize("rest", ["clause", "sentence"])
@pytest.mark.parametrize("policy", ["clause", "agree"])
def test_the_end_of_the_turn_leaves_no_words_behind(srv, monkeypatch, rest, policy):
    """The last pass may bring a sentence's end and words after it; both are said."""
    said = words_of(srv, [("It was late.", False), ("It was late. We went home and", True)], rest, policy, monkeypatch)
    assert " ".join(said) == "It was late. We went home and"


def test_rest_and_context_defaults(srv, monkeypatch):
    import handlers
    assert srv.STREAM_REST == "clause" and srv.CONTEXT_DEFAULT is False

    def context(**q):
        return handlers.parse_request({"lang": ["es"], **{k: [v] for k, v in q.items()}}, None)["context"]
    assert not context() and context(context="1")
    monkeypatch.setattr(handlers, "CONTEXT_DEFAULT", True)
    assert context() and context(context="1") and not context(context="0")


# --------------------------------------------------------------- agree and the lanes

class Echo:
    """es agrees with a Gemma that takes `slow` s a call and translates word by word (w1 -> W1), so what must be said
    is known exactly; ht and km do not agree, and km takes `km` s a piece."""

    def __init__(self, slow=0.0, km=0.0):
        self.slow, self.km, self.log, self.up, self.asked = slow, km, [], True, 0

    def ask(self, prompt):
        self.asked += 1
        time.sleep(self.slow)
        if not self.up:
            raise OSError("down")
        if "Prefix: " in prompt:
            return prompt.rsplit("Prefix: ", 1)[1].upper()
        source = prompt.split('this English text: "')[1].split('"\n')[0].upper().split()
        return " ".join(source[len(prompt.split('for it: "')[1].split('"\n')[0].split()):])

    def agree_turn(self, src, lang, context=None, edition=None):
        return agree.AgreeTurn(self.ask, "English", "Spanish") if lang == "es" and self.up else None

    def translate_batch(self, text, langs, src=None, context=None, edition=None, **kw):
        if langs == ["km"]:
            time.sleep(self.km)
        return [text.upper()]


def play(srv, monkeypatch, pipe, langs, turns, gap=0.002, before_turn=None):
    """Speak the turns a word at a time. {lang: [(what was said, at)]}"""
    said = {lg: [] for lg in langs}

    async def speak(p, room, lg, w, tr, end=" ", piece=False):
        said[lg].append((tr, time.monotonic()))
    monkeypatch.setattr(srv.rooms, "room_speak", speak)

    async def run():
        room = srv.Room()
        room.policy, room.members = "agree", {f"ws-{lg}": lg for lg in langs}
        for i, turn in enumerate(turns):
            if before_turn:
                before_turn(i)
            words = turn.split()
            room.turn_src, room.spoken_words, room.agree = "en", [], {}
            for n in range(1, len(words) + 1):
                await srv.room_flush(pipe, room, words[:n], n == len(words))
                await asyncio.sleep(gap)
        await room.drain()
        room.close_lanes()
    asyncio.run(run())
    return said


def turns_of(n, k=9):
    return [" ".join(f"t{i}w{j}{'.' if j in (4, k) else ''}" for j in range(1, k + 1)) for i in range(n)]


def text(said, lang):
    return " ".join(t for t, _ in said[lang])


def test_agree_sentence_and_a_slow_language_in_one_room(srv, monkeypatch):
    monkeypatch.setattr(srv.rooms, "STREAM_REST", "sentence")
    pipe, turns = Echo(km=0.25), turns_of(3)
    said = play(srv, monkeypatch, pipe, ["es", "ht", "km"], turns, gap=0.01)
    want = " ".join(turns).upper()
    for lg in ("es", "ht", "km"):
        assert text(said, lg) == want, lg                      # every word once, in order
    assert [t for t, _ in said["ht"]][:2] == ["T0W1 T0W2 T0W3 T0W4.", "T0W5 T0W6 T0W7 T0W8 T0W9."]    # sentences
    assert said["es"][0][1] < said["ht"][0][1]                 # es did not wait for the sentence
    assert max(said["es"][-1][1], said["ht"][-1][1]) < said["km"][-1][1]      # nor either of them for Khmer


@pytest.mark.parametrize("slow", [0.003, 0.02, 0.06])
def test_a_late_agree_lane_says_every_word_once(srv, monkeypatch, slow):
    turns = turns_of(8)
    said = play(srv, monkeypatch, Echo(slow=slow), ["es"], turns)
    assert text(said, "es") == " ".join(turns).upper()


def test_past_the_limit_agree_drops_whole_turns_only(srv, monkeypatch, capsys):
    """So far behind that something must go: a turn whose start was spoken is still finished, and a dropped one is
    dropped whole."""
    import lanes
    monkeypatch.setattr(lanes, "MAX_PENDING_CLAUSES", 2)
    pipe, turns = Echo(), turns_of(8, 6)
    # quick for the first turn's first half, then stuck
    real = pipe.ask
    monkeypatch.setattr(pipe, "ask", lambda p: (time.sleep(0.15 if pipe.asked >= 3 else 0), real(p))[1])
    said = play(srv, monkeypatch, pipe, ["es"], turns, gap=0.004)
    got = text(said, "es").split()
    whole = [t.upper().split() for t in turns]
    kept = [t for t in whole if t[0] in got]
    assert got == [w for t in kept for w in t] and kept[0] == whole[0] and kept[-1] == whole[-1] and len(kept) < 8
    assert "es behind, dropped 6 words" in capsys.readouterr().out


def test_the_end_of_a_turn_under_way_is_never_the_one_dropped(srv, monkeypatch):
    import lanes
    monkeypatch.setattr(lanes, "MAX_PENDING_CLAUSES", 2)

    async def run():
        room = srv.Room()
        lane = lanes.Lane(Echo(), room, "es")
        for t in lane._tasks:
            t.cancel()
        states = [{"n": n} for n in range(5)]
        lane.put(lanes.Piece("en", "a", [], words=["a"], turn=states[0]))
        lane._next()                     # taken, and its translation not begun yet
        for s in states:
            lane.put(lanes.Piece("en", "a b", [], words=["a", "b"], final=True, turn=s))
        return [p.turn["n"] for p in lane.waiting]
    assert asyncio.run(run()) == [0, 4]


@pytest.mark.parametrize("rest", ["clause", "sentence"])
def test_without_gemma_the_room_uses_the_rest_rule_and_makes_no_calls(srv, monkeypatch, rest):
    monkeypatch.setattr(srv.rooms, "STREAM_REST", rest)
    pipe, turns = Echo(), [LONG + " It rained.", *turns_of(2)]
    pipe.up = False
    said = play(srv, monkeypatch, pipe, ["es"], turns, gap=0.01)
    assert pipe.asked == 0 and text(said, "es") == " ".join(turns).upper()
    assert (said["es"][0][0] == LONG.upper()) == (rest == "sentence")


def test_gemma_stopping_in_mid_turn_costs_no_words(srv, monkeypatch):
    pipe, turns = Echo(), turns_of(3)
    real = pipe.ask

    def ask(prompt):
        pipe.up = pipe.up and pipe.asked < 5
        return real(prompt)
    monkeypatch.setattr(pipe, "ask", ask)
    said = play(srv, monkeypatch, pipe, ["es"], turns, gap=0.01)
    assert text(said, "es") == " ".join(turns).upper() and pipe.asked <= 7       # none in the turns after


# ------------------------------------------------------------ how much is spoken at a time

def spoken_pieces(answers, finish=None, lang="Spanish", each=1, minimum=4):
    agree.AGREE_MIN_WORDS = minimum                # put back by word_by_word
    t = agree.AgreeTurn(scripted(*answers, *([finish] if finish is not None else [])), "English", lang)
    out = [t.step(["w"] * each * (n + 1)) for n in range(len(answers))]
    return t, out


def test_a_few_words_wait_for_more():
    t, out = spoken_pieces(["cuando", "cuando viven", "cuando viven juntos", "cuando viven juntos aprenden mucho",
                            "cuando viven juntos aprenden mucho más"])
    assert out == ["", "", "", "", "cuando viven juntos aprenden mucho"]
    assert " ".join(t.spoken) == out[-1]


def test_a_sentences_end_does_not_wait():
    assert spoken_pieces(["Muy bien. Vamos", "Muy bien. Vamos ahora"])[1] == ["", "Muy bien."]
    assert spoken_pieces(["El Dr. Pérez", "El Dr. Pérez"])[1] == ["", ""]            # an abbreviation is not one


@pytest.mark.parametrize("lang, text, cut", [
    ("Spanish", "todos nosotros vamos juntos a la", 4), ("French", "nous allons tous ensemble dans les", 4),
    ("Portuguese", "nós todos vamos juntos para a", 4), ("Italian", "noi andiamo tutti insieme con gli", 4),
    ("Romanian", "noi mergem toți împreună la", 4), ("Spanish", "vamos juntos a la", 0), ("Russian", "мы все идём и", 4)])
def test_a_piece_does_not_end_on_a_word_that_leans_on_the_next(lang, text, cut):
    assert spoken_pieces([text, text], lang=lang)[1] == ["", " ".join(text.split()[:cut])]


def test_the_cap_speaks_few_words_too():
    n = agree.AGREE_MAX_PENDING
    _, out = spoken_pieces(["Hola", "Hola", "Hola a"], each=(n + 3) // 3)
    assert out == ["", "", "Hola"]                 # forced; the "a" still waits for its noun
    _, out = spoken_pieces(["de", "de la"], each=n)
    assert out == ["", "de la"]                    # nothing else there is to say


def test_chinese_has_no_spaces_to_count():
    assert spoken_pieces(["我们今天一起学习新的东西", "我们今天一起学习新的东西"], lang="Chinese")[1][1]
    assert not spoken_pieces(["我们", "我们"], lang="Chinese")[1][1]


def test_what_waits_is_said_at_the_end():
    t, out = spoken_pieces(["uno dos tres cuatro", "uno dos tres cuatro cinco", "uno dos tres cuatro cinco seis"],
                           "cinco seis siete.")
    assert out == ["", "uno dos tres cuatro", ""]                # "cinco" is agreed, and waits
    assert t.finish("...", None) == "cinco seis siete."
    t, out = spoken_pieces(["uno dos", "uno dos tres"])
    assert out == ["", ""] and t.finish("one two three", lambda s: "uno dos tres") == "uno dos tres"
    # ...also when the last call fails
    t, out = spoken_pieces(["uno dos tres cuatro", "uno dos tres cuatro cinco", "uno dos tres cuatro cinco seis"],
                           OSError("down"))
    assert t.finish("w w w x", lambda s: f"<{s}>") == "cinco seis <x>"


@pytest.mark.parametrize("minimum", [2, 4, 7])
@pytest.mark.parametrize("slow", [0, 0.01, 0.05])
def test_every_word_once_however_many_at_a_time(srv, monkeypatch, minimum, slow):
    monkeypatch.setattr(agree, "AGREE_MIN_WORDS", minimum)
    turns = turns_of(4, 14)
    said = play(srv, monkeypatch, Echo(slow=slow), ["es"], turns)
    assert text(said, "es") == " ".join(turns).upper()


def test_the_sources_into_english_are_a_setting():
    import os
    import subprocess
    import sys
    code = "import agree; print(sorted(agree.AGREE_SOURCES_TO_EN), agree.eligible('es', 'en'))"
    out = subprocess.run([sys.executable, "-c", code], env={**os.environ, "LITHOS_AGREE_TO_EN": "es, fr",
                         "PYTHONPATH": os.path.dirname(agree.__file__)}, capture_output=True, text=True, check=True).stdout
    assert out.strip() == "['es', 'fr'] True"


# ------------------------------------------------------- what is not a translation is not spoken

NOTE = ("***\n\n*(Note: The Spanish text provided (\"El puente nuevo\") is already fully covered by the English already "
        "spoken (\"The new bridge\"). Therefore, nothing is missing from the translation of the sentence.)*")


def finished(answer, sentence="uno dos tres cuatro", whole=lambda s: f"<{s}>", heard="uno dos tres cuatro"):
    """What is said at the end of a turn whose four words were all spoken, when Gemma gives this answer."""
    n = len(heard.split())
    t = agree.AgreeTurn(scripted("one two three four", "one two three four", answer), "Spanish", "English")
    t.step(heard.split()[:n - 1])
    assert t.step(heard.split()) == "one two three four"
    out = t.finish(sentence, whole)
    assert " ".join(t.spoken) == ("one two three four " + out).strip()
    return out


@pytest.mark.parametrize("answer", ["[NONE]", "NONE", "[none]".upper() + ".", "", NOTE, "\n\n" + NOTE, "(Nothing is missing.)", "Nothing is missing. " * 9])
def test_the_end_says_nothing_when_nothing_is_missing(answer):
    assert finished(answer) == ""
    assert finished(answer, sentence="uno dos tres") == ""            # the last pass heard fewer words than were said


def test_the_end_without_its_note():
    for note in ("\n\n" + NOTE, " (Note: this completes it.)", "\nNote: this completes it.", "\n\n---\nDone", " [NONE]"):
        assert finished("five six." + note, "uno dos tres cuatro cinco seis") == "five six.", note
    assert finished("one two three four five six.", "uno dos tres cuatro cinco seis") == "five six."    # began again


def test_an_end_that_is_no_translation_gives_way_to_a_plain_one():
    long = "The text that was provided has been translated already and so there is nothing else for me to add here at all."
    sentence = "uno dos tres cuatro cinco seis"
    assert finished(long, sentence) == "<cinco seis>"
    more = sentence + " siete ocho nueve"
    for nothing in ("", "[NONE]", NOTE):                       # said to be complete, with five words to go
        assert finished(nothing, more) == "<cinco seis siete ocho nueve>"


def test_a_note_in_a_step_is_not_spoken():
    answer = "Vamos todos juntos hoy\n\n(Nota: la frase está incompleta.)"
    assert spoken_pieces([answer, answer])[1] == ["", "Vamos todos juntos hoy"]
    assert spoken_pieces(["palabra " * 40] * 3)[1] == ["", "", ""]           # 40 words for three
