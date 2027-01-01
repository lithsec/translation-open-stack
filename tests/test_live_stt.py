"""Live hearing: engines/live_stt.py against a stand-in for krama-stt's /listen protocol, and the room side
(rooms.start_live / feed_live): pieces reach the worker with their own audio; a failure hands the room back
to its own turns."""
import asyncio
import json
import threading
import time
import types

import numpy as np
import pytest

import support

websockets = pytest.importorskip("websockets")
support.stack_server()
import rooms  # noqa: E402  (server/ is on the path now)


def _listen_server(script):
    """A /listen server; `script(ws, frames)` runs after hello with the audio frames received so far."""
    from websockets.sync.server import serve

    def handler(ws):
        if ws.request.headers.get("Authorization") != "Bearer t":
            ws.close(4401, "unauthorized")
            return
        assert ws.request.path.startswith("/listen?lang=")
        ws.send(json.dumps({"type": "hello", "service": "fake", "langs": ["km"], "rate": 16000}))
        script(ws)

    srv = serve(handler, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.socket.getsockname()[1]}", srv.shutdown


def _engine(monkeypatch, url, cls_name="Krama", lang="km"):
    from engines import live_stt
    cls = getattr(live_stt, cls_name)
    monkeypatch.setenv(cls.url_env, url)
    monkeypatch.setenv("LIVE_STT_TOKEN", "t")
    ctx = types.SimpleNamespace(table={lang: {cls.name: True, "asr": "omni:x"}}, langs=[lang], srcs=[lang],
                                models={}, options={}, device_for=lambda n: "cpu")
    e = cls(ctx)
    e.load()
    return e


def test_transcribe_sends_the_utterance_and_joins_the_pieces(monkeypatch):
    got = {"bytes": 0}

    def script(ws):
        for msg in ws:
            if isinstance(msg, bytes):
                got["bytes"] += len(msg)
                continue
            m = json.loads(msg)
            if m["type"] == "flush":
                ws.send(json.dumps({"type": "final", "utt": 0, "text": "សួស្តី", "start_ms": 0, "end_ms": 900}))
                ws.send(json.dumps({"type": "final", "utt": 1, "text": "អ្នកទាំងអស់គ្នា", "start_ms": 1400,
                                    "end_ms": 2000}))
                ws.send(json.dumps({"type": "flushed"}))
            elif m["type"] == "end":
                return

    url, stop = _listen_server(script)
    try:
        e = _engine(monkeypatch, url)
        text = e.transcribe(np.zeros(32000, dtype=np.float32), "km")
    finally:
        stop()
    assert text == "សួស្តី អ្នកទាំងអស់គ្នា"
    assert got["bytes"] == 64000          # every sample, as PCM16


def test_live_only_where_the_table_says(monkeypatch):
    from engines import live_stt
    e = _engine(monkeypatch, "http://127.0.0.1:9")
    assert e.supports_live("km") and not e.supports_live("lo")
    assert live_stt.Krama.check_lang("lo", True) and live_stt.FcLao.check_lang("lo", True) is None
    ctx = types.SimpleNamespace(table={"km": {"krama": True}}, langs=["en"], srcs=["km"])
    assert live_stt.Krama.enabled(ctx)
    monkeypatch.delenv("KRAMA_URL")
    assert not live_stt.Krama.enabled(ctx)


def test_a_refused_stream_reports_failure(monkeypatch):
    e = _engine(monkeypatch, "http://127.0.0.1:9")      # nothing listening
    failed = threading.Event()
    s = e.open_live("km", lambda *a: None, lambda r: failed.set())
    assert failed.wait(5) and s.failed


# ---------------------------------------------------------------- the room side


class FakeStream:
    def __init__(self, on_final, on_fail):
        self.on_final, self.on_fail = on_final, on_fail
        self.fed, self.closed, self.failed = 0, False, None

    def feed(self, pcm):
        self.fed += len(pcm)

    def close(self):
        self.closed = True


class FakeEngine:
    title = "fake live"

    def __init__(self):
        self.streams = []

    def open_live(self, lang, on_final, on_fail):
        self.streams.append(FakeStream(on_final, on_fail))
        return self.streams[-1]


def test_room_pieces_carry_their_audio_and_a_failure_hands_back():
    async def run():
        eng = FakeEngine()
        pipe = types.SimpleNamespace(live_for=lambda src, ed=None: eng if src == "km" else None)
        room = rooms.Room()
        room.queue = asyncio.Queue()
        rooms.start_live(pipe, room, "km", "t/r")
        assert room.live is eng.streams[0]
        # 3 s of audio, its second second marked
        audio = np.zeros(48000, dtype=np.float32)
        audio[16000:32000] = 0.5
        for i in range(0, len(audio), 1536):
            rooms.feed_live(room, audio[i:i + 1536])
        assert room.live.fed == 48000
        room.live.on_final("សួស្តី", 1000, 2000)
        await asyncio.sleep(0.05)
        kind, piece, text = room.queue.get_nowait()
        assert (kind, text) == ("live", "សួស្តី")
        assert len(piece) == 16000 and np.all(piece == 0.5)
        # a failure: the room drops the stream, its own turns resume, a retry is scheduled
        stream = room.live
        stream.on_fail("4429 full")
        await asyncio.sleep(0.05)
        assert room.live is None and stream.closed and room.live_retry_at > time.time()
        # a late piece from the dropped stream is ignored
        stream.on_final("late", 0, 500)
        await asyncio.sleep(0.05)
        assert room.queue.empty()
        # a source with no live recogniser is never tried again
        other = rooms.Room()
        other.queue = asyncio.Queue()
        rooms.start_live(pipe, other, "lo", "t/r2")
        assert other.live is None and other.live_retry_at == float("inf")

    asyncio.run(run())


def test_room_keeps_a_bounded_relay_buffer():
    async def run():
        eng = FakeEngine()
        room = rooms.Room()
        room.queue = asyncio.Queue()
        rooms.start_live(types.SimpleNamespace(live_for=lambda s, ed=None: eng), room, "km", "t/r")
        block = np.zeros(1536, dtype=np.float32)
        for _ in range(int(60 * 16000 / 1536)):          # a minute of speech
            rooms.feed_live(room, block)
        kept = len(room.live_audio) / 16000
        assert rooms.LIVE_KEEP_S <= kept <= rooms.LIVE_KEEP_S + 6
        assert room.live_base + len(room.live_audio) == room.live.fed

    asyncio.run(run())
