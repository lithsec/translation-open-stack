"""engines/fatiman.py against a stand-in for services/fatiman-tts/server.py's /speak protocol."""
import json
import threading
import types

import numpy as np
import pytest

websockets = pytest.importorskip("websockets")


def _serve(behaviour):
    """A /speak server on a free port in a thread; returns (url, stop)."""
    from websockets.sync.server import serve

    def handler(ws):
        if ws.request.headers.get("Authorization") != "Bearer t":
            ws.close(4401, "unauthorized")
            return
        voice = ws.request.path.split("voice=")[-1]
        ws.send(json.dumps({"type": "hello", "lang": "ht", "voices": ["female6", "man2"], "voice": voice,
                            "rate": 24000}))
        m = json.loads(ws.recv())
        behaviour(ws, m)

    srv = serve(handler, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.socket.getsockname()[1]}", srv.shutdown


def _engine(monkeypatch, url, token="t", voice="man2"):
    monkeypatch.setenv("FATIMAN_URL", url)
    monkeypatch.setenv("FATIMAN_TOKEN", token)
    from engines.fatiman import Fatiman
    ctx = types.SimpleNamespace(table={"ht": {"fatiman": voice}}, langs=["ht"], srcs=[], models={}, options={},
                                device_for=lambda n: "cpu")
    e = Fatiman(ctx)
    e.load()
    return e, ctx


def test_speaks_levelled_audio(monkeypatch):
    seen = {}

    def ok(ws, m):
        seen.update(m)
        tone = (0.5 * np.sin(np.arange(24000) / 24000 * 2 * np.pi * 220)).astype("float32")
        pcm = (tone * 32767).astype("<i2").tobytes()
        ws.send(json.dumps({"type": "sentence", "id": m["id"], "index": 0}))
        ws.send(pcm[:20000])
        ws.send(pcm[20000:])
        ws.send(json.dumps({"type": "done", "id": m["id"]}))

    url, stop = _serve(ok)
    try:
        e, _ = _engine(monkeypatch, url)
        out = e.synthesise("Bonjou tout moun.", "ht")
    finally:
        stop()
    assert seen["voice"] == "man2" and seen["text"] == "Bonjou tout moun."
    a = np.frombuffer(out, "<i2")
    assert 20000 < len(a) <= 24000                       # trimmed edges at most
    assert abs(a).max() > 0.85 * 32767                   # levelled to the others' -1 dBFS peak


def test_failures_fall_through_to_the_next_voice(monkeypatch):
    def error(ws, m):
        ws.send(json.dumps({"type": "error", "id": m["id"], "detail": "voice failed"}))

    url, stop = _serve(error)
    try:
        e, _ = _engine(monkeypatch, url)
        assert e.synthesise("Bonjou.", "ht") is None                  # the service's error
        e.token = "wrong"
        assert e.synthesise("Bonjou.", "ht") is None                  # 4401
    finally:
        stop()
    e.url = "http://127.0.0.1:9"
    assert e.synthesise("Bonjou.", "ht") is None                      # nothing listening


def test_enabled_only_with_a_service(monkeypatch):
    from engines.fatiman import Fatiman
    ctx = types.SimpleNamespace(table={"ht": {"fatiman": "female6"}}, langs=["ht"])
    monkeypatch.delenv("FATIMAN_URL", raising=False)
    assert not Fatiman.enabled(ctx)
    monkeypatch.setenv("FATIMAN_URL", "http://127.0.0.1:8799")
    assert Fatiman.enabled(ctx)
    assert not Fatiman.enabled(types.SimpleNamespace(table=ctx.table, langs=["es"]))
    assert Fatiman.check_lang("ht", "female6") is None and Fatiman.check_lang("ht", "clone.wav")
