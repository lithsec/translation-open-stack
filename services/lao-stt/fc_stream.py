"""The Lao FastConformer's own cache-aware stream, without PyTorch or NeMo.

LuoYiSULIXAY/fastconformer-streaming-lao (CC-BY-4.0; README.md, Licence) runs here as ONNX: export_onnx.py exports
its encoder (with its attention and convolution caches) and its RNN-T decoder+joint from the .nemo at image build.
This module is the model card's streaming.py `Streamer`, step for step: NumPy log-mel features (NeMo's
AudioToMelSpectrogramPreprocessor: pre-emphasis 0.97, 512-point STFT of a 400-sample Hann window every 160 samples,
80 mel bands, log(x + 2^-24), no normalisation), STABLE mel frames held back at the live edge, one encoder run per
complete chunk (1120 ms at look-ahead 1040 ms, the eval's [70,13]), greedy RNN-T (at most 10 symbols per frame).
On 100 FLEURS Lao clips its partials and finals equal NeMo's Streamer's, every one (README.md, Fidelity).

Two encoder graphs share one weights file: NeMo's export bakes the pre-encode drop (2 frames) into the graph, and a
stream's first chunk drops none, so the first chunk runs a graph exported with the drop set to 0.

Utterance ends (Stream.finish): the endpointer decides an utterance ended at `end`, a little after the audio the
stream has already run (up to 0.5 s of silence at a pause, up to 1 s at a 12 s cap). The stream goes back to its state
after the last chunk that lay wholly before `end` and finishes on the audio up to `end`, so its final is what a
stream fed exactly the utterance would give (the eval's F-stream fed each utterance's audio and nothing after).

Nothing here logs audio or text.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass

import numpy as np

STABLE = 3            # mel frames held back at the live edge (streaming.py)
MAX_SYMBOLS = 10      # the model's greedy max_symbols_per_step
OUT_FRAME_MS = 80     # one encoder output frame (8x subsampling of 10 ms mel frames)
BEAM_SYMBOLS = 3      # tokens a frame the final's beam search may emit
BEAM_PRUNE = 10.0     # nats behind the frame's best finished hypothesis: dropped
SNAPSHOTS = 4         # chunk states kept for finish(): 4 x 1.12 s covers a 1 s cap look-back


class Model:
    """The ONNX graphs, the tokens and the feature constants (model_dir, as export_onnx.py writes it)."""

    def __init__(self, model_dir, threads=1, providers=None, dec_providers=None):
        """providers: onnxruntime's for the encoder graphs (default the CPU); dec_providers: for the decoder+joint
        (default the encoder's). fc_batch.py passes CUDA's."""
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        so.inter_op_num_threads = 1
        # The arena keeps the largest shapes it has seen for good: off, memory stays at the weights plus one chunk.
        so.enable_cpu_mem_arena = False
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        p = providers or ["CPUExecutionProvider"]
        self.enc = ort.InferenceSession(os.path.join(model_dir, "encoder.onnx"), so, providers=p)
        self.enc_first = ort.InferenceSession(os.path.join(model_dir, "encoder-first.onnx"), so, providers=p)
        self.dec = ort.InferenceSession(os.path.join(model_dir, "decoder_joint.onnx"), so, providers=dec_providers or p)
        with open(os.path.join(model_dir, "stream.json"), encoding="utf-8") as fh:
            cfg = json.load(fh)
        self.cfg = cfg
        self.tokens = cfg["tokens"]
        self.blank = len(self.tokens)
        self.chunk = cfg["chunk_size"]                # mel frames: [first chunk, the rest]
        self.shift = cfg["shift_size"]
        self.pre_cache = cfg["pre_encode_cache_size"]
        self.cache_shapes = cfg["cache_shapes"]       # batch first: [1,17,70,512], [1,17,512,8]
        self.pred_hidden = cfg["pred_hidden"]
        lm = np.load(os.path.join(model_dir, "logmel.npz"))
        self.fb = lm["fb"].astype(np.float32)
        n_fft, win = int(lm["n_fft"]), int(lm["win"])
        w = np.zeros(n_fft, np.float32)
        off = (n_fft - win) // 2                      # torch.stft centres a shorter window in n_fft
        w[off:off + win] = lm["window"]
        self.window = w
        self.n_fft, self.hop = n_fft, int(lm["hop"])
        self.preemph = float(lm["preemph"])
        self.guard = float(lm["guard"])
        # Blank penalty (nats taken off the blank logit before greedy's argmax): (every frame, a stream's first
        # `frames` encoder frames, frames). Off by default; server.blank_penalty sets it for a fine-tune.
        self.blank_penalty = (0.0, 0.0, 0)
        # Beam width for an utterance's final (Stream.finish(beam=True)): 0 or 1 keeps greedy. The live text (commits,
        # partials) stays greedy; only the final is re-decoded, over the encoder frames the stream already has.
        self.beam = 0

    @property
    def chunk_ms(self):
        return self.chunk[1] * self.hop * 1000 // 16000

    def features(self, x, f0=0, f1=None):
        """Mel frames [f0, f1) of float32 16 kHz audio `x` -> (80, f1 - f0), exactly as NeMo computes them over
        the whole of `x` (frame i reads samples [160 i - 256, 160 i + 256); frames from len(x) // 160 on are 0)."""
        n = len(x)
        total = n // self.hop + 1
        f1 = total if f1 is None else min(f1, total)
        if f1 <= f0:
            return np.zeros((self.fb.shape[0], 0), np.float32)
        pad = self.n_fft // 2
        a = f0 * self.hop - pad                     # first sample frame f0 reads (may be < 0: zero padding)
        b = (f1 - 1) * self.hop - pad + self.n_fft  # one past the last sample frame f1 - 1 reads
        lo, hi = max(0, a), min(n, b)
        seg = x[lo:hi]
        y = np.empty(len(seg), np.float32)
        if len(seg):
            y[0] = x[lo] - self.preemph * x[lo - 1] if lo > 0 else x[0]
            y[1:] = seg[1:] - self.preemph * seg[:-1]
        y = np.concatenate([np.zeros(lo - a, np.float32), y, np.zeros(b - hi, np.float32)])
        idx = np.arange(self.n_fft)[None, :] + self.hop * np.arange(f1 - f0)[:, None]
        spec = np.fft.rfft(y[idx] * self.window, axis=1)
        power = (spec.real ** 2 + spec.imag ** 2).astype(np.float32)
        mel = np.log(self.fb @ power.T + self.guard).astype(np.float32)
        valid = n // self.hop
        if valid < f1:
            mel[:, max(0, valid - f0):] = 0.0
        return mel

    def greedy(self, enc, first_frame, last, state):
        """Greedy RNN-T over encoder frames `enc` (512, t). Returns ([(token id, output frame)], last, state)."""
        out = []
        tgt = np.zeros((1, 1), np.int32)
        one = np.ones(1, np.int32)
        every, onset, onset_frames = self.blank_penalty
        for t in range(enc.shape[1]):
            f = np.ascontiguousarray(enc[None, :, t:t + 1])
            # A fine-tune's blank wins too often, most of all over the first second of a stream (an opening's first
            # syllables): a smaller blank there (README, "Openings").
            pen = max(onset, every) if first_frame + t < onset_frames else every
            for _ in range(MAX_SYMBOLS):
                tgt[0, 0] = last
                logits, _, s1, s2 = self.dec.run(None, {
                    "encoder_outputs": f, "targets": tgt, "target_length": one,
                    "input_states_1": state[0], "input_states_2": state[1]})
                logits = logits.reshape(-1)
                if pen:
                    logits = logits.copy()
                    logits[self.blank] -= pen
                k = int(np.argmax(logits))
                if k == self.blank:
                    break
                out.append((k, first_frame + t))
                last, state = k, (s1, s2)
        return out, last, state

    def greedy_batch(self, encs, first_frames, lasts, states):
        """greedy() for several streams at once: frame t of every stream that has one goes through the decoder+joint
        as one batch, and each symbol step after it as one batch of the streams still emitting. The same rule per
        stream (argmax after the blank penalty at its own frame number, at most MAX_SYMBOLS a frame, the state moves
        only on a token), so each stream gets what greedy() gives it alone, up to the batch's float rounding.
        encs: [(512, t_i)], first_frames: [int], lasts: [int], states: [((1,1,h), (1,1,h))].
        Returns [(tokens, last, state)] in the same order."""
        n_rows = len(encs)
        outs = [[] for _ in range(n_rows)]
        lasts = list(lasts)
        s1 = [s[0] for s in states]
        s2 = [s[1] for s in states]
        every, onset, onset_frames = self.blank_penalty
        lens = [e.shape[1] for e in encs]
        for t in range(max(lens, default=0)):
            active = [i for i in range(n_rows) if t < lens[i]]
            frames = {i: encs[i][:, t] for i in active}
            pens = {i: np.float32(max(onset, every) if first_frames[i] + t < onset_frames else every) for i in active}
            for _ in range(MAX_SYMBOLS):
                if not active:
                    break
                n = len(active)
                logits, _, o1, o2 = self.dec.run(None, {
                    "encoder_outputs": np.ascontiguousarray(np.stack([frames[i] for i in active])[:, :, None]),
                    "targets": np.array([[lasts[i]] for i in active], np.int32),
                    "target_length": np.ones(n, np.int32),
                    "input_states_1": np.concatenate([s1[i] for i in active], 1),
                    "input_states_2": np.concatenate([s2[i] for i in active], 1)})
                lg = logits.reshape(n, -1)
                pen = np.array([pens[i] for i in active], np.float32)
                if pen.any():
                    lg = lg.copy()
                    lg[:, self.blank] -= pen
                ks = lg.argmax(1)
                still = []
                for j, i in enumerate(active):
                    k = int(ks[j])
                    if k == self.blank:
                        continue
                    outs[i].append((k, first_frames[i] + t))
                    lasts[i] = k
                    s1[i] = np.ascontiguousarray(o1[:, j:j + 1])
                    s2[i] = np.ascontiguousarray(o2[:, j:j + 1])
                    still.append(i)
                active = still
        return [(outs[i], lasts[i], (s1[i], s2[i])) for i in range(n_rows)]

    def beam_search(self, enc, beam):
        """RNN-T beam search over a whole stream's encoder frames `enc` (512, t), from a fresh decoder state.
        The hypotheses run as one batch through the decoder+joint. At most BEAM_SYMBOLS tokens a frame; hypotheses
        with the same tokens merge (log-sum). No blank penalty: every finished hypothesis takes exactly one blank a
        frame, so a per-frame penalty could not change which one wins. Returns [(token id, output frame)] of the best."""
        h = self.pred_hidden
        zero = np.zeros((1, 1, h), np.float32)
        # a hypothesis: (score, ids, frames, last token, state 1 (1,1,h), state 2 (1,1,h))
        hyps = [(0.0, (), (), self.blank, zero, zero)]
        for t in range(enc.shape[1]):
            f = enc[:, t:t + 1]
            ended = {}
            cur = hyps
            for sym in range(BEAM_SYMBOLS + 1):
                if not cur:
                    break
                n = len(cur)
                logits, _, s1, s2 = self.dec.run(None, {
                    "encoder_outputs": np.ascontiguousarray(np.broadcast_to(f[None], (n, f.shape[0], 1))),
                    "targets": np.array([[c[3]] for c in cur], np.int32),
                    "target_length": np.ones(n, np.int32),
                    "input_states_1": np.concatenate([c[4] for c in cur], 1),
                    "input_states_2": np.concatenate([c[5] for c in cur], 1)})
                lg = logits.reshape(n, -1).astype(np.float64)
                lp = lg - np.logaddexp.reduce(lg, axis=1, keepdims=True)
                nxt = []
                for i, (sc, ids, frs, last, st1, st2) in enumerate(cur):
                    b = sc + lp[i, self.blank]
                    old = ended.get(ids)
                    ended[ids] = (b if old is None else float(np.logaddexp(old[0], b)), ids, frs, last, st1, st2)
                    if sym < BEAM_SYMBOLS:
                        row = lp[i, :self.blank]
                        top = min(beam, len(row))
                        for k in np.argpartition(row, -top)[-top:]:
                            k = int(k)
                            nxt.append((sc + row[k], ids + (k,), frs + (t,), k, s1[:, i:i + 1], s2[:, i:i + 1]))
                best = max(v[0] for v in ended.values())
                cur = [c for c in sorted(nxt, key=lambda c: -c[0])[:beam] if c[0] > best - BEAM_PRUNE]
            hyps = sorted(ended.values(), key=lambda c: -c[0])[:beam]
        best = hyps[0]
        return list(zip(best[1], best[2]))

    def text(self, ids):
        """SentencePiece pieces joined, word marks as spaces, no leading space (NeMo's ids_to_text)."""
        return "".join(self.tokens[i] for i in ids).replace("▁", " ").lstrip(" ")


@dataclass
class _State:
    idx: int
    step: int
    out_frames: int
    cache: tuple
    last: int
    pred: tuple
    n_ids: int
    n_enc: int
    chunk_end: int      # the mel frame the chunk that led here read up to (exclusive)


class Stream:
    """One utterance's stream: push() audio, advance() after each push, read ids / frames / text; finish(end) at
    the utterance's end. A new utterance is a new Stream (streaming.py's reset())."""

    def __init__(self, model: Model):
        self.m = model
        self.audio = np.zeros(0, np.float32)
        self.idx = 0              # next mel frame to feed
        self.step = 0
        self.out_frames = 0       # encoder output frames so far (one per 80 ms)
        self.cache = (np.zeros(model.cache_shapes[0], np.float32), np.zeros(model.cache_shapes[1], np.float32),
                      np.zeros([1], np.int64))
        self.last = model.blank   # the prediction net starts from blank (blank_as_pad)
        self.pred = (np.zeros((1, 1, model.pred_hidden), np.float32), np.zeros((1, 1, model.pred_hidden), np.float32))
        self.ids: list[int] = []
        self.frames: list[int] = []   # each token's encoder output frame
        self.encs: list = []          # each chunk's encoder output (512, n), for a final's beam search
        self.snaps: list[_State] = [self._snap(0)]
        self.cpu = 0.0

    @property
    def text(self):
        return self.m.text(self.ids)

    def text_of(self, ids):
        return self.m.text(ids)

    def push(self, samples):
        samples = np.asarray(samples, np.float32)
        if len(samples):
            self.audio = np.concatenate([self.audio, samples]) if len(self.audio) else samples.copy()

    def _snap(self, chunk_end):
        return _State(self.idx, self.step, self.out_frames, self.cache, self.last, self.pred, len(self.ids),
                      len(self.encs), chunk_end)

    def _next_size(self):
        first = self.idx == 0
        return self.m.chunk[0 if first else 1], self.m.shift[0 if first else 1], self.m.pre_cache[0 if first else 1]

    def advance(self, final=False):
        """Run every chunk that is complete (with final=True the tail too). True if tokens were added."""
        if len(self.audio) < 1600 and not final:
            return False
        if not len(self.audio):
            return False
        m = self.m
        total = len(self.audio) // m.hop + 1
        usable = total if final else total - STABLE
        size, _, pre_n = self._next_size()
        if self.idx >= usable or (not final and self.idx + size > usable):
            return False
        f0 = max(0, self.idx - pre_n)
        feats = m.features(self.audio, f0, usable)
        n0 = len(self.ids)
        while self.idx < usable:
            size, shift, pre_n = self._next_size()
            first = self.idx == 0
            if self.idx + size > usable and not final:
                break
            chunk = feats[:, self.idx - f0:self.idx - f0 + size]
            pre = feats[:, max(0, self.idx - pre_n) - f0:self.idx - f0]
            if pre.shape[1] < pre_n:
                pre = np.concatenate([np.zeros((feats.shape[0], pre_n - pre.shape[1]), np.float32), pre], 1)
            x = np.ascontiguousarray(np.concatenate([pre, chunk], 1)[None])
            enc, self.cache, new, self.last, self.pred = self._run_chunk(first, x)
            n = enc.shape[1]
            if m.beam > 1:
                self.encs.append(enc)
            self.out_frames += n
            for k, fr in new:
                self.ids.append(k)
                self.frames.append(fr)
            end = min(self.idx + size, usable)
            self.idx += shift
            self.step += 1
            self.snaps.append(self._snap(end))
            if len(self.snaps) > SNAPSHOTS + 1:
                del self.snaps[1:-SNAPSHOTS]   # keep the start (an utterance shorter than the look-back)
        return len(self.ids) > n0

    def _run_chunk(self, first, x):
        """One chunk's mel frames x (1, 80, t) through the encoder (its first-chunk graph if first) and greedy:
        (encoder frames (512, n), the next caches, [(token id, output frame)], last token, decoder state).
        fc_batch.BatchStream runs the same step batched with other streams'."""
        m = self.m
        sess = m.enc_first if first else m.enc
        enc, enc_len, c1, c2, c3 = sess.run(None, {
            "audio_signal": x, "length": np.array([x.shape[2]], np.int64),
            "cache_last_channel": self.cache[0], "cache_last_time": self.cache[1],
            "cache_last_channel_len": self.cache[2]})
        n = int(enc_len[0])
        new, last, pred = m.greedy(enc[0, :, :n], self.out_frames, self.last, self.pred)
        return enc[0, :, :n], (c1, c2, c3), new, last, pred

    def finish(self, end_samples, beam=False):
        """The utterance ended at `end_samples` (from its first sample): back to the state after the last chunk
        that read only frames a stream fed exactly this audio would have read, then the tail. With beam (and the
        model's beam > 1) the tokens are then re-decoded by beam search over all the stream's encoder frames.
        Returns the text."""
        end_samples = max(0, min(int(end_samples), len(self.audio)))
        usable = end_samples // self.m.hop + 1 - STABLE
        keep = self.snaps[0]
        for s in self.snaps:
            if s.chunk_end <= usable:
                keep = s
        if keep.step != self.step:
            self.idx, self.step, self.out_frames = keep.idx, keep.step, keep.out_frames
            self.cache, self.last, self.pred = keep.cache, keep.last, keep.pred
            del self.ids[keep.n_ids:]
            del self.frames[keep.n_ids:]
            del self.encs[keep.n_enc:]
        self.audio = self.audio[:end_samples]
        self.advance(final=True)
        if beam and self.m.beam > 1 and self.encs:
            out = self.m.beam_search(np.concatenate(self.encs, 1), self.m.beam)
            self.ids = [k for k, _ in out]
            self.frames = [fr for _, fr in out]
        return self.text.strip()
