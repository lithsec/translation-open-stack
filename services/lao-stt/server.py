#!/usr/bin/env python3
"""lao-stt: live Lao text from the FastConformer Lao streaming model on CPU, for Live Translation's TEST-ONLY
"Lao live test service" developer option.

    STT_TOKEN=... python3 services/lao-stt/server.py      # port $PORT, default 8080
    python3 services/lao-stt/server.py --fetch            # image build: Silero VAD v6.2 (by hash) to $SILERO_PATH
    python3 services/lao-stt/server.py --check            # image build: load and run everything once

The method is the 2026-12 fc-live-lo eval's F-stream (lithos-evals-church-bidirectional eval/2026-12-fc-live-lo):
Silero voice detection cuts utterances (a pause, or 12 s at the longest pause in the last second; endpointer.py),
and each utterance is heard by the model's own cache-aware stream at look-ahead 1040 ms (fc_stream.py), whose
text only ever grows. That cut Lao lag p90 from 25 s to 5.6 s (captions) and 30.6 s to 6.9 s (heard) at a meaning
tie, with CER 5 points worse than Google Chirp 3.

The model: LuoYiSULIXAY/fastconformer-streaming-lao, CC-BY-4.0, by VILAIPHONE Sulixay, Savath Saypadith,
Makmeephon Xaysana and SOUNAKHEN Phonesavanh (CEIT), with Laligence; base model NVIDIA FastConformer Hybrid Large
Streaming Multi (CC-BY-4.0). README.md, Licence.

Protocol: krama-stt's (so Live Translation's krama.ts client serves both). One WebSocket, GET /listen
(?lang=lo&rate=16000 optional: nothing else is accepted). Credentials exactly as omni-stt (the same secrets): the
Authorization: Bearer header with STT_TOKEN, STT_TOKEN_NONPROFIT or a token signed with STT_SIGNING_KEY (aud
"omni-stt" or "stack"). Client -> server: binary frames of 16 kHz mono PCM16 little-endian, any length, in real time;
text {"type":"flush"} (finish the utterance under way now, then "flushed") or {"type":"end"} (the same, then the
server closes 1000). Server -> client, all times in ms from the connection's first sample:

  {"type":"hello", "service":"lao-stt", "model":..., "langs":["lo"], "rate":16000, "chunk_ms":1120,
   "lookahead_ms":1040, "max_utterance_s":12, "hold_from_s":10.9}
  {"type":"committed", "utt":n, "text":<new characters>, "start_ms", "end_ms"}
        append-only text of utterance n (the stream's tokens, times of their encoder frames)
  {"type":"partial", "utt":n, "text":<the whole stream text>, "start_ms":<utterance start>,
   "end_ms":<its last token's frame end>, "heard_ms":<audio the stream has run>}
        committed text plus a tail held back near a 12 s cap (see HOLD_FROM_MS)
  {"type":"final", "utt":n, "text", "start_ms", "end_ms", "reason":"pause"|"cap"|"flush"}
        the text of record of utterance n (empty utterances send none)
  {"type":"flushed"}, {"type":"error", "detail"}

The stream is append-only, so committed text is the stream's text as it grows, at once, with one exception: tokens
from audio past HOLD_FROM_MS of an utterance are held (shown in the partial, not committed) until it ends, because a
12 s cap may cut the utterance up to 1 s back and the rest is heard again as the next utterance. The final is the
stream's text on exactly the utterance's audio (fc_stream.Stream.finish), so it starts with the committed text in
all but rare cases.

Close codes as omni-stt: 4400 bad request, 4401 bad or missing token, 4429 the instance is full
(STT_MAX_CONNECTIONS). Cloud Run ends a request at 60 minutes: the client opens a new socket before then (Live
Translation's krama.ts rotates at a pause after 50 minutes).

Nothing here logs audio or text: per connection only seconds of audio, utterances, chunks and decode time.
"""
import asyncio
import collections
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
# stack_auth.py: beside this file in the image (deploy.sh stages it), ../../server in a checkout.
for p in (os.path.join(HERE, "..", "..", "server"), HERE):
    if os.path.isdir(p):
        sys.path.insert(0, os.path.abspath(p))
import endpointer as ep_mod  # noqa: E402
import fc_stream  # noqa: E402

MODEL_DIR = os.environ.get("MODEL_DIR", "/opt/models/fc-lao")
SILERO_PATH = os.environ.get("SILERO_PATH", "/opt/models/silero_vad.onnx")
SR = ep_mod.SR

CLOSE_BAD_REQUEST = 4400
CLOSE_UNAUTHORIZED = 4401
CLOSE_BUSY = 4429
MAX_FRAME_BYTES = 1 << 20
# Tokens from this far into an utterance wait for its end: a cap at MAX_S cuts at most CAP_BACK_MS back, less one
# output frame of margin.
HOLD_FROM_MS = ep_mod.MAX_S * 1000 - ep_mod.CAP_BACK_MS - fc_stream.OUT_FRAME_MS
# Audio kept before the oldest utterance still to be heard.
KEEP_MS = 1000

AUDIENCES = ("omni-stt", "stack")
CREDENTIALS = ("STT_TOKEN", "STT_TOKEN_NONPROFIT", "STT_SIGNING_KEY")


def log(msg):
    print(f"[lao-stt] {msg}", flush=True)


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


class BadRequest(ValueError):
    pass


def parse_query(query):
    lang = (query.get("lang") or query.get("langs") or ["lo"])[0].strip().lower() or "lo"
    if lang != "lo":
        raise BadRequest("this service hears Lao only (lang=lo)")
    rate = (query.get("rate") or ["16000"])[0].strip() or "16000"
    if rate != "16000":
        raise BadRequest("rate must be 16000")


# ---------------------------------------------------------------- models

class Models:
    """The Lao stream's ONNX graphs (one onnxruntime thread per run: a chunk is small) and Silero VAD; streams
    run DECODE_THREADS at a time."""

    def __init__(self, model_dir=MODEL_DIR, silero_path=SILERO_PATH, threads=None):
        import onnxruntime as ort
        t0 = time.time()
        self.fc = fc_stream.Model(model_dir, threads=1)
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        so.inter_op_num_threads = 1
        self.vad = ort.InferenceSession(silero_path, so, providers=["CPUExecutionProvider"])
        self.name = self.fc.cfg.get("model", "fastconformer-streaming-lao")
        self.threads = threads or decode_threads()
        self.pool = ThreadPoolExecutor(max_workers=self.threads, thread_name_prefix="decode")
        log(f"{self.name} loaded in {time.time() - t0:.1f}s; {self.threads} decode threads")

    def new_stream(self):
        return fc_stream.Stream(self.fc)

    def new_vad(self):
        return ep_mod.Vad(self.vad)


def decode_threads(env=None):
    env = os.environ if env is None else env
    v = (env.get("DECODE_THREADS") or "").strip()
    if v.isdigit() and int(v) > 0:
        return int(v)
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except AttributeError:
        return max(1, os.cpu_count() or 1)


# ---------------------------------------------------------------- one connection

class Utt:
    """One utterance being heard: its stream and what has been sent."""

    def __init__(self, n, start_ms, stream):
        self.n = n
        self.start_ms = start_ms
        self.stream = stream
        self.fed = int(round(start_ms / 1000 * SR))   # connection sample the stream has up to
        self.n_committed = 0                          # tokens committed
        self.committed = ""                           # their text, as sent
        self.shown = ""                               # the last partial's text


class Conn:
    """One connection's hearing: audio in, messages out (send). The VAD and the endpointer run as audio arrives;
    the stream's work runs on the shared pool, one job at a time per connection, in order (a queue)."""

    def __init__(self, models, send, new_stream=None, vad=None, pool=None):
        self.models = models
        self.send = send
        self.new_stream = new_stream or models.new_stream
        self.vad = vad or models.new_vad()
        self.pool = pool if pool is not None else (models.pool if models else None)
        self.ep = ep_mod.Endpointer()
        self.pcm = np.zeros(0, np.float32)
        self.pcm_from = 0          # sample index of self.pcm[0]
        self.samples = 0           # samples received
        self.vad_at = 0            # samples fed to the VAD
        self.carry = b""           # an odd byte
        self.n = 0
        self.open_start = None     # ms: the utterance the endpointer has open
        self.unfinished = collections.deque()   # ms: starts of utterances the worker has not finished
        self.jobs = collections.deque()
        self.wake = asyncio.Event()
        self.idle = asyncio.Event()
        self.idle.set()
        self.utt: Utt | None = None
        self.worker = asyncio.ensure_future(self._work())
        self.stats = dict(utts=0, chunks=0, cpu=0.0, finals=0)

    @property
    def heard_ms(self):
        return self.samples / SR * 1000

    def write(self, data):
        if self.carry:
            data = self.carry + data
            self.carry = b""
        if len(data) % 2:
            self.carry = data[-1:]
            data = data[:-1]
        if not data:
            return
        x = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
        self.pcm = np.concatenate([self.pcm, x]) if self.pcm.size else x
        self.samples += len(x)
        while self.samples - self.vad_at >= ep_mod.FRAME:
            a = self.vad_at - self.pcm_from
            p = self.vad.prob(self.pcm[a:a + ep_mod.FRAME])
            self.vad_at += ep_mod.FRAME
            for ev in self.ep.feed(p):
                self.on_event(ev)
        if self.open_start is not None:
            # Only the newest mark of an utterance matters: replace a "hear" still waiting at the queue's end.
            if self.jobs and self.jobs[-1][0] == "hear":
                self.jobs.pop()
            self.put(("hear", self.vad_at))
        self.trim()

    def put(self, job):
        self.jobs.append(job)
        self.idle.clear()
        self.wake.set()

    def on_event(self, ev):
        if ev[0] == "start":
            self.n += 1
            self.open_start = ev[1]
            self.unfinished.append(ev[1])
            self.stats["utts"] += 1
            self.put(("start", self.n, ev[1]))
            return
        _, start, end, reason = ev
        self.open_start = None
        self.put(("end", start, end, reason))

    def audio(self, a, b):
        """Connection samples [a, b) as float32 (what is still kept)."""
        a = max(a, self.pcm_from)
        return self.pcm[a - self.pcm_from:max(a, b) - self.pcm_from].copy()

    def trim(self):
        """Drop audio nobody will hear again."""
        keep_ms = min([self.heard_ms] + list(self.unfinished)) - KEEP_MS
        keep = max(0, int(keep_ms / 1000 * SR))
        if keep - self.pcm_from > SR * 5:
            self.pcm = self.pcm[keep - self.pcm_from:]
            self.pcm_from = keep

    async def _run(self, fn, *args):
        def timed():
            t = time.thread_time()
            r = fn(*args)
            return r, time.thread_time() - t
        r, cpu = await asyncio.get_running_loop().run_in_executor(self.pool, timed)
        self.stats["cpu"] += cpu
        return r

    async def _work(self):
        while True:
            if not self.jobs:
                self.idle.set()
                self.wake.clear()
                await self.wake.wait()
                continue
            job = self.jobs.popleft()
            try:
                if job[0] == "hear":
                    await self._hear(job[1])
                elif job[0] == "start":
                    self.utt = Utt(job[1], job[2], self.new_stream())
                elif job[0] == "end":
                    await self._end(*job[1:])
            except asyncio.CancelledError:
                raise
            except Exception as e:  # a bad job never ends the connection's worker
                log(f"worker error: {type(e).__name__}")

    def _feed(self, u, upto):
        x = self.audio(u.fed, upto)
        u.fed = max(u.fed, upto)
        u.stream.push(x)

    async def _hear(self, upto):
        u = self.utt
        if u is None:
            return
        self._feed(u, upto)
        before = u.stream.step
        added = await self._run(u.stream.advance)
        self.stats["chunks"] += u.stream.step - before
        if not added:
            return
        st = u.stream
        base = u.start_ms
        # Commit every token whose frame ends before the hold line; hold the rest for the final.
        k = u.n_committed
        while k < len(st.ids) and (st.frames[k] + 1) * fc_stream.OUT_FRAME_MS <= HOLD_FROM_MS:
            k += 1
        if k > u.n_committed:
            text = st.text_of(st.ids[:k])
            fresh = text[len(u.committed):] if text.startswith(u.committed) else ""
            if fresh:
                await self.send({"type": "committed", "utt": u.n, "text": fresh,
                                 "start_ms": round(base + st.frames[u.n_committed] * fc_stream.OUT_FRAME_MS),
                                 "end_ms": round(base + (st.frames[k - 1] + 1) * fc_stream.OUT_FRAME_MS)})
                u.committed = text
            u.n_committed = k
        whole = st.text
        if whole != u.shown:
            u.shown = whole
            await self.send({"type": "partial", "utt": u.n, "text": whole, "start_ms": round(base),
                             "end_ms": round(base + (st.frames[-1] + 1) * fc_stream.OUT_FRAME_MS),
                             "heard_ms": round(base + st.idx * 10)})

    async def _end(self, start_ms, end_ms, reason):
        u = self.utt
        self.utt = None
        if self.unfinished:
            self.unfinished.popleft()
        if u is None:
            return
        end_s = int(round(end_ms / 1000 * SR))
        if u.fed < end_s:
            self._feed(u, end_s)
        text = await self._run(u.stream.finish, end_s - int(round(u.start_ms / 1000 * SR)))
        self.stats["finals"] += 1
        if text:
            await self.send({"type": "final", "utt": u.n, "text": text, "start_ms": round(start_ms),
                             "end_ms": round(end_ms), "reason": reason})

    async def flush(self):
        for ev in self.ep.flush(self.heard_ms):
            self.on_event(ev)
        await self.idle.wait()

    async def close(self):
        self.worker.cancel()
        try:
            await self.worker
        except BaseException:
            pass

    def summary(self):
        s = self.stats
        secs = max(1e-9, self.heard_ms / 1000)
        return (f"{secs:.0f}s audio, {s['utts']} utterances, {s['chunks']} chunks, "
                f"{s['cpu'] / secs:.3f} core/s")


# ---------------------------------------------------------------- server

LIVE = {"n": 0}


def max_connections(env=None):
    env = os.environ if env is None else env
    v = (env.get("STT_MAX_CONNECTIONS") or "").strip()
    return int(v) if v.isdigit() and int(v) > 0 else 4


async def handle(ws, models):
    from urllib.parse import urlparse, parse_qs
    url = urlparse(ws.request.path)
    if url.path.rstrip("/") != "/listen":
        await ws.close(code=CLOSE_BAD_REQUEST, reason="the endpoint is /listen")
        return
    sub = subject_for(ws.request.headers)
    if sub is None:
        log("refused: bad or missing token")
        await ws.close(code=CLOSE_UNAUTHORIZED, reason="unauthorized")
        return
    try:
        parse_query(parse_qs(url.query))
    except BadRequest as e:
        await ws.close(code=CLOSE_BAD_REQUEST, reason=str(e)[:120])
        return
    if LIVE["n"] >= max_connections():
        log(f"refused: full ({LIVE['n']} streams)")
        await ws.close(code=CLOSE_BUSY, reason="this instance is full")
        return
    LIVE["n"] += 1
    t0 = time.time()

    async def send(m):
        try:
            await ws.send(json.dumps(m, ensure_ascii=False))
        except Exception:
            pass

    conn = Conn(models, send)
    log(f"open ({LIVE['n']} live)")
    try:
        await send({"type": "hello", "service": "lao-stt", "model": models.name, "langs": ["lo"], "rate": SR,
                    "chunk_ms": models.fc.chunk_ms, "lookahead_ms": models.fc.chunk_ms - 80,
                    "max_utterance_s": ep_mod.MAX_S, "hold_from_s": HOLD_FROM_MS / 1000})
        async for msg in ws:
            if isinstance(msg, bytes):
                conn.write(msg)
                continue
            try:
                m = json.loads(msg)
            except ValueError:
                continue
            kind = m.get("type") if isinstance(m, dict) else None
            if kind in ("flush", "end"):
                await conn.flush()
                await send({"type": "flushed"})
                if kind == "end":
                    await ws.close(code=1000)
                    break
    except Exception as e:   # a client's failure never reaches the serve loop
        log(f"connection error: {type(e).__name__}")
    finally:
        await conn.close()
        LIVE["n"] -= 1
        log(f"closed after {time.time() - t0:.0f}s: {conn.summary()} ({LIVE['n']} live)")


def warmup(models):
    rng = np.random.default_rng(0)
    noise = (rng.standard_normal(SR * 3) * 0.01).astype(np.float32)
    s = models.new_stream()
    s.push(noise)
    s.advance()
    s.finish(len(noise))
    models.new_vad().prob(noise[:ep_mod.FRAME])


async def main():
    mode = auth_mode()
    if mode is None:
        raise SystemExit("[lao-stt] set STT_TOKEN, STT_TOKEN_NONPROFIT or STT_SIGNING_KEY, or STT_OPEN=1 for an open test server")
    t0 = time.time()
    models = Models()
    warmup(models)
    import websockets
    from http import HTTPStatus

    def http(connection, request):
        path = request.path.split("?")[0]
        if path == "/health":
            return connection.respond(HTTPStatus.OK, "ok\n")
        if path == "/info":
            resp = connection.respond(HTTPStatus.OK, json.dumps({
                "service": "lao-stt", "model": models.name, "langs": ["lo"], "testing_only": True,
                "licence": "CC-BY-4.0 (model); see README", "max_connections": max_connections(),
                "decode_threads": models.threads}) + "\n")
            resp.headers["Content-Type"] = "application/json"
            resp.headers["Cache-Control"] = "no-store"
            return resp
        return None

    port = int(os.environ.get("PORT", "8080"))
    async with websockets.serve(lambda ws: handle(ws, models), "0.0.0.0", port, max_size=MAX_FRAME_BYTES,
                                ping_interval=None, process_request=http):
        log(f"ready on :{port} ({mode}; up to {max_connections()} streams; started in {time.time() - t0:.1f}s)")
        await asyncio.Future()


def check():
    """Image build: load everything once, run 3 s of noise, report load time and memory."""
    import resource
    t0 = time.time()
    models = Models(threads=1)
    warmup(models)
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    log(f"check ok: loaded and ran in {time.time() - t0:.1f}s, max RSS {rss} MB")


SILERO_URL = "https://raw.githubusercontent.com/snakers4/silero-vad/v6.2/"
SILERO_SHA256 = "1a153a22f4509e292a94e67d6f9b85e8deb25b4988682b7e174c65279d8788e3"


def fetch():
    """Image build: Silero VAD v6.2 (MIT; the model Live Translation bundles, checked by hash) and its licence."""
    import hashlib
    import urllib.request
    onnx = urllib.request.urlopen(SILERO_URL + "src/silero_vad/data/silero_vad.onnx", timeout=60).read()
    if hashlib.sha256(onnx).hexdigest() != SILERO_SHA256:
        raise SystemExit("[lao-stt] silero_vad.onnx is not v6.2's")
    with open(SILERO_PATH, "wb") as fh:
        fh.write(onnx)
    with open(os.path.join(os.path.dirname(SILERO_PATH), "LICENSE.silero-vad.txt"), "wb") as fh:
        fh.write(urllib.request.urlopen(SILERO_URL + "LICENSE", timeout=60).read())
    log("silero fetched")


if __name__ == "__main__":
    if sys.argv[1:] == ["--fetch"]:
        fetch()
    elif sys.argv[1:] == ["--check"]:
        check()
    else:
        asyncio.run(main())
