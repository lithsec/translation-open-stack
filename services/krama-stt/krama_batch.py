"""krama on a GPU for many live Khmer streams at once (KRAMA_ENGINE=batch, the only engine since 2026-12-14): one
bf16 model, every stream's re-decode gathered into batched forward passes.

The retired CPU engine (INT8 ONNX, one decode per thread) carried about one stream per 4 vCPU. The
PyTorch checkpoint (Nukthean/krama-asr-khmer, the same model: CER equal to INT8 within 0.1 point, eval
2026-12-krama-bf16) is overhead-bound on an L4 at batch 1 (~66 ms whatever the audio length), so the throughput is
in batching: every 0.5 s each live stream asks for a greedy decode of its utterance so far (and one at its end), and
this engine answers them together.

- One scheduler thread owns the model. Stream.run_decode (server.py) calls `decode(pcm, base_ms)` in a worker
  thread, which queues the request and waits. The scheduler takes everything queued (up to KRAMA_MAX_BATCH), runs
  one forward pass, and answers each with its characters. Requests that arrive during a pass make up the next one,
  so nothing waits on a timer.
- A batch is padded to a batch bucket (1, 2, 4, 8, 16, ...) and to a length bucket (KRAMA_LEN_BUCKETS seconds, the
  longest request's). Padding is exact for the real rows: log-mel zeroes frames past each row's length, the
  subsampling convolutions see zeros there either way, the Conformer's attention and its causal convolution never
  look at later frames, and the reader masks keys past each row's length (tests/test_krama_stt.py compares a padded
  batch with one decode of each row).
- KRAMA_CUDA_GRAPH=1 (default on CUDA): each (batch, length) bucket's pass is a captured CUDA graph, so a pass is
  a few launches instead of ~2,000 Python-issued kernels. Capture needs a pass without host syncs: `encode` below
  is krama_asr.KramaKhmerASR.encode with the attention mask built from tensors (HF's create_bidirectional_mask
  checks values on the host). The graphs share one memory pool.
- KRAMA_GRAPH_LAZY=1 (default): the graphs are captured AFTER the engine is ready, by the scheduler thread, one at
  a time whenever no decode is waiting (largest first, as before), and a bucket without its graph yet runs eager
  (exact either way). This takes the ~7 s of capture out of the cold start; a decode that arrives during a
  capture waits for it (~0.35 s), only in the first seconds of an instance's life. 0: all captured before ready.
- bf16: torch.autocast, as the eval measured (krama_asr.py keeps log-mel, the CTC head and the decoder in fp32).
- Memory: KRAMA_GPU_MEM_GB caps this process's CUDA allocations (torch.cuda.set_per_process_memory_fraction), so
  krama can share an L4 with another model. The cap holds the graphs' pool and the largest bucket's activations.

Nothing here logs audio or text.
"""
from __future__ import annotations

import hashlib
import os
import queue
import sys
import threading
import time
import types

import numpy as np

import krama_live as kl

# Nukthean/krama-asr-khmer at the revision the bf16 eval measured (2026-12-11).
PT_REPO = "Nukthean/krama-asr-khmer"
PT_REVISION = "1813eb4dbf20fb5f800aa99a1ea9523dd592b13a"
PT_FILES = ["model.safetensors", "config.json", "vocab.json", "krama_asr.py"]
# The model's own code, which this service runs: only these bytes, wherever they are (models.lock has the same).
PT_CODE_SHA256 = "a9af40fb1c4f3a9e8a7ab684321f5745cbd34b5a9e0d2e16b1455d1d65427a8a"
PT_DIR = os.environ.get("KRAMA_PT_DIR", "/opt/models/krama-pt")

DEFAULT_LEN_BUCKETS = (3.0, 6.0, 9.0, 12.5)
FIRST_CLUSTER_ID = 5


def _env_int(env, name, default):
    v = (env.get(name) or "").strip()
    return int(v) if v.isdigit() and int(v) > 0 else default


def _env_float(env, name, default):
    try:
        v = float((env.get(name) or "").strip())
        return v if v > 0 else default
    except ValueError:
        return default


def settings(env=None):
    """The engine's settings from the environment (README "krama on a GPU")."""
    env = os.environ if env is None else env
    max_batch = _env_int(env, "KRAMA_MAX_BATCH", 16)
    buckets = []
    b = 1
    while b < max_batch:
        buckets.append(b)
        b *= 2
    buckets.append(max_batch)
    lens = DEFAULT_LEN_BUCKETS
    raw = (env.get("KRAMA_LEN_BUCKETS") or "").strip()
    if raw:
        try:
            lens = tuple(sorted(float(x) for x in raw.split(",") if x.strip()))
        except ValueError:
            raise SystemExit("[krama] KRAMA_LEN_BUCKETS must be seconds, comma separated")
        if not lens or lens[0] <= 0:
            raise SystemExit("[krama] KRAMA_LEN_BUCKETS must be positive")
    return {
        "max_batch": max_batch,
        "batch_buckets": tuple(buckets),
        "len_buckets": lens,
        "cuda_graph": (env.get("KRAMA_CUDA_GRAPH") or "1").strip() != "0",
        "graph_lazy": (env.get("KRAMA_GRAPH_LAZY") or "1").strip() != "0",
        "bf16": (env.get("KRAMA_BF16") or "1").strip() != "0",
        "mem_gb": _env_float(env, "KRAMA_GPU_MEM_GB", 0.0),
    }


def bucket_of(n, buckets):
    """The smallest bucket that holds n, or None past the largest."""
    for b in buckets:
        if n <= b:
            return b
    return None


def load_krama_asr(model_dir):
    """The model's code as a module: KRAMA_CODE (the stack's image has it, apart from the weights) or the model
    directory's. Read once, and what was hashed is what runs."""
    path = os.environ.get("KRAMA_CODE") or os.path.join(model_dir, "krama_asr.py")
    with open(path, "rb") as fh:
        code = fh.read()
    if hashlib.sha256(code).hexdigest() != PT_CODE_SHA256:
        raise SystemExit(f"[krama] {path} is not the pinned krama_asr.py: refusing to run it")
    k = types.ModuleType("krama_asr")
    k.__file__ = path
    sys.modules["krama_asr"] = k
    exec(compile(code, path, "exec"), k.__dict__)
    return k


def encode(model, wav, wav_lens):
    """krama_asr.KramaKhmerASR.encode -> (logits [B, T, V] fp32, out_lens [B]), with the audio tower's attention
    mask made from tensors only (no host sync), so the pass can be captured in a CUDA graph. The mask is HF's:
    a key is seen when it is a real frame and 0 <= query - key < attention_context_left - 1 + 1 (context right 0)."""
    import torch
    at = model.audio_tower
    cfg = at.config
    feats, feat_mask = model.logmel(wav, wav_lens)
    hidden, out_mask = at.subsample_conv_projection(feats, feat_mask)
    pos_emb = at.rel_pos_enc(hidden)
    T = hidden.shape[1]
    idx = torch.arange(T, device=hidden.device)
    dist = idx[:, None] - idx[None, :]
    left, right = cfg.attention_context_left - 1, cfg.attention_context_right
    window = ((dist >= 0) & (dist < left)) | ((dist < 0) & (-dist < right))
    allowed = window[None, None] & out_mask[:, None, None, :].to(torch.bool)
    mask4 = torch.zeros(allowed.shape, dtype=hidden.dtype, device=hidden.device)
    mask4 = mask4.masked_fill(~allowed, torch.finfo(hidden.dtype).min)
    attn_mask = at._convert_4d_mask_to_blocked_5d(mask4)
    for layer in at.layers:
        hidden = layer(hidden, attention_mask=attn_mask, position_embeddings=pos_emb)
    h512 = model.embed_audio(at.output_proj(hidden))
    logits, _, _, out_lens = model.reader(h512, out_mask.to(torch.bool))
    return logits, out_lens


class _Req:
    __slots__ = ("pcm", "done", "argmax", "n", "err", "t_queued", "t_run")

    def __init__(self, pcm):
        self.pcm = pcm
        self.done = threading.Event()
        self.argmax = None
        self.n = 0
        self.err = None
        self.t_queued = time.perf_counter()
        self.t_run = 0.0


class KramaBatch:
    """One krama model and the scheduler that batches every stream's decodes. server.py Models hands `decode` to
    each Stream."""

    name = "batch"

    def __init__(self, model_dir=PT_DIR, device=None, env=None, log=print):
        t0 = time.time()
        phases = {}
        import torch
        self.torch = torch
        self.log = log
        self.cfg = settings(env)
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        phases["torch"] = time.time() - t0
        k = load_krama_asr(model_dir)
        phases["import"] = time.time() - t0 - sum(phases.values())
        if self.device == "cuda" and self.cfg["mem_gb"]:
            total = torch.cuda.get_device_properties(0).total_memory
            torch.cuda.set_per_process_memory_fraction(min(1.0, self.cfg["mem_gb"] * 2**30 / total))
        phases["cuda"] = time.time() - t0 - sum(phases.values())
        self.model, self.tokens = k.load_model(model_dir, device=self.device)
        self.model.eval()
        phases["model"] = time.time() - t0 - sum(phases.values())
        self.bf16 = self.cfg["bf16"] and self.device == "cuda"
        self.graphs = {}
        self.static = {}
        self.pool = None
        self.q = queue.Queue()
        self.stats = {"passes": 0, "decodes": 0, "rows": 0, "padded_rows": 0, "gpu_s": 0.0, "eager": 0, "max_batch_seen": 0,
                      "wait_ms_sum": 0.0}
        self.pending_graphs = []
        self.graphs_s = 0.0
        self._warm()
        phases["warm"] = time.time() - t0 - sum(phases.values())
        if self.device == "cuda" and self.cfg["cuda_graph"]:
            self.pending_graphs = self._graph_keys()
            if not self.cfg["graph_lazy"]:
                self._capture()
        self.load_s = time.time() - t0
        self.phases = {k_: round(v, 1) for k_, v in phases.items()}
        log("start: " + ", ".join(f"{k_} {v:.1f}s" for k_, v in self.phases.items()))
        mem = torch.cuda.memory_reserved() / 2**30 if self.device == "cuda" else 0
        lazy = f", {len(self.pending_graphs)} more captured once serving" if self.pending_graphs else ""
        log(f"{PT_REPO}@{PT_REVISION[:8]} on {self.device} ({'bf16' if self.bf16 else 'fp32'}) in {self.load_s:.1f}s; "
            f"{len(self.graphs)} CUDA graphs{lazy}; batch <= {self.cfg['max_batch']}; reserved {mem:.2f} GB")
        # Started last: it captures the pending graphs from here on.
        self.thread = threading.Thread(target=self._loop, name="krama-batch", daemon=True)
        self.thread.start()

    # ------------------------------------------------------------ passes

    def _autocast(self):
        return self.torch.autocast("cuda", dtype=self.torch.bfloat16, enabled=self.bf16, cache_enabled=False) \
            if self.device == "cuda" else self.torch.autocast("cpu", enabled=False)

    def _pass(self, wav, lens):
        with self.torch.inference_mode(), self._autocast():
            logits, out_lens = encode(self.model, wav, lens)
            return logits.argmax(-1).to(self.torch.int32), out_lens.to(self.torch.int32)

    def _warm(self):
        torch = self.torch
        L = int(self.cfg["len_buckets"][0] * kl.SR)
        wav = torch.zeros(1, L, device=self.device)
        wav[0].normal_(0, 0.01)
        for _ in range(2):
            self._pass(wav, torch.tensor([L], device=self.device))
        if self.device == "cuda":
            torch.cuda.synchronize()

    def _graph_keys(self):
        """Every (batch bucket, length bucket), largest first: the first capture sizes the shared pool."""
        return [(B, sec) for B in sorted(self.cfg["batch_buckets"], reverse=True)
                for sec in sorted(self.cfg["len_buckets"], reverse=True)]

    def _capture_one(self, B, sec):
        torch = self.torch
        L = int(sec * kl.SR)
        s = torch.cuda.Stream()
        s.wait_stream(torch.cuda.current_stream())
        wav = torch.zeros(B, L, device=self.device)
        lens = torch.full((B,), L, dtype=torch.long, device=self.device)
        with torch.cuda.stream(s):
            for _ in range(2):   # warm-up on the side stream, as torch.cuda.graphs asks
                self._pass(wav, lens)
        torch.cuda.current_stream().wait_stream(s)
        g = torch.cuda.CUDAGraph()
        # thread_local: another thread's CUDA call (the event loop's /info) can't invalidate this capture.
        with torch.cuda.graph(g, pool=self.pool, capture_error_mode="thread_local"):
            out = self._pass(wav, lens)
        if self.pool is None:
            self.pool = g.pool()
        self.static[(B, L)] = (wav, lens, out)
        self.graphs[(B, L)] = g

    def _capture(self):
        """Every pending graph now (KRAMA_GRAPH_LAZY=0: before the engine is ready)."""
        t0 = time.time()
        while self.pending_graphs:
            self._capture_one(*self.pending_graphs.pop(0))
        self.torch.cuda.synchronize()
        self.graphs_s = time.time() - t0
        self.log(f"captured {len(self.graphs)} CUDA graphs in {self.graphs_s:.1f}s")

    def _capture_next(self):
        """One pending graph, from the scheduler thread while no decode waits (KRAMA_GRAPH_LAZY=1)."""
        t = time.time()
        B, sec = self.pending_graphs.pop(0)
        try:
            self._capture_one(B, sec)
            self.torch.cuda.synchronize()
        except Exception as e:   # that bucket stays eager; the others still get theirs
            self.log(f"graph ({B}, {sec}s) not captured: {type(e).__name__}")
        self.graphs_s += time.time() - t
        if not self.pending_graphs:
            self.log(f"captured {len(self.graphs)} CUDA graphs in {self.graphs_s:.1f}s, while serving")

    def run_batch(self, pcms):
        """Greedy CTC argmax of each float32 16 kHz array: a list of (argmax int32 array, valid frames)."""
        torch = self.torch
        n = len(pcms)
        longest = max(len(p) for p in pcms)
        B = bucket_of(n, self.cfg["batch_buckets"])
        sec = bucket_of(longest / kl.SR, self.cfg["len_buckets"])
        if B is not None and sec is not None:
            L = int(sec * kl.SR)
        else:   # longer than the last bucket (or more rows than the largest batch): one exact eager pass
            B, L = n, longest
        key = (B, L)
        graph = self.graphs.get(key)
        if graph is not None:
            wav, lens, (am, ol) = self.static[key]
            wav.zero_()
            lens.fill_(L)   # rows past n: zeros of full length (any length would do: they are not read)
        else:
            wav = torch.zeros(B, L, device=self.device)
            lens = torch.full((B,), L, dtype=torch.long, device=self.device)
            self.stats["eager"] += 1
        host = np.zeros((n, L), np.float32)
        for i, p in enumerate(pcms):
            host[i, :len(p)] = p
        wav[:n].copy_(torch.from_numpy(host), non_blocking=False)
        lens[:n].copy_(torch.tensor([len(p) for p in pcms], dtype=torch.long))
        if graph is not None:
            graph.replay()
        else:
            am, ol = self._pass(wav, lens)
        am_h = am[:n].cpu().numpy()
        ol_h = ol[:n].cpu().numpy()
        self.stats["rows"] += n
        self.stats["padded_rows"] += B
        return [(am_h[i], int(ol_h[i])) for i in range(n)]

    # ------------------------------------------------------------ the scheduler

    def _loop(self):
        while True:
            if self.pending_graphs:
                try:
                    first = self.q.get_nowait()
                except queue.Empty:
                    self._capture_next()
                    continue
            else:
                first = self.q.get()
            batch = [first]
            while len(batch) < self.cfg["max_batch"]:
                try:
                    batch.append(self.q.get_nowait())
                except queue.Empty:
                    break
            t = time.perf_counter()
            try:
                out = self.run_batch([r.pcm for r in batch])
                for r, (am, n) in zip(batch, out):
                    r.argmax, r.n = am, n
            except Exception as e:   # every waiting stream hears of it; the scheduler carries on
                for r in batch:
                    r.err = e
            dt = time.perf_counter() - t
            st = self.stats
            st["passes"] += 1
            st["decodes"] += len(batch)
            st["gpu_s"] += dt
            st["max_batch_seen"] = max(st["max_batch_seen"], len(batch))
            for r in batch:
                st["wait_ms_sum"] += (t - r.t_queued) * 1000
                r.t_run = dt
                r.done.set()

    def decode(self, pcm, base_ms):
        """Greedy CTC of `pcm` (float32, 16 kHz) whose first sample is `base_ms` on the connection clock ->
        (chars, seconds this decode waited and ran). Blocks the calling worker thread, not the event loop."""
        t = time.perf_counter()
        if len(pcm) < kl.SR // 50:   # under 20 ms: nothing to hear
            return [], 0.0
        r = _Req(np.ascontiguousarray(pcm, dtype=np.float32))
        self.q.put(r)
        r.done.wait()
        if r.err is not None:
            raise r.err
        chars = kl.ctc_chars(r.argmax, r.n, len(pcm) / kl.SR * 1000, base_ms, self.tokens, FIRST_CLUSTER_ID)
        return chars, time.perf_counter() - t

    def info(self):
        st = dict(self.stats)
        st["gpu_s"] = round(st["gpu_s"], 2)
        st["mean_batch"] = round(st["decodes"] / st["passes"], 2) if st["passes"] else 0
        st["mean_wait_ms"] = round(st.pop("wait_ms_sum") / st["decodes"], 1) if st["decodes"] else 0
        st["queued"] = self.q.qsize()
        out = {"engine": "batch", "device": self.device, "bf16": self.bf16, "graphs": len(self.graphs),
               "graphs_pending": len(self.pending_graphs), "graphs_s": round(self.graphs_s, 1),
               "start_phases_s": getattr(self, "phases", {}),
               "max_batch": self.cfg["max_batch"], "len_buckets": list(self.cfg["len_buckets"]),
               "load_s": round(self.load_s, 1), "stats": st}
        if self.device == "cuda":
            out["torch_reserved_mb"] = round(self.torch.cuda.memory_reserved() / 2**20)
            out["torch_max_alloc_mb"] = round(self.torch.cuda.max_memory_allocated() / 2**20)
            out["mem_cap_gb"] = self.cfg["mem_gb"] or None
        return out


def fetch(model_dir=PT_DIR):
    """Image build: the pinned PyTorch snapshot into KRAMA_PT_DIR."""
    from huggingface_hub import snapshot_download
    snapshot_download(PT_REPO, revision=PT_REVISION, allow_patterns=PT_FILES, local_dir=model_dir)
