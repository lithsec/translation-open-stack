"""Fatiman-TTS-v2 for several /speak sockets at once: one model, every live stream stepped in one batched forward pass.

Pocket TTS (pocket-tts 3.3.0) generates one 80 ms latent frame per step at batch 1, and its KV cache insists that
every row of a batch sits at the same position ("Linear cache offset must be identical across batch"). Streams in
different rooms start and stop at different times, so this module gives each stream a slot (a batch row) with its
own position:

- flow LM: one KV cache per layer, [2, SLOTS, FLOW_LEN, heads, dim], zero-filled, and one position per slot. The
  attention below writes each row's key/value at its own position and masks every key past it; RoPE uses the
  row's own position. A new stream copies its voice prompt into its row and runs its text prompt on that row
  alone (a batch-1 view), then joins the batched steps.
- Mimi decoder: the same for its 2-layer transformer (context 250); its convolutions keep per-row state already
  and are zeroed when a slot is reused.
- One step = flow LM + flow head + Mimi decode for all slots up to the highest live one (bucketed 1/2/4/8/...),
  then one copy to the host. With TTS_CUDA_GRAPH=1 each bucket's step is a captured CUDA graph, so a step is a
  few kernel launches instead of ~1,500 Python-issued ones.
- Text prompts: every stream that starts (or starts its next text chunk) before a step is prompted in one pass
  over the same slots, its tokens right-padded to PROMPT_LEN. That is exact: a row never attends to keys past its
  own position, and a step writes its position's key before attending, so the padding (and, in rows that are
  not being prompted, anything written past their position) is overwritten before any query can see it.

The text handling (sentence chunks, capitalisation, end-of-speech frames) is Pocket TTS's own, called as-is, and a
slot follows generate_audio_stream's rules: a fresh copy of the voice state per text chunk, at most
_estimate_max_gen_len frames, stop `frames_after_eos` frames after the first end-of-speech at or after frame 6.
"""
import math
import queue
import threading
import time

import torch
import torch.nn.functional as F

from pocket_tts.default_parameters import MAX_TOKEN_PER_CHUNK
from pocket_tts.models.text_chunking import prepare_text_prompt, split_into_best_sentences
from pocket_tts.modules import attention as pt_attention

_ORIG_ATTN_FORWARD = pt_attention.StreamingMultiheadAttention.forward
PROMPT_LEN = 64   # text tokens per prompt pass; Pocket TTS chunks text at MAX_TOKEN_PER_CHUNK (50)


def _rope_rows(q, k, pos, max_period):
    """RoPE as pocket_tts.modules.rope.apply_rope, with a position per row: q, k [B, T, H, D], pos [B, T]."""
    B, T, H, D = q.shape
    ds = torch.arange(D // 2, device=q.device, dtype=torch.float32)
    freqs = torch.exp(ds * (-math.log(max_period) * 2 / D))
    ts = pos.to(torch.float32).view(B, T, 1, 1)
    q = q.view(B, T, H, D // 2, 2)
    k = k.view(B, T, H, D // 2, 2)
    qr, qi, kr, ki = q[..., 0].float(), q[..., 1].float(), k[..., 0].float(), k[..., 1].float()
    rotr, roti = torch.cos(freqs * ts), torch.sin(freqs * ts)
    dtype = q.dtype
    qo = torch.stack([(qr * rotr - qi * roti).to(dtype), (qr * roti + qi * rotr).to(dtype)], dim=-1)
    ko = torch.stack([(kr * rotr - ki * roti).to(dtype), (kr * roti + ki * rotr).to(dtype)], dim=-1)
    return qo.view(B, T, H, D), ko.view(B, T, H, D)


def _slot_attn_forward(self, query, model_state, attn_mask=None):
    """StreamingMultiheadAttention.forward for slot states ({"slots": True, "cache", "pos"}); others unchanged."""
    state = None if model_state is None else model_state.get(self._module_absolute_name)
    if state is None or "slots" not in state:
        return _ORIG_ATTN_FORWARD(self, query, model_state, attn_mask=attn_mask)
    cache, start = state["cache"], state["pos"]            # [2, B, L, H, D], [B]
    b, t, _ = query.shape
    L = cache.shape[2]
    q, k, v = torch.unbind(self.in_proj(query).view(b, t, 3, self.num_heads, self.dim_per_head), dim=2)
    pos = start.view(-1, 1) + torch.arange(t, device=query.device, dtype=torch.long).view(1, -1)   # [B, T]
    q, k = _rope_rows(q, k, pos, self.rope.max_period)
    rows = torch.arange(b, device=query.device, dtype=torch.long).view(-1, 1).expand(b, t)
    at = pos.clamp(max=L - 1)
    cache[0].index_put_((rows, at), k)
    cache[1].index_put_((rows, at), v)
    pos_k = torch.arange(L, device=query.device, dtype=torch.long).view(1, 1, L)
    delta = pos.view(b, t, 1) - pos_k
    mask = delta >= 0
    if self.context is not None:
        mask = mask & (delta < self.context)
    x = F.scaled_dot_product_attention(q.transpose(1, 2), cache[0].transpose(1, 2), cache[1].transpose(1, 2),
                                       mask[:, None], dropout_p=0.0)
    return self.out_proj(x.transpose(1, 2).reshape(b, t, self.num_heads * self.dim_per_head))


pt_attention.StreamingMultiheadAttention.forward = _slot_attn_forward


def _attn_modules(module):
    return [(n, m) for n, m in module.named_modules() if isinstance(m, pt_attention.StreamingMultiheadAttention)]


class _Job:
    """One /speak request: its text chunks, spoken in order in one slot."""

    def __init__(self, model, voice_state, text, out, stop):
        self.voice_state, self.out, self.stop = voice_state, out, stop
        self.chunks = []
        for chunk in split_into_best_sentences(model.flow_lm.conditioner.tokenizer, text, MAX_TOKEN_PER_CHUNK,
                                               model.pad_with_spaces_for_short_inputs,
                                               remove_semicolons=model.remove_semicolons,
                                               append_terminal_punctuation=model.append_terminal_punctuation,
                                               capitalize_first_letter=model.capitalize_first_letter,
                                               replace_characters=model.replace_characters):
            prompt, guess = prepare_text_prompt(chunk, model.pad_with_spaces_for_short_inputs, model.remove_semicolons,
                                                model.append_terminal_punctuation, model.capitalize_first_letter,
                                                model.replace_characters)
            fae = model.model_recommended_frames_after_eos
            self.chunks.append((prompt, fae if fae is not None else guess + 2))
        self.step = 0
        self.max_len = 0
        self.fae = 0
        self.eos_step = None


class BatchEngine:
    """One Pocket TTS model serving up to `slots` generations at once from one thread."""

    def __init__(self, model, voices, slots=8, cuda_graph=False, buckets=None):
        self.model, self.voices = model, voices
        self.dev = next(model.flow_lm.parameters()).device
        fl, mimi = model.flow_lm, model.mimi
        self.slots = slots
        self.steps_per_latent = int(mimi.encoder_frame_rate / mimi.frame_rate)
        gen_max = model._estimate_max_gen_len(MAX_TOKEN_PER_CHUNK)
        self.flow_len = max(self._voice_len(s) for s in voices.values()) + PROMPT_LEN + gen_max + 8
        self.mimi_len = (gen_max + 2) * self.steps_per_latent
        self.flow_attn = _attn_modules(fl)
        self.mimi_attn = [(n, m) for n, m in _attn_modules(mimi) if n.startswith("decoder_transformer")]
        H, D = self.flow_attn[0][1].num_heads, self.flow_attn[0][1].dim_per_head
        dt = fl.dtype or torch.float32
        z = lambda *s, dtype=torch.float32: torch.zeros(*s, device=self.dev, dtype=dtype)   # noqa: E731
        self.flow_pos = z(slots, dtype=torch.long)
        self.flow_cache = {n: z(2, slots, self.flow_len, H, D, dtype=dt) for n, _ in self.flow_attn}
        mH, mD = self.mimi_attn[0][1].num_heads, self.mimi_attn[0][1].dim_per_head
        self.mimi_pos = z(slots, dtype=torch.long)
        self.mimi_cache = {n: z(2, slots, self.mimi_len, mH, mD) for n, _ in self.mimi_attn}
        from pocket_tts.modules.stateful_module import init_states
        conv = init_states(mimi, batch_size=slots, sequence_length=1)
        self.mimi_conv = {n: s for n, s in conv.items() if n.startswith(("decoder.", "upsample"))}
        self.active = z(slots, dtype=torch.long)
        self.inp = torch.full((slots, 1, fl.ldim), float("nan"), device=self.dev, dtype=dt)
        self.no_text = z(slots, 0, fl.dim, dtype=dt)
        self.no_latent = z(slots, 0, fl.ldim, dtype=dt)
        self.prompt_tok = z(slots, PROMPT_LEN, dtype=torch.long)
        self.out_lat = z(slots, 1, fl.ldim, dtype=dt)
        self.out_eos = z(slots, 1, dtype=torch.bool)
        self.out_audio = None
        self.jobs = [None] * slots
        self.pending = queue.Queue()
        self.n_live = 0   # submitted and not finished (read by Fatiman to pick the least busy engine)
        self.n_lock = threading.Lock()
        self.wake = threading.Event()
        self.buckets = sorted(set(buckets or [b for b in (1, 2, 4, 8, 12, 16, 24, 32) if b < slots] + [slots]))
        self.graphs, self.prompt_graphs = {}, {}
        self.stats = dict(steps=0, step_s=0.0, rows=0)
        if cuda_graph and self.dev.type == "cuda":
            self._capture()
        threading.Thread(target=self._loop, daemon=True, name="fatiman-batch").start()

    @staticmethod
    def _voice_len(state):
        for s in state.values():
            if "offset" in s:
                return int(s["offset"].view(-1)[0].item())
        raise ValueError("voice state has no offset")

    # ---------------------------------------------------------------- states (views of the slot buffers)
    def _flow_state(self, lo, hi):
        return {n: {"slots": True, "cache": self.flow_cache[n][:, lo:hi], "pos": self.flow_pos[lo:hi]}
                for n, _ in self.flow_attn}

    def _mimi_state(self, lo, hi):
        st = {n: {"slots": True, "cache": self.mimi_cache[n][:, lo:hi], "pos": self.mimi_pos[lo:hi]}
              for n, _ in self.mimi_attn}
        for n, s in self.mimi_conv.items():
            st[n] = {k: v[lo:hi] for k, v in s.items()}
        return st

    # ---------------------------------------------------------------- one batched step over slots [0, nb)
    def _step(self, nb):
        m, fl = self.model, self.model.flow_lm
        lat, eos = fl._sample_next_latent(self.inp[:nb], self.no_text[:nb], model_state=self._flow_state(0, nb),
                                          sampler_decode_steps=m.sampler_decode_steps, temp=m.temp,
                                          noise_clamp=m.noise_clamp, eos_threshold=m.eos_threshold)
        lat = lat[:, None, :]
        self.flow_pos[:nb] += self.active[:nb]
        audio = m.mimi.decode_from_latent(lat * fl.emb_std + fl.emb_mean, self._mimi_state(0, nb))
        self.mimi_pos[:nb] += self.active[:nb] * self.steps_per_latent
        self.out_lat[:nb].copy_(lat)
        self.out_eos[:nb].copy_(eos)
        if self.out_audio is None:
            self.out_audio = torch.zeros(self.slots, audio.shape[-1], device=self.dev)
        self.out_audio[:nb].copy_(audio[:, 0])
        self.inp[:nb].copy_(lat)

    def _prompt(self, nb, t=PROMPT_LEN):
        """Text prompt pass over slots [0, nb): positions are advanced by the caller, per prompted row."""
        m, fl = self.model, self.model.flow_lm
        fl._sample_next_latent(self.no_latent[:nb], fl.conditioner(self.prompt_tok[:nb, :t]),
                               model_state=self._flow_state(0, nb), sampler_decode_steps=m.sampler_decode_steps,
                               temp=m.temp, noise_clamp=m.noise_clamp, eos_threshold=m.eos_threshold)

    @torch.no_grad()
    def _capture(self):
        t0 = time.time()
        s = torch.cuda.Stream()
        s.wait_stream(torch.cuda.current_stream())
        with torch.cuda.stream(s):
            for nb in self.buckets:
                for _ in range(3):
                    self._step(nb)
                    self._prompt(nb)
        torch.cuda.current_stream().wait_stream(s)
        pool = None
        for nb in reversed(self.buckets):
            g = torch.cuda.CUDAGraph()
            with torch.cuda.graph(g, pool=pool):
                self._step(nb)
            pool = g.pool()
            self.graphs[nb] = g
            g = torch.cuda.CUDAGraph()
            with torch.cuda.graph(g, pool=pool):
                self._prompt(nb)
            self.prompt_graphs[nb] = g
        torch.cuda.synchronize()
        self.capture_s = time.time() - t0

    # ---------------------------------------------------------------- slots
    def _load_chunk(self, i, job):
        """Put the job's next text chunk in slot i: voice prompt, its text tokens, fresh Mimi state. Returns the
        token count; the text prompt itself runs in _prompt_rows."""
        m, fl = self.model, self.model.flow_lm
        text, fae = job.chunks.pop(0)
        voice = job.voice_state
        n = self._voice_len(voice)
        for name, _ in self.flow_attn:
            self.flow_cache[name][:, i, :n].copy_(voice[name]["cache"][:, 0, :n])
        self.flow_pos[i] = n
        prepared = fl.conditioner.prepare(text).to(self.dev)[0]
        tokens = int(prepared.shape[0])
        if tokens > PROMPT_LEN:
            raise ValueError(f"text chunk of {tokens} tokens (at most {PROMPT_LEN})")
        self.prompt_tok[i].zero_()
        self.prompt_tok[i, :tokens].copy_(prepared)
        self.mimi_pos[i] = 0
        for s in self.mimi_conv.values():
            for k, v in s.items():
                if k == "first":
                    v[i] = True
                else:
                    v[i].zero_()
        self.inp[i].fill_(float("nan"))
        self.active[i] = 1
        job.step, job.eos_step, job.fae = 0, None, fae
        job.max_len = m._estimate_max_gen_len(tokens)
        return tokens

    @torch.no_grad()
    def _prompt_rows(self, rows):
        """Load each slot's next chunk, then one text prompt pass for all of them."""
        loaded = {}
        for i in rows:
            try:
                loaded[i] = self._load_chunk(i, self.jobs[i])
            except Exception as e:   # reported to its socket, the engine keeps going
                self._finish(i, e)
        if not loaded:
            return
        nb = next(b for b in self.buckets if b > max(loaded))
        if nb in self.prompt_graphs:
            self.prompt_graphs[nb].replay()
        else:
            self._prompt(nb, max(loaded.values()))
        for i, tokens in loaded.items():
            self.flow_pos[i] += tokens

    def _finish(self, i, err=None):
        job = self.jobs[i]
        self.jobs[i] = None
        self.active[i] = 0
        with self.n_lock:
            self.n_live -= 1
        if err is not None:
            job.out.put(err)
        job.out.put(None)

    def submit(self, voice, text, out, stop):
        job = _Job(self.model, self.voices[voice], text, out, stop)
        with self.n_lock:
            self.n_live += 1
        self.pending.put(job)
        self.wake.set()

    def live(self):
        return self.n_live

    @torch.no_grad()
    def _loop(self):
        import numpy as np
        starting = []   # slots whose next text chunk needs its prompt before the next step
        while True:
            # admit waiting jobs into free slots (lowest first, so the bucket stays small)
            while not self.pending.empty() and None in self.jobs:
                job = self.pending.get()
                i = self.jobs.index(None)
                if job.stop.is_set() or not job.chunks:
                    with self.n_lock:
                        self.n_live -= 1
                    job.out.put(None)
                    continue
                self.jobs[i] = job
                starting.append(i)
            if starting:
                self._prompt_rows(starting)
                starting = []
            live = [i for i, j in enumerate(self.jobs) if j is not None]
            if not live:
                self.wake.wait(timeout=1.0)
                self.wake.clear()
                continue
            nb = next(b for b in self.buckets if b > max(live))
            t = time.perf_counter()
            try:
                if nb in self.graphs:
                    self.graphs[nb].replay()
                else:
                    self._step(nb)
                eos = self.out_eos[:nb, 0].cpu().numpy()
                audio = self.out_audio[:nb].cpu().numpy()
            except Exception as e:
                for i in live:
                    self._finish(i, e)
                continue
            self.stats["steps"] += 1
            self.stats["rows"] += len(live)
            self.stats["step_s"] += time.perf_counter() - t
            for i in live:
                job = self.jobs[i]
                if job.stop.is_set():
                    self._finish(i)
                    continue
                k = job.step
                if eos[i] and job.eos_step is None and k >= self.model._MIN_FRAMES_BEFORE_EOS:
                    job.eos_step = k
                done = job.eos_step is not None and k >= job.eos_step + job.fae
                if not done:
                    job.out.put((np.clip(audio[i], -1.0, 1.0) * 32767).astype("<i2").tobytes())
                    job.step += 1
                    done = job.step >= job.max_len
                if done:
                    if job.chunks and not job.stop.is_set():
                        self.active[i] = 0
                        starting.append(i)
                    else:
                        self._finish(i)
