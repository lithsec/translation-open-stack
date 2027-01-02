#!/usr/bin/env python3
"""nemotron-stt: English words as they are spoken, each given once (hearing.py), for the stack's simultaneous rooms
(server/first_pass.py). Started by scripts/run.sh with NEMOTRON=1, on this machine only.

    STT_TOKEN=... NEMOTRON_DIR=<the model> python3 services/nemotron-stt/server.py     # port $PORT, default 8796

One WebSocket per room, GET /listen?lang=en&rate=16000, with "Authorization: Bearer <STT_TOKEN>". Client -> server:
{"type":"start","turn":n,"fresh":false}, then the turn's audio in binary frames (16 kHz mono PCM16, any length), then
{"type":"stop"}. A turn goes on in the stream of the one before; "fresh" starts another, for audio that was heard once.
Server -> client: {"type":"hello", ...} and, for every chunk heard,

    {"type":"words", "turn":n, "heard":<s of this turn's audio heard>, "at":k, "words":[[text, from, to], ...]}

The words from number k on, in seconds from the turn's start: new ones, and the last one before them when it has got
more letters or its punctuation. With no new ones too, so a client knows that the service goes on. Audio after "stop"
is for the next turn.

Close codes as the other services: 4400 bad request, 4401 bad or missing token, 4429 full (STT_MAX_CONNECTIONS).
Nothing here logs audio or text: seconds, words and step times only.
"""
import asyncio
import hmac
import json
import os
import sys
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlparse

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hearing  # noqa: E402

CLOSE_BAD_REQUEST, CLOSE_UNAUTHORIZED, CLOSE_BUSY = 4400, 4401, 4429
MAX_FRAME_BYTES = 1 << 20


def log(msg):
    print(f"[nemotron] {msg}", flush=True)


def number(name, default, env=None):
    v = ((os.environ if env is None else env).get(name) or "").strip()
    return int(v) if v.isdigit() and int(v) > 0 else default


class Service:
    """The model and its one thread: the steps of all rooms wait for each other there, first come, first served."""

    def __init__(self, model, limit=8):
        self.model, self.limit, self.live = model, limit, 0
        self.thread = ThreadPoolExecutor(1, thread_name_prefix="hear")
        self.steps = deque(maxlen=2000)         # (seconds a step waited, seconds it took)

    def info(self):
        def at(v, p):
            return round(1000 * sorted(v)[min(len(v) - 1, int(p * len(v)))], 1) if v else None
        waited, took = [w for w, _ in self.steps], [t for _, t in self.steps]
        return {"service": "nemotron-stt", "model": f"{hearing.REPO}@{hearing.REVISION[:8]}", "langs": ["en"],
                "delay_ms": self.model.delay_ms, "live": self.live, "max_connections": self.limit,
                "steps": len(took), "step_ms": {"p50": at(took, .5), "p95": at(took, .95), "max": at(took, 1)},
                "wait_ms": {"p50": at(waited, .5), "p95": at(waited, .95), "max": at(waited, 1)}}


class Stream:
    """One connection. What comes in waits in `inbox`, turn starts and audio in order, for the model's thread."""

    def __init__(self, service, send):
        self.service, self.send = service, send
        self.inbox, self.more = deque(), asyncio.Event()
        self.open, self.carry = False, b""
        self.turn, self.number = None, None         # the model's thread's
        self.seconds = self.count = 0
        self.task = asyncio.create_task(self._hear())

    def start(self, number, fresh=False):
        self.open, self.carry = True, b""
        self.inbox.append((number, fresh))

    def stop(self):
        self.open = False

    def write(self, data):
        if not self.open:
            return
        data = self.carry + data
        self.carry = data[len(data) & ~1:]
        pcm = np.frombuffer(data[:len(data) & ~1], dtype="<i2").astype(np.float32) / 32768
        self.seconds += len(pcm) / hearing.RATE
        self.inbox.append(pcm)
        self.more.set()

    async def _hear(self):
        loop = asyncio.get_running_loop()
        while True:
            await self.more.wait()
            self.more.clear()
            while answer := await loop.run_in_executor(self.service.thread, self._step, time.perf_counter()):
                await self.send(answer)

    def _step(self, asked):
        """Take in what has come and hear one chunk: what to tell the client, or None when there is none yet."""
        begun = time.perf_counter()
        while self.inbox:
            new = self.inbox.popleft()
            if isinstance(new, tuple):
                self.number, fresh = new
                self.turn = self.service.model.turn(None if fresh else self.turn)
            else:
                self.turn.feed(new)
        if self.turn is None or not self.turn.ready():
            return None
        known = len(self.turn.words)
        at = self.turn.step()
        self.service.steps.append((begun - asked, time.perf_counter() - begun))
        words = self.turn.words
        self.count += len(words) - known
        at = len(words) if at is None else at
        return {"type": "words", "turn": self.number, "heard": round(self.turn.heard, 3), "at": at,
                "words": [w[:3] for w in words[at:]]}


def allowed(headers, token):
    got = (headers.get("Authorization") or "") if headers is not None else ""
    return got[:7].lower() == "bearer " and hmac.compare_digest(got[7:].strip().encode(), token.encode())


async def handle(ws, service, token):
    url = urlparse(ws.request.path)
    query = parse_qs(url.query)
    if url.path.rstrip("/") != "/listen" or query.get("lang", ["en"]) != ["en"] or query.get("rate", ["16000"]) != ["16000"]:
        await ws.close(CLOSE_BAD_REQUEST, "GET /listen?lang=en&rate=16000")
        return
    if not allowed(ws.request.headers, token):
        log("refused: bad or missing token")
        await ws.close(CLOSE_UNAUTHORIZED, "unauthorized")
        return
    if service.live >= service.limit:
        log(f"refused: full ({service.live} rooms)")
        await ws.close(CLOSE_BUSY, "this service is full")
        return
    service.live += 1

    async def send(m):
        await ws.send(json.dumps(m, ensure_ascii=False))

    stream = Stream(service, send)
    # A step that fails ends the connection, so that the room knows and goes back to its other recogniser.
    failing = asyncio.ensure_future(_close_when_it_fails(stream.task, ws))
    log(f"open ({service.live} live)")
    try:
        await send({"type": "hello", "service": "nemotron-stt", "langs": ["en"], "rate": hearing.RATE,
                    "delay_ms": service.model.delay_ms})
        async for msg in ws:
            if isinstance(msg, bytes):
                stream.write(msg)
                continue
            try:
                m = json.loads(msg)
            except ValueError:
                continue
            kind = m.get("type") if isinstance(m, dict) else None
            if kind == "start" and isinstance(m.get("turn"), int):
                stream.start(m["turn"], bool(m.get("fresh")))
            elif kind == "stop":
                stream.stop()
            elif kind == "end":
                break
    except Exception as e:      # a client's failure never reaches the serve loop
        log(f"connection error: {type(e).__name__}")
    finally:
        stream.stop()
        failing.cancel()
        stream.task.cancel()
        service.live -= 1
        log(f"closed: {stream.seconds:.0f}s audio, {stream.count} words ({service.live} live)")


async def _close_when_it_fails(task, ws):
    try:
        await task
    except asyncio.CancelledError:
        raise
    except Exception as e:
        log(f"hearing failed: {type(e).__name__}")
        await ws.close(1011, "hearing failed")


def quiet_libraries():
    """A library's own log line or a thread's traceback may quote what it was given, and this service logs no speech."""
    import logging
    import threading
    logging.disable(logging.CRITICAL)
    threading.excepthook = lambda a: log(f"a thread died: {a.exc_type.__name__}")


async def main():
    token = (os.environ.get("STT_TOKEN") or "").strip()
    if not token:
        raise SystemExit("[nemotron] set STT_TOKEN")
    import torch
    import websockets
    from http import HTTPStatus
    t0 = time.time()
    device = os.environ.get("NEMOTRON_DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu")
    model = hearing.Model(os.environ["NEMOTRON_DIR"], number("NEMOTRON_DELAY_MS", 160), device)
    warm = model.turn()
    warm.feed(np.random.default_rng(0).standard_normal(3 * hearing.RATE).astype(np.float32) * 0.01)
    while warm.ready():
        warm.step()
    service = Service(model, number("STT_MAX_CONNECTIONS", 8))

    def http(connection, request):
        path = request.path.split("?")[0]
        if path == "/health":
            return connection.respond(HTTPStatus.OK, "ok\n")
        if path == "/info":
            info = service.info()
            if device.startswith("cuda"):
                info["gpu_gb"] = round(torch.cuda.max_memory_reserved() / 1e9, 2)
            return connection.respond(HTTPStatus.OK, json.dumps(info) + "\n")
        return None

    port = number("PORT", 8796)
    quiet_libraries()
    async with websockets.serve(lambda ws: handle(ws, service, token), "127.0.0.1", port, max_size=MAX_FRAME_BYTES,
                                ping_interval=None, process_request=http):
        log(f"ready on :{port} ({device}, {model.delay_ms} ms; up to {service.limit} rooms; started in {time.time() - t0:.1f}s)")
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
