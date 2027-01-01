#!/usr/bin/env python3
"""fatiman-tts: a Haitian Creole voice (Fatiman-TTS-v2 on Pocket TTS, fatiman_tts.py) behind omni-stt's /speak
protocol, streamed. lowres-gpu runs it as its "fatiman" engine (services/lowres-gpu/lowres.py), on the same L4 as
krama and FastConformer Lao.

    STT_TOKEN=... python3 services/fatiman-tts/server.py     # port $PORT, default 8080
    python3 services/fatiman-tts/server.py --fetch           # image build: the pinned model into $FATIMAN_DIR

Credentials exactly as omni-stt and krama-stt (the same secrets): the Authorization: Bearer header with STT_TOKEN,
STT_TOKEN_NONPROFIT or a token signed with STT_SIGNING_KEY (aud "omni-stt" or "stack"); STT_OPEN=1 for an open
test server.

Protocol (omni-stt's /speak, streamed; one socket may speak many texts, in order):
  client connects  wss://host/speak[?voice=man2]
  server sends     {"type":"hello","lang":"ht","voices":[...],"voice":"female6","rate":24000,"model":...,
                    "live":n,"max_connections":m}
  client sends     {"type":"speak","text":"...","voice":"female6","id":"7"}    voice, id optional
  server sends     {"type":"sentence","id":"7","index":0}, then the audio as it is made: binary frames of 24 kHz
                   mono PCM16 (omni-stt's "bytes" is left out: the length is not known in advance), then
                   {"type":"done","id":"7","voice":...,"chars":n,"audio_ms":...,"first_audio_ms":...,"ms":...}
                   {"type":"error","id":"7","detail":"..."}   (the socket stays open)

Close codes as omni-stt: 4400 bad request, 4401 bad or missing token, 4429 full (TTS_MAX_CONNECTIONS sockets,
default TTS_SLOTS: past that a client should use its other voice, not wait), 4503 the voice failed to load.

    GET /health   200 once the model is loaded and warm (the port opens only then)
    GET /info     the model, voices, live sockets, the engine's counters, CPU and GPU use

Nothing here logs text or audio: per request only characters, audio length and times.
"""
import asyncio
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
# stack_auth.py and ht_numbers.py: beside this file in the image (deploy.sh stages them), in ../../server and
# ../omni-stt in a checkout.
for p in (os.path.join(HERE, "..", "..", "server"), os.path.join(HERE, "..", "omni-stt"), HERE):
    if os.path.isdir(p):
        sys.path.insert(0, os.path.abspath(p))
import fatiman_tts  # noqa: E402

CLOSE_BAD_REQUEST = 4400
CLOSE_UNAUTHORIZED = 4401
CLOSE_BUSY = 4429
CLOSE_UNAVAILABLE = 4503
MAX_FRAME_BYTES = 1 << 16
SPEAK_MAX_CHARS = 2000
AUDIENCES = ("omni-stt", "stack")
CREDENTIALS = ("STT_TOKEN", "STT_TOKEN_NONPROFIT", "STT_SIGNING_KEY")
LIVE = {"n": 0, "requests": 0, "chars": 0, "audio_s": 0.0}
# Each live request waits on its audio queue in a thread of its own; the default executor (cpus + 4) is too small
# once several rooms speak at once on a 4-vCPU instance.
SPEAK_POOL = ThreadPoolExecutor(max_workers=64, thread_name_prefix="speak")


def log(msg):
    print(f"[fatiman] {msg}", flush=True)


# ---------------------------------------------------------------- auth (omni-stt's rules, as krama-stt)

def auth_mode(env=None):
    """"token" | "open" | None (must not start: no credential, no STT_OPEN=1)."""
    env = os.environ if env is None else env
    if any((env.get(k) or "").strip() for k in CREDENTIALS):
        return "token"
    return "open" if env.get("STT_OPEN") == "1" else None


def presented_token(headers):
    """The bearer token from the Authorization header ('' if none). Never a URL token: a URL is written into
    Cloud Run's request log."""
    auth = (headers.get("Authorization", "") if headers is not None else "") or ""
    return auth[7:].strip() if auth.lower().startswith("bearer ") else ""


def subject_for(headers, env=None):
    """Who this is ("open", "static", "static:nonprofit" or a signed token's subject), or None to refuse."""
    import hmac
    import stack_auth
    env = os.environ if env is None else env
    mode = auth_mode(env)
    if mode == "open":
        return "open"
    if mode is None:
        return None
    token = presented_token(headers)
    sub, _ = stack_auth.verify_claims(token, (env.get("STT_SIGNING_KEY") or "").strip(),
                                      (env.get("STT_TOKEN") or "").strip(), audience=AUDIENCES)
    if sub is not None:
        return sub
    nonprofit = (env.get("STT_TOKEN_NONPROFIT") or "").strip()
    if token and nonprofit and hmac.compare_digest(token.encode(), nonprofit.encode()):
        return "static:nonprofit"
    return None


def max_connections(env=None, slots=16):
    env = os.environ if env is None else env
    v = (env.get("TTS_MAX_CONNECTIONS") or "").strip()
    return int(v) if v.isdigit() and int(v) > 0 else slots


def spell(text):
    """Digits as Kreyol words (omni-stt's speller); the text unchanged if the speller is missing."""
    try:
        from ht_numbers import spell_numbers
    except ImportError:
        return text
    return spell_numbers(text)


# ---------------------------------------------------------------- /speak

async def handle(ws, model):
    url = urlparse(ws.request.path)
    if url.path.rstrip("/") != "/speak":
        await ws.close(code=CLOSE_BAD_REQUEST, reason="this service only speaks: /speak")
        return
    if subject_for(ws.request.headers) is None:
        log("refused /speak: bad or missing token")
        await ws.close(code=CLOSE_UNAUTHORIZED, reason="unauthorized")
        return
    cap = max_connections(slots=model.cfg["slots"])
    if LIVE["n"] >= cap:
        await ws.close(code=CLOSE_BUSY, reason="every voice slot is busy")
        return
    LIVE["n"] += 1
    t_open = time.time()
    n_req = 0
    try:
        query = parse_qs(url.query)
        default = (query.get("voice") or [fatiman_tts.DEFAULT_VOICE])[0]
        if default not in model.voices:
            default = next(iter(model.voices))
        await ws.send(json.dumps({"type": "hello", "lang": "ht", "voices": list(model.voices), "voice": default,
                                  "rate": model.rate, "model": f"{fatiman_tts.FATIMAN_REPO}@{fatiman_tts.FATIMAN_REVISION[:8]}",
                                  "live": LIVE["n"], "max_connections": cap}))
        loop = asyncio.get_running_loop()
        async for msg in ws:
            if isinstance(msg, bytes):
                continue
            try:
                m = json.loads(msg)
            except ValueError:
                continue
            if not isinstance(m, dict) or m.get("type") != "speak":
                continue
            rid = m.get("id")
            text = str(m.get("text") or "").strip()
            voice = m.get("voice") if m.get("voice") in model.voices else default
            if not text or len(text) > SPEAK_MAX_CHARS:
                await ws.send(json.dumps({"type": "error", "id": rid, "detail": f"text must be 1-{SPEAK_MAX_CHARS} characters"}))
                continue
            t0 = time.time()
            q, stop = model.start(spell(text), voice)
            first, nbytes, err = None, 0, None
            await ws.send(json.dumps({"type": "sentence", "id": rid, "index": 0}))
            try:
                while True:
                    item = await loop.run_in_executor(SPEAK_POOL, q.get)
                    if item is None:
                        break
                    if isinstance(item, Exception):
                        err = item
                        continue
                    if first is None:
                        first = time.time() - t0
                    nbytes += len(item)
                    await ws.send(item)
            finally:
                stop.set()
            ms = (time.time() - t0) * 1000
            audio_ms = nbytes / 2 / model.rate * 1000
            n_req += 1
            LIVE["requests"] += 1
            LIVE["chars"] += len(text)
            LIVE["audio_s"] += audio_ms / 1000
            if err is not None:
                await ws.send(json.dumps({"type": "error", "id": rid, "detail": type(err).__name__}))
            await ws.send(json.dumps({"type": "done", "id": rid, "voice": voice, "chars": len(text),
                                      "audio_ms": round(audio_ms), "first_audio_ms": round((first or 0) * 1000),
                                      "ms": round(ms)}))
    except Exception as e:  # noqa: BLE001 (a socket's failure never reaches the serve loop)
        if type(e).__name__ not in ("ConnectionClosedOK", "ConnectionClosedError"):
            log(f"/speak error: {type(e).__name__}")
    finally:
        LIVE["n"] -= 1
        log(f"closed after {time.time() - t_open:.0f}s: {n_req} request(s) ({LIVE['n']} live)")


# ---------------------------------------------------------------- usage (/info, benchmarks)

def _cpu_seconds(pid="self"):
    try:
        with open(f"/proc/{pid}/stat") as fh:
            f = fh.read().rsplit(")", 1)[1].split()
        return (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return 0.0


def rss_mb():
    try:
        with open("/proc/self/status") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) // 1024
    except OSError:
        pass
    return None


def info(model):
    return {"service": "fatiman-tts", "lang": "ht",
            "model": f"{fatiman_tts.FATIMAN_REPO}@{fatiman_tts.FATIMAN_REVISION[:8]}",
            "credit": "Fatiman-TTS-v2 by jsbeaudry (CC-BY-4.0), based on Pocket TTS by Kyutai (CC-BY-4.0)",
            "voices": list(model.voices), "rate": model.rate,
            "live": LIVE["n"], "max_connections": max_connections(slots=model.cfg["slots"]),
            "requests": LIVE["requests"], "chars": LIVE["chars"], "audio_s": round(LIVE["audio_s"], 1),
            "engine": model.stats(), "cpu_s": round(_cpu_seconds(), 2), "rss_mb": rss_mb()}


def quiet_libraries():
    """Call once the models are loaded: a library's own log line or a thread's
    traceback may quote what it was given, and this service logs no speech.
    log() lines (types, counts and times) are all that is printed."""
    import logging
    import threading
    logging.disable(logging.CRITICAL)
    threading.excepthook = lambda a: log(f"a thread died: {a.exc_type.__name__}")


async def main():
    mode = auth_mode()
    if mode is None:
        raise SystemExit("[fatiman] set STT_TOKEN, STT_TOKEN_NONPROFIT or STT_SIGNING_KEY, or STT_OPEN=1 for an open test server")
    t0 = time.time()
    model = fatiman_tts.Fatiman()
    import websockets
    from http import HTTPStatus

    def http(connection, request):
        path = request.path.split("?")[0]
        if path == "/health":
            return connection.respond(HTTPStatus.OK, "ok\n")
        if path == "/info":
            resp = connection.respond(HTTPStatus.OK, json.dumps(info(model)) + "\n")
            resp.headers["Content-Type"] = "application/json"
            resp.headers["Cache-Control"] = "no-store"
            return resp
        return None

    port = int(os.environ.get("PORT", "8080"))
    quiet_libraries()
    async with websockets.serve(lambda ws: handle(ws, model), "0.0.0.0", port, max_size=MAX_FRAME_BYTES,
                                ping_interval=None, process_request=http, compression=None):
        log(f"ready on :{port} ({mode}; up to {max_connections(slots=model.cfg['slots'])} sockets; "
            f"started in {time.time() - t0:.1f}s)")
        await asyncio.Future()


def fetch():
    fatiman_tts.fetch()
    fatiman_tts.Fatiman(env={"TTS_DEVICE": "cpu", "TTS_ENGINE": "lock"})
    log("model fetched and run once")


if __name__ == "__main__":
    if sys.argv[1:] == ["--fetch"]:
        fetch()
    else:
        asyncio.run(main())
