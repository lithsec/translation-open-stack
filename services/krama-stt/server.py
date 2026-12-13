#!/usr/bin/env python3
"""krama-stt: live Khmer text from krama (Nukthean/krama-asr-khmer-onnx, INT8,
CPU), for Live Translation's TEST-ONLY "krama live" recogniser.

    STT_TOKEN=... python3 services/krama-stt/server.py     # port $PORT, default 8080
    python3 services/krama-stt/server.py --fetch           # image build: models into $KRAMA_DIR

The method (krama_live.py) is the 2026-12 eval's K-live: Silero voice detection
cuts utterances (pause, or 12 s at the longest pause in the last second), each
utterance is re-decoded greedily every 0.5 s of audio, partials are held 0.5 s
behind the live edge, and the final is one greedy decode of the utterance.

TESTING ONLY. krama's card says Apache-2.0 and its base (embeddinggemma-2) is a
Gemma 4 model, also Apache-2.0; two of its training sets carry "research
purposes only" notes and two could not be read. Until the owner decides, Live
Translation keeps it a developer option (live-translation docs/decisions.md
#krama-live-test-only). README.md says more.

Protocol: one WebSocket, GET /listen (?lang=km&rate=16000 optional: nothing
else is accepted). Credentials exactly as omni-stt (the same secrets): the
Authorization: Bearer header with STT_TOKEN, STT_TOKEN_NONPROFIT or a token
signed with STT_SIGNING_KEY (aud "omni-stt" or "stack"). Client -> server:
binary frames of 16 kHz mono PCM16 little-endian, any length, in real time;
text {"type":"flush"} (finish the utterance under way now, then "flushed") or
{"type":"end"} (the same, then the server closes 1000). Server -> client, all
times in ms from the connection's first sample:

  {"type":"hello", "service":"krama-stt", "model":..., "langs":["km"], "rate":16000,
   "step_ms":500, "edge_ms":500, "max_utterance_s":12}
  {"type":"committed", "utt":n, "text":<new characters>, "start_ms", "end_ms"}
        append-only text of utterance n, never revised (its characters' audio)
  {"type":"partial", "utt":n, "text":<the whole held-back decode>, "start_ms":<utterance start>,
   "end_ms":<its last character's end>, "heard_ms":<audio decoded>}
        committed text plus a revisable tail (a rewrite can reach into committed text: the final settles it)
  {"type":"final", "utt":n, "text", "start_ms", "end_ms", "reason":"pause"|"cap"|"flush"}
        the text of record of utterance n (empty utterances send none)
  {"type":"flushed"}, {"type":"error", "detail"}

Close codes as omni-stt: 4400 bad request, 4401 bad or missing token, 4429 the
instance is full (STT_MAX_CONNECTIONS). Cloud Run ends a request at 60 minutes:
the client opens a new socket before then (Live Translation's krama.ts rotates
at a pause after 50 minutes).

Nothing here logs audio or text: per connection only seconds of audio,
utterances, decodes, ticks skipped and decode times.
"""
import asyncio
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
import krama_live as kl  # noqa: E402

# The pinned snapshot (refs/main on 2026-12-11, the one the eval measured).
KRAMA_REPO = "Nukthean/krama-asr-khmer-onnx"
KRAMA_REVISION = "babc41ecce6157039fe5e74bb24fac81bbca19d2"
KRAMA_FILES = ["encoder.int8.onnx", "logmel_params.npz", "vocab.json", "config.json", "krama_onnx.py"]
KRAMA_DIR = os.environ.get("KRAMA_DIR", "/opt/models/krama")
SILERO_PATH = os.environ.get("SILERO_PATH", "/opt/models/silero_vad.onnx")

CLOSE_BAD_REQUEST = 4400
CLOSE_UNAUTHORIZED = 4401
CLOSE_BUSY = 4429
MAX_FRAME_BYTES = 1 << 20
# Audio kept before the oldest utterance still to be decoded (the endpointer's pre-roll is 100 ms).
KEEP_MS = 1000

AUDIENCES = ("omni-stt", "stack")
CREDENTIALS = ("STT_TOKEN", "STT_TOKEN_NONPROFIT", "STT_SIGNING_KEY")


def log(msg):
    print(f"[krama] {msg}", flush=True)


# ---------------------------------------------------------------- auth (omni-stt's rules)

def auth_mode(env=None):
    """"token" | "open" | None (must not start: no credential, no STT_OPEN=1)."""
    env = os.environ if env is None else env
    if any((env.get(k) or "").strip() for k in CREDENTIALS):
        return "token"
    return "open" if env.get("STT_OPEN") == "1" else None


def presented_token(headers):
    """The bearer token from the Authorization header ('' if none). Never a URL
    token: a URL is written into Cloud Run's request log."""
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
    lang = (query.get("lang") or query.get("langs") or ["km"])[0].strip().lower() or "km"
    if lang != "km":
        raise BadRequest("this service hears Khmer only (lang=km)")
    rate = (query.get("rate") or ["16000"])[0].strip() or "16000"
    if rate != "16000":
        raise BadRequest("rate must be 16000")


# ---------------------------------------------------------------- models

class Models:
    """krama's encoder (greedy only: no decoder) with INTRA_THREADS onnxruntime
    threads per decode (default 1), and Silero VAD on one; decodes run
    DECODE_THREADS at a time."""

    def __init__(self, krama_dir=KRAMA_DIR, silero_path=SILERO_PATH, threads=None, intra=None):
        import importlib.util
        import onnxruntime as ort
        spec = importlib.util.spec_from_file_location("krama_onnx", os.path.join(krama_dir, "krama_onnx.py"))
        k = importlib.util.module_from_spec(spec)
        sys.modules["krama_onnx"] = k
        spec.loader.exec_module(k)
        self.k = k
        t0 = time.time()
        self.intra = intra or intra_threads()
        self.model, self.tokens = k.load_model(krama_dir, num_threads=self.intra, load_decoder=False)
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        so.inter_op_num_threads = 1
        self.vad = ort.InferenceSession(silero_path, so, providers=["CPUExecutionProvider"])
        cfg = self.model.logmel_cfg
        self.logmel = dict(window=self.model.window, mel_filters=self.model.mel_filters,
                           frame_length=int(cfg["frame_length"]), hop_length=int(cfg["hop_length"]),
                           fft_length=int(cfg["fft_length"]), mel_floor=float(cfg["mel_floor"]))
        self.threads = threads or decode_threads()
        self.pool = ThreadPoolExecutor(max_workers=self.threads, thread_name_prefix="decode")
        log(f"{KRAMA_REPO}@{KRAMA_REVISION[:8]} loaded in {time.time() - t0:.1f}s; {self.threads} decode threads of {self.intra}")

    def decode(self, pcm, base_ms):
        """Greedy CTC of `pcm` (float32, 16 kHz) whose first sample is `base_ms`
        on the connection clock -> (chars, cpu seconds)."""
        t = time.perf_counter()
        feats, mask = self.k.compute_logmel(pcm, **self.logmel)
        if feats.shape[1] == 0:
            return [], time.perf_counter() - t
        logits, emask = self.model.encoder_sess.run(["logits", "encoder_mask"],
                                                    {"input_features": feats, "feature_mask": mask})
        n = int(np.sum(emask[0]))
        am = np.argmax(logits[0, :n], -1)
        chars = kl.ctc_chars(am, n, len(pcm) / kl.SR * 1000, base_ms, self.tokens, self.k.FIRST_CLUSTER_ID)
        return chars, time.perf_counter() - t

    def new_vad(self):
        return Vad(self.vad)


class Vad:
    """Silero v6.2 (the app's model) on 512-sample frames with its 64-sample
    context, one connection's state."""

    def __init__(self, sess):
        self.sess = sess
        self.state = np.zeros((2, 1, 128), np.float32)
        self.ctx = np.zeros((1, 64), np.float32)
        self.sr = np.array(kl.SR, np.int64)

    def prob(self, frame):
        fr = frame[None, :]
        out, self.state = self.sess.run(None, {"input": np.concatenate([self.ctx, fr], 1), "state": self.state, "sr": self.sr})
        self.ctx = fr[:, -64:]
        return float(out[0, 0])


def intra_threads(env=None):
    """onnxruntime threads one decode uses (INTRA_THREADS, default 1). More
    makes one stream's decodes quicker (lower lag) at the cost of streams per
    vCPU (README, Sizing)."""
    env = os.environ if env is None else env
    v = (env.get("INTRA_THREADS") or "").strip()
    return int(v) if v.isdigit() and int(v) > 0 else 1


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

class Stream:
    """One connection's hearing: audio in, messages out (send). Decodes go to
    the shared pool; at most one per connection at a time, finals in order."""

    def __init__(self, models, send, decode=None, vad=None):
        self.models = models
        self.send = send
        self.decode = decode or models.decode
        self.vad = vad or models.new_vad()
        self.ep = kl.Endpointer()
        self.pcm = np.zeros(0, np.float32)
        self.pcm_from = 0                 # sample index of self.pcm[0]
        self.samples = 0                  # samples received
        self.vad_at = 0                   # samples fed to the VAD
        self.carry = b""                  # an odd byte
        self.utt = None                   # kl.Utterance under way
        self.n = 0
        self.lock = asyncio.Lock()
        self.pending = 0                  # finals waiting for the lock
        self.tasks = set()
        self.stats = dict(utts=0, decodes=0, skipped=0, ticks=0, cpu=0.0, finals_wait=0.0)

    @property
    def heard_ms(self):
        return self.samples / kl.SR * 1000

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
        while self.samples - self.vad_at >= kl.FRAME:
            a = self.vad_at - self.pcm_from
            p = self.vad.prob(self.pcm[a:a + kl.FRAME])
            self.vad_at += kl.FRAME
            for ev in self.ep.feed(p):
                self.on_event(ev)
            self.tick(self.vad_at / kl.SR * 1000)
        self.trim()

    def on_event(self, ev):
        if ev[0] == "start":
            self.n += 1
            self.utt = kl.Utterance(self.n, ev[1], next_tick_ms=ev[1] + kl.STEP_MS)
            self.stats["utts"] += 1
            return
        _, start, end, reason = ev
        u = self.utt
        self.utt = None
        if u is None:
            return
        self.pending += 1
        self.spawn(self.final(u, start, end, reason))

    def tick(self, now_ms):
        u = self.utt
        if u is None or now_ms < u.next_tick_ms:
            return
        at = u.next_tick_ms
        while u.next_tick_ms <= now_ms:
            u.next_tick_ms += kl.STEP_MS
        self.stats["ticks"] += 1
        if self.lock.locked() or self.pending or at - u.start_ms < kl.MIN_DECODE_MS:
            if at - u.start_ms >= kl.MIN_DECODE_MS:
                self.stats["skipped"] += 1
            return
        self.spawn(self.partial(u, at))

    def spawn(self, coro):
        t = asyncio.ensure_future(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)

    def audio(self, start_ms, end_ms):
        a = max(0, int(start_ms / 1000 * kl.SR) - self.pcm_from)
        b = max(a, int(end_ms / 1000 * kl.SR) - self.pcm_from)
        return self.pcm[a:b].copy()

    async def run_decode(self, pcm, base_ms):
        loop = asyncio.get_running_loop()
        chars, cpu = await loop.run_in_executor(self.models.pool if self.models else None, self.decode, pcm, base_ms)
        self.stats["decodes"] += 1
        self.stats["cpu"] += cpu
        return chars

    async def partial(self, u, at_ms):
        async with self.lock:
            if self.utt is not u:
                return
            chars = await self.run_decode(self.audio(u.start_ms, at_ms), u.start_ms)
        if self.utt is not u:
            return   # it ended meanwhile: its final says it all
        fresh = u.commit(chars, at_ms)
        if fresh:
            await self.send({"type": "committed", "utt": u.n, "text": kl.text_of(fresh),
                             "start_ms": round(fresh[0].start_ms), "end_ms": round(fresh[-1].end_ms)})
        held = [c for c in chars if c.start_ms <= at_ms - kl.EDGE_MS]
        if held:
            await self.send({"type": "partial", "utt": u.n, "text": u.held, "start_ms": round(u.start_ms),
                             "end_ms": round(held[-1].end_ms), "heard_ms": round(at_ms)})

    async def final(self, u, start_ms, end_ms, reason):
        t = time.perf_counter()
        try:
            async with self.lock:
                self.stats["finals_wait"] += time.perf_counter() - t
                chars = await self.run_decode(self.audio(start_ms, end_ms), start_ms)
        finally:
            self.pending -= 1
        text = kl.text_of(chars)
        if text:
            await self.send({"type": "final", "utt": u.n, "text": text, "start_ms": round(start_ms),
                             "end_ms": round(end_ms), "reason": reason})

    def trim(self):
        """Drop audio nobody will decode again."""
        keep_ms = self.heard_ms - kl.CAP_BACK_MS - kl.PAD_MS
        if self.utt is not None:
            keep_ms = min(keep_ms, self.utt.start_ms)
        if self.pending:
            return   # a final still needs its audio
        keep = max(0, int((keep_ms - KEEP_MS) / 1000 * kl.SR))
        if keep - self.pcm_from > kl.SR * 5:
            self.pcm = self.pcm[keep - self.pcm_from:]
            self.pcm_from = keep

    async def flush(self):
        for ev in self.ep.flush(self.heard_ms):
            self.on_event(ev)
        while self.tasks:
            await asyncio.gather(*list(self.tasks), return_exceptions=True)

    def summary(self):
        s = self.stats
        mean = s["cpu"] / s["decodes"] * 1000 if s["decodes"] else 0
        return (f"{self.heard_ms / 1000:.0f}s audio, {s['utts']} utterances, {s['decodes']} decodes "
                f"(mean {mean:.0f} ms, {s['cpu'] / max(1e-9, self.heard_ms / 1000):.2f} core/s), "
                f"{s['skipped']} of {s['ticks']} ticks skipped")


# ---------------------------------------------------------------- server

LIVE = {"n": 0}


def max_connections(env=None):
    env = os.environ if env is None else env
    v = (env.get("STT_MAX_CONNECTIONS") or "").strip()
    return int(v) if v.isdigit() and int(v) > 0 else 4


async def handle(ws, models):
    from urllib.parse import urlparse, parse_qs
    url = urlparse(ws.request.path)
    if url.path.rstrip("/") == "/speak" and tts_enabled():
        await handle_speak(ws, parse_qs(url.query))
        return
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

    st = Stream(models, send)
    log(f"open ({LIVE['n']} live)")
    try:
        await send({"type": "hello", "service": "krama-stt", "model": f"{KRAMA_REPO}@{KRAMA_REVISION[:8]}",
                    "langs": ["km"], "rate": kl.SR, "step_ms": kl.STEP_MS, "edge_ms": kl.EDGE_MS,
                    "max_utterance_s": kl.MAX_S})
        async for msg in ws:
            if isinstance(msg, bytes):
                st.write(msg)
                continue
            try:
                m = json.loads(msg)
            except ValueError:
                continue
            kind = m.get("type") if isinstance(m, dict) else None
            if kind in ("flush", "end"):
                await st.flush()
                await send({"type": "flushed"})
                if kind == "end":
                    await ws.close(code=1000)
                    break
    except Exception as e:   # a client's failure never reaches the serve loop
        log(f"connection error: {type(e).__name__}")
    finally:
        for t in list(st.tasks):
            t.cancel()
        LIVE["n"] -= 1
        log(f"closed after {time.time() - t0:.0f}s: {st.summary()} ({LIVE['n']} live)")


# ---------------------------------------------------------------- /speak (Fatiman-TTS-v2, TEST ONLY)
#
# TTS_ENABLE=1 adds a Haitian Creole voice (fatiman_tts.py) beside the recogniser, loaded after it (a /speak
# socket's hello waits for it, up to TTS_WAIT_S). omni-stt's /speak protocol, streamed:
#   client connects  wss://host/speak[?voice=man3]            (same token as /listen)
#   server sends     {"type":"hello","lang":"ht","voices":[...],"voice":"man3","rate":24000,"model":...}
#   client sends     {"type":"speak","text":"...","voice":"female1","id":"7"}    voice, id optional
#   server sends     {"type":"sentence","id":"7","index":0}, then the audio as it is made: binary frames of
#                    24 kHz mono PCM16 (omni-stt's "bytes" is left out: the length is not known in advance), then
#                    {"type":"done","id":"7","voice":...,"sentences":1,"audio_ms":...,"first_audio_ms":...,"ms":...}
#                    {"type":"error","id":"7","detail":"..."}   (the socket stays open)
# Requests on one socket are spoken in order. TTS_MAX_CONNECTIONS (default 1) /speak sockets per instance,
# counted apart from /listen's. Nothing logs the text: per request only characters, audio and times.

SPEAK_MAX_CHARS = 2000
CLOSE_UNAVAILABLE = 4503
TTS = {"model": None, "state": "none", "live": 0}
TTS_READY = None   # asyncio.Event, made in main()
# Each live /speak request waits on its audio queue in a thread of its own; the default executor (cpus + 4) is too
# small once several rooms speak at once on a 4-vCPU instance.
SPEAK_POOL = __import__("concurrent.futures").futures.ThreadPoolExecutor(max_workers=64, thread_name_prefix="speak")


def tts_enabled(env=None):
    env = os.environ if env is None else env
    return env.get("TTS_ENABLE") == "1"


def tts_max_connections(env=None):
    env = os.environ if env is None else env
    v = (env.get("TTS_MAX_CONNECTIONS") or "").strip()
    return int(v) if v.isdigit() and int(v) > 0 else 1


def load_tts(loop):
    """In a thread after the recogniser is up: Fatiman, then wake the waiting /speak sockets."""
    import fatiman_tts
    TTS["state"] = "loading"
    try:
        TTS["model"] = fatiman_tts.Fatiman()
        TTS["state"] = "ready"
    except Exception as e:
        TTS["state"] = "failed"
        log(f"fatiman failed to load: {type(e).__name__}: {str(e)[:200]}")
    loop.call_soon_threadsafe(TTS_READY.set)


async def handle_speak(ws, query):
    import fatiman_tts
    from ht_numbers import spell_numbers
    if subject_for(ws.request.headers) is None:
        log("refused /speak: bad or missing token")
        await ws.close(code=CLOSE_UNAUTHORIZED, reason="unauthorized")
        return
    if TTS["live"] >= tts_max_connections():
        await ws.close(code=CLOSE_BUSY, reason="this instance's voice is busy")
        return
    TTS["live"] += 1
    try:
        try:
            await asyncio.wait_for(TTS_READY.wait(), timeout=float(os.environ.get("TTS_WAIT_S", "120")))
        except asyncio.TimeoutError:
            pass
        model = TTS["model"]
        if model is None:
            await ws.close(code=CLOSE_UNAVAILABLE, reason="the voice is not loaded")
            return
        default = (query.get("voice") or [fatiman_tts.DEFAULT_VOICE])[0]
        if default not in model.voices:
            default = next(iter(model.voices))
        await ws.send(json.dumps({"type": "hello", "lang": "ht", "voices": list(model.voices), "voice": default,
                                  "rate": model.rate, "model": f"{fatiman_tts.FATIMAN_REPO}@{fatiman_tts.FATIMAN_REVISION[:8]}",
                                  "testing_only": True}))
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
            q, stop = fatiman_tts.start_stream(model, spell_numbers(text), voice)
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
            if err is not None:
                await ws.send(json.dumps({"type": "error", "id": rid, "detail": type(err).__name__}))
            await ws.send(json.dumps({"type": "done", "id": rid, "voice": voice, "sentences": 1, "audio_ms": round(audio_ms),
                                      "first_audio_ms": round((first or 0) * 1000), "ms": round(ms)}))
            log(f"spoke {len(text)} chars in {voice}: audio {audio_ms / 1000:.2f}s, first {round((first or 0) * 1000)} ms, "
                f"rtf {ms / max(audio_ms, 1):.2f}, rss {rss_mb()} MB")
    except Exception as e:
        log(f"/speak error: {type(e).__name__}")
    finally:
        TTS["live"] -= 1


def rss_mb():
    try:
        with open("/proc/self/status") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) // 1024
    except OSError:
        pass
    return -1


def _cpu_seconds(pid="self"):
    try:
        with open(f"/proc/{pid}/stat") as fh:
            f = fh.read().rsplit(")", 1)[1].split()
        return (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return 0.0


def usage():
    """For benchmarks: CPU seconds used by this process and its live children, and the GPU's own counters."""
    import subprocess
    cpu = _cpu_seconds()
    try:
        for pid in os.listdir("/proc"):
            if pid.isdigit() and int(pid) != os.getpid():
                with open(f"/proc/{pid}/stat") as fh:
                    if fh.read().rsplit(")", 1)[1].split()[1] == str(os.getpid()):
                        cpu += _cpu_seconds(pid)
    except OSError:
        pass
    out = {"cpu_s": round(cpu, 2), "t": round(time.time(), 2), "cpus": os.cpu_count()}
    for exe in ("nvidia-smi", "/usr/local/nvidia/bin/nvidia-smi"):
        try:
            r = subprocess.run([exe, "--query-gpu=utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
                               capture_output=True, text=True, timeout=3)
            if r.returncode == 0 and r.stdout.strip():
                g = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")]
                out.update(gpu_util=int(g[0]), gpu_mem_mb=int(g[1]), gpu_mem_total_mb=int(g[2]))
                break
        except (OSError, ValueError, subprocess.TimeoutExpired):
            continue
    return out


def warmup(models):
    rng = np.random.default_rng(0)
    noise = (rng.standard_normal(kl.SR * 3) * 0.01).astype(np.float32)
    for _ in range(2):
        models.decode(noise, 0)
    models.new_vad().prob(noise[:kl.FRAME])


async def main():
    mode = auth_mode()
    if mode is None:
        raise SystemExit("[krama] set STT_TOKEN, STT_TOKEN_NONPROFIT or STT_SIGNING_KEY, or STT_OPEN=1 for an open test server")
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
                "service": "krama-stt", "model": f"{KRAMA_REPO}@{KRAMA_REVISION[:8]}", "langs": ["km"],
                "testing_only": True, "max_connections": max_connections(), "decode_threads": models.threads,
                "speak": {"state": TTS["state"], "voices": list(TTS["model"].voices) if TTS["model"] else [],
                          "rss_mb": rss_mb(), "live": TTS["live"], "max_connections": tts_max_connections(),
                          "engine": TTS["model"].stats() if TTS["model"] else None,
                          "usage": usage()} if tts_enabled() else None}) + "\n")
            resp.headers["Content-Type"] = "application/json"
            resp.headers["Cache-Control"] = "no-store"
            return resp
        return None

    port = int(os.environ.get("PORT", "8080"))
    global TTS_READY
    TTS_READY = asyncio.Event()
    async with websockets.serve(lambda ws: handle(ws, models), "0.0.0.0", port, max_size=MAX_FRAME_BYTES,
                                ping_interval=None, process_request=http):
        log(f"ready on :{port} ({mode}; up to {max_connections()} streams; started in {time.time() - t0:.1f}s)")
        if tts_enabled():
            import threading
            threading.Thread(target=load_tts, args=(asyncio.get_running_loop(),), daemon=True).start()
        await asyncio.Future()


SILERO_URL = "https://raw.githubusercontent.com/snakers4/silero-vad/v6.2/"
SILERO_SHA256 = "1a153a22f4509e292a94e67d6f9b85e8deb25b4988682b7e174c65279d8788e3"


def fetch():
    """Image build: the pinned krama snapshot (greedy files only) into KRAMA_DIR and Silero VAD v6.2 (the
    model Live Translation bundles, by hash) to SILERO_PATH, then one load and decode."""
    import hashlib
    import urllib.request
    from huggingface_hub import snapshot_download
    snapshot_download(KRAMA_REPO, revision=KRAMA_REVISION, allow_patterns=KRAMA_FILES, local_dir=KRAMA_DIR)
    onnx = urllib.request.urlopen(SILERO_URL + "src/silero_vad/data/silero_vad.onnx", timeout=60).read()
    if hashlib.sha256(onnx).hexdigest() != SILERO_SHA256:
        raise SystemExit("[krama] silero_vad.onnx is not v6.2's")
    with open(SILERO_PATH, "wb") as fh:
        fh.write(onnx)
    with open(os.path.join(os.path.dirname(SILERO_PATH), "LICENSE.silero-vad.txt"), "wb") as fh:
        fh.write(urllib.request.urlopen(SILERO_URL + "LICENSE", timeout=60).read())
    warmup(Models(threads=1))
    log("models fetched")


if __name__ == "__main__":
    if sys.argv[1:] == ["--fetch"]:
        fetch()
    elif sys.argv[1:] == ["--fetch-tts"]:
        import fatiman_tts
        fatiman_tts.fetch()
        fatiman_tts.Fatiman(threads=1)
    else:
        asyncio.run(main())
