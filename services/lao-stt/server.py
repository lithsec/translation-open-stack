#!/usr/bin/env python3
"""lao-stt: live Lao text from the FastConformer Lao streaming model on CPU (or, LAO_ENGINE=batch, many streams
batched on one GPU), for Live Translation's TEST-ONLY "Lao live test service" developer option.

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

# One BLAS/OpenMP thread, set before NumPy loads: the features' small matrix products gain nothing from more, and
# OpenBLAS's spinning workers (one per visible core: 8 on Cloud Run's 4 vCPU GPU instance) cost the batch engine
# ~0.6 of a core for one stream and ~2.8 cores for 8, enough for Cloud Run to refuse sockets past 8 (README, "GPU
# engine"). The CPU engine (1 vCPU) is unchanged by it.
for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402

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
# Onset reset (onset_settings): the most audio a stream may hear before a speech onset (it must lie inside KEEP_MS).
MAX_PREROLL_MS = 900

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
    """The Lao stream's ONNX graphs and Silero VAD. The CPU engine (the default): one onnxruntime thread per run (a
    chunk is small), streams run DECODE_THREADS at a time. The batch engine (LAO_ENGINE=batch, fc_batch.py): the
    graphs on a GPU, every stream's chunk steps batched by one scheduler; a worker thread per connection waits on
    it, so the pool is as large as the connections allowed."""

    def __init__(self, model_dir=MODEL_DIR, silero_path=SILERO_PATH, threads=None, engine=None, env=None):
        import onnxruntime as ort
        t0 = time.time()
        self.engine_name = engine or engine_name(env)
        self.engine = None
        if self.engine_name == "batch":
            import fc_batch
            self.engine = fc_batch.BatchEngine(model_dir, env=env, log=log)
            self.fc = self.engine.m
            threads = threads or max_connections(env) + 2
        else:
            self.fc = fc_stream.Model(model_dir, threads=1)
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        so.inter_op_num_threads = 1
        self.vad = ort.InferenceSession(silero_path, so, providers=["CPUExecutionProvider"])
        self.name = self.fc.cfg.get("model", "fastconformer-streaming-lao")
        self.onset = onset_settings(self.name)
        self.fc.blank_penalty = blank_penalty(self.name)
        self.fc.beam = final_beam()
        self.threads = threads or decode_threads()
        self.pool = ThreadPoolExecutor(max_workers=self.threads, thread_name_prefix="decode")
        log(f"{self.name} loaded in {time.time() - t0:.1f}s; {self.engine_name} engine; {self.threads} decode threads; onset reset "
            + (f"on (pre-roll {self.onset[0]} ms, gap {self.onset[1]} ms)" if self.onset else "off")
            + "; blank penalty " + ("{} / {} over {} frames".format(*self.fc.blank_penalty) if any(self.fc.blank_penalty) else "off")
            + "; final beam " + (str(self.fc.beam) if self.fc.beam > 1 else "off"))

    def new_stream(self):
        if self.engine is not None:
            import fc_batch
            return fc_batch.BatchStream(self.fc, self.engine)
        return fc_stream.Stream(self.fc)

    def info(self):
        return self.engine.info() if self.engine is not None else {"engine": "cpu"}


    def new_vad(self):
        return ep_mod.Vad(self.vad)


def engine_name(env=None):
    """LAO_ENGINE: "cpu" (the default: one stream's chunks at a time per decode thread) or "batch" (fc_batch.py:
    every stream's chunks batched on a GPU, for one L4 carrying many rooms)."""
    env = os.environ if env is None else env
    v = (env.get("LAO_ENGINE") or "cpu").strip().lower() or "cpu"
    if v not in ("cpu", "batch"):
        raise SystemExit(f"[lao-stt] LAO_ENGINE must be cpu or batch, not {v!r}")
    return v


def onset_settings(model_name, env=None):
    """(pre-roll ms, gap ms), or None for off: how a stream starts at a speech onset.

    Off (stock's default): a stream starts PAD_MS (100) before the endpointer's first speech frame, and the
    utterance's stream runs on through any pause inside it. On (a fine-tune's default, LAO_ONSET_RESET=auto): a
    stream starts LAO_PREROLL_MS before the first speech frame, and when speech starts again inside an open
    utterance after at least LAO_RESET_GAP_MS of non-speech, the stream so far is finished (its text kept, in the
    same utterance) and a fresh stream starts LAO_PREROLL_MS before the new onset. A fine-tune trained on clips
    that start right at speech then always hears an onset the way it was trained (README, "Onset reset").
    LAO_ONSET_RESET=1 / 0 forces it on / off."""
    env = os.environ if env is None else env
    mode = (env.get("LAO_ONSET_RESET") or "auto").strip().lower()
    if mode in ("0", "off", "false", "no"):
        return None
    if mode not in ("1", "on", "true", "yes") and "+" not in (model_name or ""):
        return None   # auto: on for a fine-tune (its model name carries "+<variant>"), off for stock

    def ms(key, default, lo, hi):
        v = (env.get(key) or "").strip()
        return max(lo, min(hi, int(v))) if v.isdigit() else default
    return ms("LAO_PREROLL_MS", 500, 0, MAX_PREROLL_MS), ms("LAO_RESET_GAP_MS", 800, 100, 60000)


def blank_penalty(model_name, env=None):
    """(every frame, first frames, frames) for fc_stream.Model.blank_penalty: nats off the blank logit in greedy.

    A fine-tune (its model name carries "+<variant>") drops the first syllables of an utterance: the right token is
    the runner-up behind blank over a stream's first second (lithos-training RESULTS-fc-lao-openings.md). Its default
    (LAO_BLANK_PENALTY=auto) is 1 nat on every frame and 3 over a stream's first 14 frames (1.12 s, its first chunk);
    stock's is off. (3 over 20 frames also restored the openings but stuttered on spoken years: README, "Openings".)
    LAO_BLANK_PENALTY=0 turns it off; LAO_BLANK_PENALTY=<every>,<first>,<frames> sets it."""
    env = os.environ if env is None else env
    v = (env.get("LAO_BLANK_PENALTY") or "auto").strip().lower()
    if v in ("0", "off", "false", "no"):
        return (0.0, 0.0, 0)
    if v in ("auto", "1", "on", "true", "yes"):
        if v == "auto" and "+" not in (model_name or ""):
            return (0.0, 0.0, 0)
        return (1.0, 3.0, 14)
    try:
        a, b, n = v.split(",")
        return (max(0.0, min(10.0, float(a))), max(0.0, min(10.0, float(b))), max(0, min(1000, int(n))))
    except ValueError:
        return (0.0, 0.0, 0)


def final_beam(env=None):
    """Beam width for an utterance's final (LAO_FINAL_BEAM; 0 or unset: greedy, as the live text). A beam of 8 over
    the finished utterance's encoder frames took about 1.3 CER points off everyday Lao (FLEURS) for the church
    fine-tune (lithos-training RESULTS-fc-lao-lm.md); stock's gain is in README, "Stock with the fixes"."""
    env = os.environ if env is None else env
    v = (env.get("LAO_FINAL_BEAM") or "0").strip()
    return max(0, min(16, int(v))) if v.isdigit() else 0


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
    """One utterance being heard: its stream and what has been sent. With the onset reset an utterance may be heard
    by several streams in turn (segments): the finished ones' tokens are kept in done_ids, each with its end time."""

    def __init__(self, n, start_ms, stream, base_ms=None):
        self.n = n
        self.start_ms = start_ms                      # the endpointer's start: what messages report
        self.stream = stream
        self.base_ms = start_ms if base_ms is None else base_ms   # the stream's first sample, connection ms
        self.fed = int(round(self.base_ms / 1000 * SR))   # connection sample the stream has up to
        self.done_ids: list[int] = []                 # finished segments' tokens
        self.done_end: list[float] = []               # their frame ends, connection ms
        self.done_segs: list = []                     # finished segments' (encoder frames, base_ms), final beam only
        self.n_committed = 0                          # tokens committed (done_ids + stream.ids)
        self.committed = ""                           # their text, as sent
        self.shown = ""                               # the last partial's text

    def tokens(self):
        """Every token of the utterance so far and each one's frame end in connection ms."""
        st = self.stream
        return (self.done_ids + list(st.ids),
                self.done_end + [self.base_ms + (f + 1) * fc_stream.OUT_FRAME_MS for f in st.frames])


class Conn:
    """One connection's hearing: audio in, messages out (send). The VAD and the endpointer run as audio arrives;
    the stream's work runs on the shared pool, one job at a time per connection, in order (a queue)."""

    def __init__(self, models, send, new_stream=None, vad=None, pool=None, onset="model"):
        self.models = models
        self.send = send
        self.new_stream = new_stream or models.new_stream
        self.vad = vad or models.new_vad()
        self.pool = pool if pool is not None else (models.pool if models else None)
        self.ep = ep_mod.Endpointer()
        # (pre-roll ms, gap ms) or None: onset_settings; "model" takes the loaded model's.
        self.onset = (models.onset if models is not None else None) if onset == "model" else onset
        self.quiet_ms = 0.0        # non-speech run before the current VAD frame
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
        self.stats = dict(utts=0, chunks=0, cpu=0.0, finals=0, resets=0)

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
            frame_ms = self.vad_at / SR * 1000
            p = self.vad.prob(self.pcm[a:a + ep_mod.FRAME])
            self.vad_at += ep_mod.FRAME
            evs = self.ep.feed(p)
            cap = any(ev[0] == "end" and ev[3] == "cap" for ev in evs)
            for ev in evs:
                self.on_event(ev, cap=cap)
            if self.ep.on:
                # Speech again inside an open utterance after a long enough pause: a fresh stream from here.
                if (self.onset and self.open_start is not None and not evs
                        and self.quiet_ms >= self.onset[1]):
                    self.put(("reset", frame_ms))
                self.quiet_ms = 0.0
            else:
                self.quiet_ms += ep_mod.FRAME_MS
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

    def on_event(self, ev, cap=False):
        if ev[0] == "start":
            self.n += 1
            self.open_start = ev[1]
            self.unfinished.append(ev[1])
            self.stats["utts"] += 1
            base = ev[1]
            if self.onset and not cap:
                # The endpointer's start is PAD_MS before the first speech frame; hear the pre-roll instead.
                base = max(0.0, ev[1] + ep_mod.PAD_MS - self.onset[0]) if ev[1] > 0 else 0.0
            self.put(("start", self.n, ev[1], base))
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
                    self.utt = Utt(job[1], job[2], self.new_stream(), job[3])
                elif job[0] == "reset":
                    await self._reset(job[1])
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
        if added:
            await self._emit(u)

    async def _emit(self, u):
        st = u.stream
        ids, ends = u.tokens()
        if not ids:
            return
        # Commit every token whose frame ends before the hold line; hold the rest for the final.
        k = u.n_committed
        while k < len(ids) and ends[k] <= u.start_ms + HOLD_FROM_MS:
            k += 1
        if k > u.n_committed:
            text = st.text_of(ids[:k])
            fresh = text[len(u.committed):] if text.startswith(u.committed) else ""
            if fresh:
                await self.send({"type": "committed", "utt": u.n, "text": fresh,
                                 "start_ms": round(ends[u.n_committed] - fc_stream.OUT_FRAME_MS),
                                 "end_ms": round(ends[k - 1])})
                u.committed = text
            u.n_committed = k
        whole = st.text_of(ids)
        if whole != u.shown:
            u.shown = whole
            await self.send({"type": "partial", "utt": u.n, "text": whole, "start_ms": round(u.start_ms),
                             "end_ms": round(ends[-1]), "heard_ms": round(u.base_ms + st.idx * 10)})

    def _finish_segment(self, u, end_s, keep_committed, beam=False):
        """Finish the utterance's current stream on its audio up to connection sample end_s (end_s at or before
        its start: no tokens; the audio must have been fed). Returns (ids, frame ends in ms). With keep_committed
        (a reset: the text goes on), tokens already committed never change: if the finish would rewrite one
        (rare), the tokens the stream had are kept instead. At an utterance's end the finish is the text of record,
        as it always was."""
        st = u.stream
        base_s = int(round(u.base_ms / 1000 * SR))
        ids0, frames0 = list(st.ids), list(st.frames)
        st.finish(max(0, end_s - base_s), beam=beam)
        ids, frames = list(st.ids), list(st.frames)
        held = max(0, u.n_committed - len(u.done_ids))   # this stream's tokens already committed
        if keep_committed and ids[:held] != ids0[:held]:
            ids, frames = ids0, frames0
        return ids, [u.base_ms + (f + 1) * fc_stream.OUT_FRAME_MS for f in frames]

    def _beam_segments(self, segs):
        """An utterance's finished segments re-decoded by the final beam: (ids, frame ends in connection ms)."""
        ids, ends = [], []
        for enc, base_ms in segs:
            for k, f in self.models.fc.beam_search(enc, self.models.fc.beam):
                ids.append(k)
                ends.append(base_ms + (f + 1) * fc_stream.OUT_FRAME_MS)
        return ids, ends

    async def _reset(self, onset_ms):
        """Speech starts again after a pause inside the utterance: finish its stream up to the new stream's start,
        keep that text in the utterance, and hear on with a fresh stream from the pre-roll before the onset."""
        u = self.utt
        if u is None or not self.onset:
            return
        new_base = max(u.base_ms, onset_ms - self.onset[0])
        cut = int(round(new_base / 1000 * SR))
        if u.fed < cut:
            self._feed(u, cut)
        ids, ends = await self._run(self._finish_segment, u, cut, True)
        u.done_ids += ids
        u.done_end += ends
        encs = getattr(u.stream, "encs", None)
        if encs and getattr(getattr(self.models, "fc", None), "beam", 0) > 1:
            # Kept for the utterance's final, which re-decodes every segment (live text stays greedy).
            u.done_segs.append((np.concatenate(encs, 1), u.base_ms))
        u.stream = self.new_stream()
        u.base_ms = new_base
        u.fed = int(round(new_base / 1000 * SR))
        self.stats["resets"] += 1
        await self._emit(u)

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
        ids, ends = await self._run(self._finish_segment, u, end_s, False, True)
        done_ids, done_end = u.done_ids, u.done_end
        if u.done_segs:
            # The final beam (LAO_FINAL_BEAM) re-decodes the earlier segments too: the final is the text of record.
            done_ids, done_end = await self._run(self._beam_segments, u.done_segs)
        # A cap can cut before a later segment began: tokens past the cut are heard again in the next utterance.
        done = [i for i, e in zip(done_ids, done_end) if e - fc_stream.OUT_FRAME_MS < end_ms]
        text = u.stream.text_of(done + ids).strip()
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
        return (f"{secs:.0f}s audio, {s['utts']} utterances, {s['resets']} onset resets, {s['chunks']} chunks, "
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
                "decode_threads": models.threads, "live": LIVE["n"], "engine": models.info(), "usage": usage(),
                "onset_reset": ({"preroll_ms": models.onset[0], "gap_ms": models.onset[1]} if models.onset else None),
                "blank_penalty": ({"every": models.fc.blank_penalty[0], "first": models.fc.blank_penalty[1],
                                   "first_frames": models.fc.blank_penalty[2]} if any(models.fc.blank_penalty) else None),
                "final_beam": models.fc.beam if models.fc.beam > 1 else None})
                + "\n")
            resp.headers["Content-Type"] = "application/json"
            resp.headers["Cache-Control"] = "no-store"
            return resp
        return None

    port = int(os.environ.get("PORT", "8080"))
    quiet_libraries()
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


def _cpu_seconds(pid="self"):
    try:
        with open(f"/proc/{pid}/stat") as fh:
            f = fh.read().rsplit(")", 1)[1].split()
        return (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return 0.0


def usage():
    """For benchmarks (bench.py --info): CPU seconds used by this process, and the GPU's own counters (krama-stt's)."""
    import subprocess
    out = {"cpu_s": round(_cpu_seconds(), 2), "t": round(time.time(), 2), "cpus": os.cpu_count()}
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
