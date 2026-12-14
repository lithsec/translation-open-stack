"""The Lao stream on a GPU for many live streams at once (LAO_ENGINE=batch): one copy of the ONNX graphs on CUDA,
every stream's next chunk gathered into batched encoder runs, and greedy decoding batched across them.

The CPU engine (fc_stream.Stream as it is) runs one encoder call and one Python greedy loop per stream per 1.12 s
chunk, and carries about 4 streams per vCPU. Here each stream's chunk step (fc_stream.Stream._run_chunk: the
encoder on that chunk's mel frames with the stream's caches, then greedy RNN-T over its new encoder frames) is a
request to one scheduler thread, the way krama_batch.py batches krama's re-decodes:

- BatchStream._run_chunk queues (first?, mel frames, caches, last token, decoder state, frame number) and waits; it
  runs in server.py's worker thread for that connection, so the event loop never blocks.
- The scheduler takes everything queued (up to LAO_MAX_BATCH) and groups it by graph: a stream's first chunk runs
  encoder-first.onnx (105 mel frames), every later chunk encoder.onnx (9 + 112). Each group is one encoder call,
  padded to a batch bucket (1, 2, 4, ... LAO_MAX_BATCH) so the GPU sees few shapes, all warmed at start. An
  utterance's last chunk is shorter: it is zero-padded to the full chunk with its true length in `length`, which
  gives the same encoder frames (within 5e-6; the attention masks past `length` and the convolutions are causal)
  but caches no later chunk may use, and none does (it is the stream's last, run by finish). Run at its own
  length, every tail was one more encoder call (~40 ms of kernel launches on an L4) per pass.
- Rows are independent: the exported graphs take a batch dim, and each row's cache_last_channel_len masks its own
  cache, so streams at different points (a cache of 14 frames beside one of 70) share a call. export_onnx.py's
  check holds batched rows to the one-row result.
- Then one greedy pass over every row of the batch (fc_stream.Model.greedy_batch): the decoder+joint runs once per
  frame and symbol step for all rows still emitting, with each stream's own blank penalty.
- Requests that arrive during a pass make the next one: nothing waits on a timer.

Text is the CPU engine's (greedy on the same graphs), up to float rounding in batched kernels: README "GPU engine".

Settings (environment): LAO_MAX_BATCH (32), LAO_DECODER_DEVICE (cuda: the decoder+joint on the GPU; cpu: on the
CPU, batched all the same), LAO_GPU_MEM_GB (onnxruntime's CUDA arena cap, so the engine can share an L4; unset: no
cap), LAO_TF32 (0: full fp32 matmuls, as the CPU; 1 lets the L4 use TF32), LAO_BATCH_WAIT_MS (0: a pass takes what
is queued; more holds a pass that long for more streams' chunks, which the tests use to force batches). With no CUDA (a Mac, CI) the engine
runs the same batches on the CPU, which is how the tests check it.

Nothing here logs audio or text.
"""
from __future__ import annotations

import os
import queue
import threading
import time

import numpy as np

import fc_stream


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
    """The engine's settings from the environment (README "GPU engine")."""
    env = os.environ if env is None else env
    max_batch = min(256, _env_int(env, "LAO_MAX_BATCH", 32))
    buckets = []
    b = 1
    while b < max_batch:
        buckets.append(b)
        b *= 2
    buckets.append(max_batch)
    dec = (env.get("LAO_DECODER_DEVICE") or "cuda").strip().lower()
    if dec not in ("cuda", "cpu"):
        raise SystemExit("[lao-stt] LAO_DECODER_DEVICE must be cuda or cpu")
    return {
        "max_batch": max_batch,
        "batch_buckets": tuple(buckets),
        "decoder_device": dec,
        "mem_gb": _env_float(env, "LAO_GPU_MEM_GB", 0.0),
        "tf32": (env.get("LAO_TF32") or "0").strip() == "1",
        "wait_ms": min(200.0, _env_float(env, "LAO_BATCH_WAIT_MS", 0.0)),
    }


def bucket_of(n, buckets):
    """The smallest bucket that holds n (n itself past the largest)."""
    for b in buckets:
        if n <= b:
            return b
    return n


class _Req:
    __slots__ = ("first", "x", "cache", "last", "pred", "first_frame", "done", "out", "err", "t_queued")

    def __init__(self, first, x, cache, last, pred, first_frame):
        self.first, self.x, self.cache = first, x, cache
        self.last, self.pred, self.first_frame = last, pred, first_frame
        self.done = threading.Event()
        self.out = None
        self.err = None
        self.t_queued = time.perf_counter()


class BatchEngine:
    """The graphs on CUDA (or the CPU without one) and the scheduler that batches every stream's chunk steps.
    server.py Models hands each connection a BatchStream on it."""

    name = "batch"

    def __init__(self, model_dir, env=None, log=print):
        import onnxruntime as ort
        self.log = log
        self.cfg = cfg = settings(env)
        t0 = time.time()
        enc_p = dec_p = None
        self.device = "cpu"
        if "CUDAExecutionProvider" in ort.get_available_providers():
            if hasattr(ort, "preload_dlls"):
                # The CUDA and cuDNN libraries come from pip's nvidia-* wheels (requirements-gpu.txt), not the image.
                ort.preload_dlls()
            opts = {"device_id": 0, "arena_extend_strategy": "kSameAsRequested",
                    "cudnn_conv_algo_search": "HEURISTIC", "use_tf32": "1" if cfg["tf32"] else "0"}
            if cfg["mem_gb"]:
                opts["gpu_mem_limit"] = str(int(cfg["mem_gb"] * 2**30))
            enc_p = [("CUDAExecutionProvider", opts), "CPUExecutionProvider"]
            dec_p = enc_p if cfg["decoder_device"] == "cuda" else ["CPUExecutionProvider"]
            self.device = "cuda"
        self.m = fc_stream.Model(model_dir, threads=1, providers=enc_p, dec_providers=dec_p)
        if self.device == "cuda" and self.m.enc.get_providers()[0] != "CUDAExecutionProvider":
            raise SystemExit("[lao-stt] LAO_ENGINE=batch: onnxruntime did not put the encoder on CUDA")
        self.dec_device = "cuda" if self.device == "cuda" and self.m.dec.get_providers()[0] == "CUDAExecutionProvider" else "cpu"
        self.q = queue.Queue()
        self.stats = {"passes": 0, "steps": 0, "enc_calls": 0, "padded_rows": 0, "enc_s": 0.0, "greedy_s": 0.0,
                      "max_batch_seen": 0, "wait_ms_sum": 0.0}
        self._warm()
        self.load_s = time.time() - t0
        self.thread = threading.Thread(target=self._loop, name="lao-batch", daemon=True)
        self.thread.start()
        log(f"batch engine on {self.device} (decoder+joint on {self.dec_device}) in {self.load_s:.1f}s; "
            f"batch <= {cfg['max_batch']}, buckets {list(cfg['batch_buckets'])}; tf32 {'on' if cfg['tf32'] else 'off'}"
            + (f"; CUDA arena cap {cfg['mem_gb']:g} GB" if cfg["mem_gb"] and self.device == "cuda" else ""))

    # ------------------------------------------------------------ passes

    def _sizes(self, first):
        m = self.m
        i = 0 if first else 1
        return m.chunk[i] + m.pre_cache[i]

    def _fresh_cache(self, n):
        shp = self.m.cache_shapes
        return (np.zeros([n] + shp[0][1:], np.float32), np.zeros([n] + shp[1][1:], np.float32),
                np.zeros([n], np.int64))

    def _warm(self):
        """Every bucket of both full-chunk graphs once, so no shape is new under load, and the decoder+joint."""
        rng = np.random.default_rng(0)
        for first in (True, False):
            sess = self.m.enc_first if first else self.m.enc
            t = self._sizes(first)
            for b in self.cfg["batch_buckets"]:
                x = (rng.standard_normal((b, 80, t)) - 8).astype(np.float32)
                c = self._fresh_cache(b)
                sess.run(None, {"audio_signal": x, "length": np.full(b, t, np.int64), "cache_last_channel": c[0],
                                "cache_last_time": c[1], "cache_last_channel_len": c[2]})
        h = self.m.pred_hidden
        z = np.zeros((1, 1, h), np.float32)
        for b in self.cfg["batch_buckets"]:
            self.m.greedy_batch([np.zeros((512, 2), np.float32)] * b, [0] * b, [self.m.blank] * b, [(z, z)] * b)

    def _encode(self, reqs):
        """One encoder call over requests for one graph: per request (frames (512, n), caches), each copied out of
        the batch's buffers. A short (last) chunk is zero-padded to the full chunk, its length kept in `length`."""
        first = reqs[0].first
        t = max([self._sizes(first)] + [r.x.shape[2] for r in reqs])
        n = len(reqs)
        B = bucket_of(n, self.cfg["batch_buckets"])
        rows = reqs + [reqs[-1]] * (B - n)
        x = np.zeros((B, rows[0].x.shape[1], t), np.float32)
        for i, r in enumerate(rows):
            x[i, :, :r.x.shape[2]] = r.x[0]
        feed = {"audio_signal": x,
                "length": np.array([r.x.shape[2] for r in rows], np.int64),
                "cache_last_channel": np.concatenate([r.cache[0] for r in rows], 0),
                "cache_last_time": np.concatenate([r.cache[1] for r in rows], 0),
                "cache_last_channel_len": np.concatenate([r.cache[2] for r in rows], 0)}
        sess = self.m.enc_first if first else self.m.enc
        enc, enc_len, c1, c2, c3 = sess.run(None, feed)
        self.stats["enc_calls"] += 1
        self.stats["padded_rows"] += B - n
        out = []
        for i in range(n):
            k = int(enc_len[i])
            out.append((np.ascontiguousarray(enc[i, :, :k]),
                        (np.ascontiguousarray(c1[i:i + 1]), np.ascontiguousarray(c2[i:i + 1]), c3[i:i + 1].copy())))
        return out

    def run_batch(self, reqs):
        """Every request's chunk step: (encoder frames, caches, tokens, last, state), in order."""
        t0 = time.perf_counter()
        groups = {}
        for i, r in enumerate(reqs):
            # Longer than the graph's chunk cannot happen (fc_stream reads at most one chunk); run it alone if so.
            key = r.first if r.x.shape[2] <= self._sizes(r.first) else (r.first, r.x.shape[2], i)
            groups.setdefault(key, []).append(i)
        enc = [None] * len(reqs)
        for idx in groups.values():
            for i, o in zip(idx, self._encode([reqs[i] for i in idx])):
                enc[i] = o
        t1 = time.perf_counter()
        dec = self.m.greedy_batch([e[0] for e in enc], [r.first_frame for r in reqs], [r.last for r in reqs],
                                  [r.pred for r in reqs])
        t2 = time.perf_counter()
        self.stats["enc_s"] += t1 - t0
        self.stats["greedy_s"] += t2 - t1
        return [(e[0], e[1], d[0], d[1], d[2]) for e, d in zip(enc, dec)]

    # ------------------------------------------------------------ the scheduler

    def _loop(self):
        while True:
            batch = [self.q.get()]
            until = time.perf_counter() + self.cfg["wait_ms"] / 1000
            while len(batch) < self.cfg["max_batch"]:
                try:
                    left = until - time.perf_counter()
                    batch.append(self.q.get(timeout=left) if left > 0 else self.q.get_nowait())
                except queue.Empty:
                    break
            t = time.perf_counter()
            try:
                for r, o in zip(batch, self.run_batch(batch)):
                    r.out = o
            except Exception as e:   # every waiting stream hears of it; the scheduler carries on
                for r in batch:
                    r.err = e
            st = self.stats
            st["passes"] += 1
            st["steps"] += len(batch)
            st["max_batch_seen"] = max(st["max_batch_seen"], len(batch))
            for r in batch:
                st["wait_ms_sum"] += (t - r.t_queued) * 1000
                r.done.set()

    def step(self, first, x, cache, last, pred, first_frame):
        """One stream's chunk step, batched with whatever else is queued. Blocks the calling worker thread."""
        r = _Req(first, x, cache, last, pred, first_frame)
        self.q.put(r)
        r.done.wait()
        if r.err is not None:
            raise r.err
        return r.out

    def info(self):
        st = dict(self.stats)
        p = st["passes"]
        st["enc_s"] = round(st["enc_s"], 2)
        st["greedy_s"] = round(st["greedy_s"], 2)
        st["mean_batch"] = round(st["steps"] / p, 2) if p else 0
        st["mean_wait_ms"] = round(st.pop("wait_ms_sum") / st["steps"], 1) if st["steps"] else 0
        st["queued"] = self.q.qsize()
        return {"engine": "batch", "device": self.device, "decoder_device": self.dec_device,
                "max_batch": self.cfg["max_batch"], "tf32": self.cfg["tf32"], "mem_cap_gb": self.cfg["mem_gb"] or None,
                "load_s": round(self.load_s, 1), "stats": st}


class BatchStream(fc_stream.Stream):
    """fc_stream.Stream whose chunk steps go through a BatchEngine: everything else (features, snapshots, finish)
    is the CPU stream's own code."""

    def __init__(self, model, engine):
        super().__init__(model)
        self.engine = engine

    def _run_chunk(self, first, x):
        return self.engine.step(first, x, self.cache, self.last, self.pred, self.out_frames)
