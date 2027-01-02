"""The server keeps none of the audio or text it handles (docs/user-guide.md,
"What the server keeps"): nothing recognisable reaches stdout, stderr or a file.

Two checks, no GPU and no models:

- a run: marked speech, a marked room name and a marked gathering name go
  through the real connection, room and engine code with fake models behind it,
  once working and once each with the recognisers and with the translators and
  voices failing with the text in their errors, as libraries do. It runs in a process of its own, whose output and every file it
  opens for writing are looked at (child(), below);
- a reading of the source: no print or log call in server/ or services/ is
  given a text or an exception's message.

    python -m pytest tests/test_keeps_nothing.py
"""
import ast
import glob
import json
import os
import subprocess
import sys

import pytest

from support import ROOT

# Words no code or configuration contains. The recogniser "hears" SPEECH; the translator adds OUT.
SPEECH = "The quokka borrowed seventeen marmalade lanterns."
OUT = "zorblatt"
ROOM = "gathering-of-the-plover-society"
GATHERING = "Plover Society winter meeting"
PACK = "Setting: the plover society's pack of secrets."
SECRET = ["quokka", "marmalade", OUT, "plover", "Plover"]


# ---------------------------------------------------------------- the run (in its own process)

def child(mode):
    """Everything below prints and writes as the server would. The last line of
    the file named by $RESULT is what the clients were sent, so the test knows
    the speech did go through."""
    deaf, mute = mode == "deaf", mode == "mute"      # which models fail
    written = []
    armed = []

    def audit(event, args):
        if not armed or event != "open":
            return
        path, mode, flags = args
        if isinstance(path, int):
            return
        if (isinstance(mode, str) and any(c in mode for c in "wax+")) or \
                (mode is None and isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT)):
            written.append(str(path))
    sys.addaudithook(audit)

    import asyncio
    import logging
    import types
    import warnings
    import numpy as np
    import support
    support.on_path(support.SERVER)
    srv = support.stack_server()
    import audio_in
    import stack_auth
    import stack_config as c
    from engines.base import Context, Translator, Voice
    from engines.manager import EngineSet
    from engines.coqui import Coqui
    from engines.fatiman import Fatiman  # noqa: F401  (imports cleanly)
    from engines.madlad import Madlad
    from engines.omnilingual import Omnilingual
    from engines.whisper import Whisper

    audio_in.vad_block = lambda vad, block: 0.9 if np.abs(block).max() > 0.05 else 0.0   # no torch here
    library = logging.getLogger("a.library")

    def seg(text, **kw):
        return types.SimpleNamespace(**{"text": text, "start": 0.0, "end": 1.0, "no_speech_prob": 0.0,
                                        "avg_logprob": -0.1, "compression_ratio": 1.0, **kw, "words": [
                                            types.SimpleNamespace(word=w, end=2.5) for w in text.split()]})

    class Model:
        """faster-whisper's: one kept segment and one for each reason to drop it."""
        def transcribe(self, pcm, **kw):
            library.warning("decoding gave %s", SPEECH)
            if deaf:
                raise RuntimeError(f"cannot decode {SPEECH!r}")
            return [seg(SPEECH), seg(f"{SPEECH} no", no_speech_prob=0.99, avg_logprob=-2.0),
                    seg("[quokka]"), seg("quokka", no_speech_prob=0.7)], None

    class TestWhisper(Whisper):
        @classmethod
        def enabled(cls, ctx):
            return True

        def load(self):
            self.asr = self.asr_multi = Model()
            self.available = True

    class Pipe:
        """Omnilingual's: a path would be audio on disk."""
        def transcribe(self, inputs, lang, batch_size):
            assert all(isinstance(x, bytes) for x in inputs), "audio handed over as a file"
            if deaf:
                raise ValueError(f"bad text {SPEECH}")
            return [Pipe.says] * len(inputs)
        says = SPEECH

    class TestOmni(Omnilingual):
        @classmethod
        def enabled(cls, ctx):
            return True

        def _pipeline(self, card):
            return Pipe()

    class TestMadlad(Madlad):
        @classmethod
        def enabled(cls, ctx):
            return True

        def load(self):
            self.available = True

        def generate(self, prompts):
            return [f"{OUT} {p.split('>', 1)[-1].strip()}" for p in prompts]

    class TestHy(Translator):
        name = "hymt"
        takes_context = True

        @classmethod
        def enabled(cls, ctx):
            return True

        def load(self):
            self.available = True

        def translate(self, sentences, src, targets, text=None, context=None):
            if mute:
                raise KeyError(" ".join(sentences))
            return {lg: f"{OUT} {' '.join(sentences)}" for lg in targets}

    class TestVoice(Voice):
        """A voice that says what it was given, in each way a library can."""
        name = "piper"
        priority = 50

        @classmethod
        def enabled(cls, ctx):
            return True

        def supports(self, lang):
            return True

        def synthesise(self, text, lang):
            library.warning(text)
            warnings.warn(f"odd character in {text}", stacklevel=1)
            try:
                raise ValueError(text)
            except ValueError:
                library.exception("while speaking %s", text)
            if mute:
                raise RuntimeError(f"no phonemes for {text}")
            return b"\0\1" * 2400

    class TestCoqui(Coqui):
        """The real engine; its library is not installed here, or its model is not: it fails either way."""
        @classmethod
        def enabled(cls, ctx):
            return True

        def load(self):
            self.available = mute

        def supports(self, lang):
            return mute

    table = c.DEFAULTS
    langs, srcs = ("es", "fr", "ht"), ["en", "es", "km"]
    ctx = Context(device="cpu", models=c.load_models()[0], table=table, tables=c.tables(table), langs=langs,
                  srcs=srcs, options={"omni": True})
    es = EngineSet(ctx, classes={"recognizer": {"whisper": TestWhisper, "omni": TestOmni},
                                 "translator": {"madlad": TestMadlad, "hymt": TestHy},
                                 "voice": {"coqui": TestCoqui, "piper": TestVoice}})
    es.load()
    pipe = srv.Pipeline.__new__(srv.Pipeline)
    pipe.edition, pipe.editions, pipe.default_edition = "nonprofit", ["nonprofit"], "nonprofit"
    pipe.engines, pipe.voice_sets = es, {"nonprofit": es}
    pipe.langs, pipe.srcs, pipe.lid, pipe.lid_keep, pipe.streaming = list(langs), srcs, None, [], False
    pipe.whisper = es.engines["recognizer"]["whisper"]
    pipe.new_vad = lambda: None
    srv.LIMITS = stack_auth.Limits(per_client=50, total=50)
    srv.hush_libraries()

    rng = np.random.default_rng(1)

    def pcm(seconds, loud):
        x = rng.uniform(-0.5, 0.5, int(24000 * seconds)) if loud else np.zeros(int(24000 * seconds))
        b = (x * 32767).astype("<i2").tobytes()
        return [b[i:i + 4800] for i in range(0, len(b), 4800)]

    class WS:
        def __init__(self, path, frames=(), wait=0.6, headers=None):
            self.request = types.SimpleNamespace(path=path, headers=headers or {})
            self.frames, self.wait, self.sent, self.closed = list(frames), wait, [], None

        async def send(self, m):
            self.sent.append(m)

        async def close(self, code=1000, reason=""):
            self.closed = code

        async def __aiter__(self):
            for f in self.frames:
                yield f
                await asyncio.sleep(0)
            await asyncio.sleep(self.wait)      # let the room's worker finish what it was given

    from urllib.parse import quote
    turn = pcm(2.0, True) + pcm(1.5, False)
    asked = f"setting=custom&setting_name={quote(GATHERING)}&context=1"
    everything = []

    async def run():
        async def serve(*clients):
            await asyncio.gather(*(srv.guarded(w, pipe) for w in clients))
            everything.extend(m for w in clients for m in w.sent if isinstance(m, str))

        await serve(WS(f"/translate?lang=es&{asked}", turn + turn))
        await serve(WS("/translate?lang=es", pcm(10, True)))                            # forced cut
        await serve(WS("/translate?lang=es&src=km", pcm(6, True) + pcm(3, False)))                              # Omnilingual
        Pipe.says = "(quokka quokka)"
        await serve(WS("/translate?lang=es&src=km", pcm(6, True) + pcm(3, False)))
        for more in ("", "&stream=1", "&stream=1&policy=agree"):
            await serve(WS(f"/translate?lang=es&room={ROOM}{more}&{asked}", turn + turn),
                        WS(f"/translate?lang=fr&room={ROOM}{more}"), WS(f"/translate?lang=ht&room={ROOM}{more}"))
        await serve(WS(f"/translate?lang=es&room={ROOM}", pcm(10, True)))
        pipe.streaming = True
        await serve(WS("/translate?lang=es", pcm(3, True) + pcm(1.5, False)))
        pipe.streaming = False
        for bad in (f"lang={quote(GATHERING)}", f"src={quote(GATHERING)}", f"room={quote(GATHERING)}",
                    f"route={quote(GATHERING)}", "cands=quokka", "policy=plover", "setting=plover"):
            w = WS(f"/translate?{bad}")
            await serve(w)
            assert w.closed == 4400, bad
        # Prompt packs: registered, used by a connection whose token names one, deleted.
        os.environ["STACK_SIGNING_KEY"] = "k" * 40
        key = {"Authorization": "Bearer " + stack_auth.sign("k" * 40, "issuer", 60, aud="prompts")}
        await serve(WS("/prompts", [json.dumps({"type": "put", "id": "plover", "line": PACK}),
                                    json.dumps({"type": "put", "id": "plover", "line": ""}), PACK], headers=key))
        tok = {"Authorization": "Bearer " + stack_auth.sign("k" * 40, "someone", 60, extra={"setting": "plover"})}
        await serve(WS("/translate?lang=es", turn, headers=tok))
        await serve(WS("/prompts", [json.dumps({"type": "delete", "id": "plover"})], headers=key))
        # Left to the event loop and to a thread: their default handlers print tracebacks.
        asyncio.get_running_loop().call_soon(lambda: (_ for _ in ()).throw(RuntimeError(SPEECH)).send(None))
        import threading
        t = threading.Thread(target=lambda: int(SPEECH))
        t.start()
        t.join()
        await asyncio.sleep(0.05)

    armed.append(True)
    asyncio.run(run())
    armed.clear()
    with open(os.environ["RESULT"], "w") as f:
        json.dump({"sent": everything, "written": written}, f)
    raise RuntimeError(SPEECH)                   # the process's own last words


@pytest.mark.parametrize("mode", ["working", "deaf", "mute"])
def test_nothing_recognisable_is_printed_or_written(tmp_path, mode):
    home = tmp_path / "home"
    home.mkdir()
    result = tmp_path / "result.json"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("STACK_", "LITHOS_", "STREAM_"))}
    env.update(HOME=str(home), TMPDIR=str(home), RESULT=str(result), PYTHONDONTWRITEBYTECODE="1",
               LITHOS_ROOM_HEARTBEAT="1", LITHOS_SEG_STATS="1", PYTHONIOENCODING="utf-8",
               PYTHONPATH=os.path.join(ROOT, "tests"))
    r = subprocess.run([sys.executable, os.path.abspath(__file__), mode],
                       cwd=home, env=env, capture_output=True, text=True, encoding="utf-8", timeout=180)
    out = r.stdout + r.stderr
    assert result.exists(), out[-4000:]
    got = json.loads(result.read_text())
    sent = " ".join(got["sent"])
    if mode != "deaf":     # the speech and its translation did reach the clients
        assert "quokka" in sent and OUT in sent
    for s in SECRET:
        bad = [line for line in out.splitlines() if s in line]
        assert not bad, f"{s!r} reached the log:\n" + "\n".join(bad[:5])
    assert got["written"] == [], "files opened for writing while serving"
    assert [p for p in home.rglob("*") if p.is_file()] == []
    # And the log still says what happened.
    for line in ("refused request: lang", "room open/", "registered pack "):
        assert line in out, out[-4000:]
    expected = {
        "working": ("dropped non-speech segment", "dropped annotation (p=", "dropped short noise", "dropped annotation (omni): 15 chars",
                    "solo en->es", "message withheld"),
        "deaf": ("client ended: RuntimeError (", "utt failed: RuntimeError (", "pass failed: RuntimeError (",
                 "sentence cut: ASR failed (RuntimeError (", "client ended: ValueError ("),
        "mute": ("failed (KeyError (", "Coqui es failed (", "tts failed (es): RuntimeError ("),
    }
    for line in expected[mode]:
        assert line in out, line + "\n" + out[-4000:]


# ---------------------------------------------------------------- what an exception may show

def test_why_shows_everything_but_the_message():
    import urllib.error
    from engines.common import log_tag, why
    try:
        raise ValueError(SPEECH)
    except ValueError as e:
        assert why(e).startswith("ValueError (test_keeps_nothing.py:") and "quokka" not in why(e)
    assert why(ConnectionRefusedError(61, SPEECH)).startswith("ConnectionRefusedError (")
    assert "quokka" not in why(ConnectionRefusedError(61, SPEECH)) + why(OSError(SPEECH))
    assert why(urllib.error.HTTPError("http://x/quokka", 503, SPEECH, {}, None)) == "HTTPError (code 503)"
    refused = why(urllib.error.URLError(ConnectionRefusedError(61, "quokka")))
    assert "ConnectionRefusedError" in refused and "quokka" not in refused
    assert log_tag("a") == log_tag("a") != log_tag("b") and ROOM not in log_tag(ROOM)


# ---------------------------------------------------------------- the source

# What speech, text, translations, prompts and names are called in this code.
TEXT = {"text", "texts", "full_text", "sentence", "sentences", "words", "word", "segment", "translated", "translation",
        "transcript", "said", "heard", "spoken", "spoken_words", "fixed_words", "pending", "prompt", "prompts",
        "context", "tr", "whole", "kept", "committed", "msg", "message", "body", "detail", "reply", "line", "lines",
        "setting_name", "query"}
TEXT_NAMES = {"url", "path"}       # a connection's (a query can hold a gathering's name); self.url is a service's
SAFE_CALLS = {"len", "why", "type", "log_tag", "sum", "bool", "basename"}
# The same names where they hold a number or an address. (file, name)
HARMLESS = {("server/engines/llmmt.py", "url"),                 # the translator server's
            ("server/rooms.py", "spoken"),                       # seconds of speech
            ("services/omni-stt/ctc_stream.py", "committed"),    # a count of passes' words
            ("services/omni-stt/server.py", "heard"),            # {"n", "audio_s", "busy_s"}
            ("services/omni-stt/server.py", "said")}             # a count of sentences
LOGGERS = {"print", "log", "warn", "warning", "error", "exception", "info", "debug", "critical", "write"}
# Run before the first client connects: nothing anyone said exists yet. (file, function)
STARTUP = {
    ("server/server.py", "main"),
    ("services/omni-stt/server.py", "_load_voices"), ("services/omni-stt/server.py", "main"),
    ("services/omni-stt/duo/router.py", "main"), ("services/lowres-gpu/lowres.py", "_echo"),
}
# What they print is the configuration; model_lock.py writes model files, before anything is served.
COMMAND_LINE = {"server/stack_config.py", "server/licences.py", "server/model_lock.py"}
STARTUP_FUNCTIONS = {"load", "warmup", "fetch", "check", "_report", "_licence_log", "log"}   # log(msg): its callers are read
SKIP = ("bench.py", "export_onnx.py", "__pycache__", "client.mjs")      # tools, not the services


def logged_text(path, source):
    """[(line, what)] : each print or log call given a text, or an exception other than through why() or type()."""
    bad = []

    def look(node, caught, where):
        """The names a logged expression shows, lengths and types left out."""
        if isinstance(node, ast.Call):
            f = node.func
            name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            if name in SAFE_CALLS or (name == "getattr" and isinstance(node.args[1], ast.Constant)
                                      and node.args[1].value == "code"):
                return
            if isinstance(f, ast.Attribute):
                look(f.value, caught, where)
        elif isinstance(node, (ast.Compare, ast.IfExp)):
            if isinstance(node, ast.IfExp):     # the condition is not shown
                look(node.body, caught, where)
                look(node.orelse, caught, where)
            return
        elif isinstance(node, ast.Name):
            if node.id in caught:
                bad.append((where, f"exception {node.id}"))
            elif node.id in TEXT | TEXT_NAMES and (path, node.id) not in HARMLESS:
                bad.append((where, node.id))
            return
        elif isinstance(node, ast.Attribute):
            if node.attr in TEXT:
                bad.append((where, node.attr))
            if isinstance(node.value, ast.Name) and node.value.id in caught and node.attr in ("code", "param", "errno"):
                return
        elif isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) \
                and node.slice.value in TEXT and (path, node.slice.value) not in HARMLESS:
            bad.append((where, node.slice.value))
        for x in ast.iter_child_nodes(node):
            look(x, caught, where)

    def walk(node, caught, function):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name
            if function in STARTUP_FUNCTIONS or (path, function) in STARTUP:
                return
        if isinstance(node, ast.ExceptHandler) and node.name:
            caught = caught | {node.name}
        if isinstance(node, ast.Call):
            f = node.func
            name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            binary = isinstance(f, ast.Attribute) and f.attr == "write" and "std" not in ast.dump(f.value)
            maths = isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in ("np", "math", "torch")
            if name in LOGGERS and not binary and not maths:
                for a in list(node.args) + [k.value for k in node.keywords if k.arg != "file"]:
                    look(a, caught, node.lineno)
        if isinstance(node, ast.Attribute) and node.attr in ("print_exc", "format_exc", "print_exception"):
            bad.append((node.lineno, node.attr))
        for x in ast.iter_child_nodes(node):
            walk(x, caught, function)

    walk(ast.parse(source), frozenset(), "")
    return bad


def _sources():
    for top in ("server", "services"):
        for f in sorted(glob.glob(os.path.join(ROOT, top, "**", "*.py"), recursive=True)):
            rel = os.path.relpath(f, ROOT).replace(os.sep, "/")
            if rel not in COMMAND_LINE and not any(s in rel for s in SKIP):
                yield rel, f


def test_no_log_call_is_given_text():
    found = []
    for rel, f in _sources():
        with open(f, encoding="utf-8") as fh:
            found += [f"{rel}:{n}: {what}" for n, what in logged_text(rel, fh.read())]
    assert not found, ("log a length, a count or why(e) (engines/common.py), never the text or an exception's "
                       "message:\n" + "\n".join(found))


def test_the_source_check_sees_what_it_should():
    def saw(code):
        return sorted({w for _, w in logged_text("server/x.py", code)})
    assert saw('print(f"dropped: {text[:50]}")') == ["text"]
    assert saw('log("heard %s" % sg.text.strip())') == ["text"]
    assert saw('def f():\n try: g()\n except Exception as e: print(f"failed ({e})")') == ["exception e"]
    assert saw('def f():\n try: g()\n except Exception as e: print("failed", clean(e, 200))') == ["exception e"]
    assert saw('print(m["text"])') == ["text"]
    assert saw('import traceback\ntraceback.print_exc()') == ["print_exc"]
    assert saw('print(f"{len(text)} chars", why(e), " (context)" if context else "")') == []


def test_no_audio_or_text_file_is_made_while_serving():
    """tempfile, wave files and dumps: only in-memory ones (io.BytesIO) in the code that serves."""
    found = []
    for rel, f in _sources():
        with open(f, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        startup = {id(x) for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef)
                   and fn.name in STARTUP_FUNCTIONS | {"_config"} for x in ast.walk(fn)}
        for node in ast.walk(tree):
            if id(node) in startup:       # a model's own files, fetched before serving
                continue
            if isinstance(node, (ast.Import, ast.ImportFrom)) and "tempfile" in ast.dump(node):
                found.append(f"{rel}:{node.lineno}: tempfile")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in (
                    "tofile", "savez", "write_bytes", "write_text", "imsave"):
                found.append(f"{rel}:{node.lineno}: {node.func.attr}")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open":
                mode = [a.value for a in node.args[1:2] if isinstance(a, ast.Constant)] + \
                    [k.value.value for k in node.keywords if k.arg == "mode" and isinstance(k.value, ast.Constant)]
                if mode and any(ch in str(mode[0]) for ch in "wax+"):
                    found.append(f"{rel}:{node.lineno}: open(..., {mode[0]!r})")
    assert not found, "\n".join(found)


def test_every_service_withholds_its_libraries_messages():
    for rel, call in (("server/server.py", "hush_libraries()"), ("server/voxcpm_service.py", "hush_libraries()"),
                      ("services/omni-stt/server.py", "hush_libraries()"),
                      ("services/krama-stt/server.py", "quiet_libraries()"),
                      ("services/lao-stt/server.py", "quiet_libraries()"),
                      ("services/nemotron-stt/server.py", "quiet_libraries()"),
                      ("services/fatiman-tts/server.py", "quiet_libraries()"),
                      ("services/lowres-gpu/lowres.py", "logging.disable(logging.CRITICAL)")):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
            source = fh.read()
        serve = max(source.rfind("websockets.serve("), source.rfind("serve_forever()"))
        assert f"\n    {call}" in source[:serve] or f"\n{call}" in source[:serve], rel


if __name__ == "__main__":
    child(sys.argv[1])
