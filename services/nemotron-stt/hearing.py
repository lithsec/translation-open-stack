"""Nemotron Speech Streaming English 0.6B (a cache-aware FastConformer with an RNN-T head), one turn of speech at a time.

A Turn gets audio as it comes and gives each word once: the model keeps its own state from chunk to chunk, hears no
audio twice and never takes back a token. It goes on with that state from turn to turn: begun afresh at each, it made a
quarter more errors (5.6% against 4.5% of 7,200 words). `delay_ms` is how much sound a chunk waits for: 160 or 560 (80 and 1120 are
there too). A word is in the list from its first piece; a later chunk may add letters or punctuation to the last one.
"""
import numpy as np

REPO = "nvidia/nemotron-speech-streaming-en-0.6b"
REVISION = "ebe59e5a817142986528bbbee5dba8db7b38ed50"
RATE = 16000
FRAME_S = 0.08                  # one step of the encoder
LOOKAHEAD = {80: 0, 160: 1, 560: 6, 1120: 13}


class Model:
    """One set of weights for every stream. Steps of several turns must not run at once (server.py has one thread)."""

    def __init__(self, path, delay_ms=160, device="cuda"):
        import torch
        from transformers import AutoModelForRNNT, AutoProcessor
        if delay_ms not in LOOKAHEAD:
            raise ValueError(f"the delay is one of {', '.join(map(str, LOOKAHEAD))} ms, not {delay_ms}")
        self.torch, self.delay_ms, self.look, self.device = torch, delay_ms, LOOKAHEAD[delay_ms], device
        self.processor = AutoProcessor.from_pretrained(path)
        self.processor.set_num_lookahead_tokens(self.look)
        self.model = AutoModelForRNNT.from_pretrained(path, dtype=torch.float32).to(device).eval()
        self.blank = self.model.config.blank_token_id
        self.silent = set(self.processor.tokenizer.all_special_ids) | {self.blank}
        p, mel = self.processor, self.processor.feature_extractor
        self.hop, self.half = mel.hop_length, mel.n_fft // 2
        self.first = p.num_samples_first_audio_chunk, p.num_mel_frames_first_audio_chunk
        self.later = p.num_samples_per_audio_chunk, p.num_mel_frames_per_audio_chunk

    def turn(self, before=None):
        """A new turn: in the stream of the turn `before`, or in one of its own."""
        return Turn(self, before)

    def features(self, audio, first):
        got = self.processor(audio, sampling_rate=RATE, is_streaming=True, is_first_audio_chunk=first, return_tensors="pt")
        return got.input_features[:, :(self.first if first else self.later)[1]].to(self.device, self.model.dtype)

    def encode(self, features, state):
        """Frames of the encoder for a chunk, after those in `state` (a dict it keeps its caches in)."""
        out = self.model.get_audio_features(input_features=features, cache=state.get("cache"),
                                            padding_cache=state.get("padding"), num_lookahead_tokens=self.look,
                                            use_cache=True, output_attention_mask=False)
        state["cache"], state["padding"] = out.cache, out.padding_cache
        return out.pooler_output[0]

    def decode(self, frames, state):
        """Greedy: [(frame, token)] of these frames."""
        torch, m, out = self.torch, self.model, []
        if "said" not in state:
            state["said"], state["lstm"] = self._next(self.blank, None)
        for i in range(frames.shape[0]):
            for _ in range(m.config.max_symbols_per_step):
                token = int(torch.argmax(m.joint(state["said"], frames[i][None, None])[0, 0]))
                if token == self.blank:
                    break
                out.append((i, token))
                state["said"], state["lstm"] = self._next(token, state["lstm"])
        return out

    def _next(self, token, lstm):
        d = self.model.decoder
        out, lstm = d.lstm(d.embedding(self.torch.tensor([[token]], device=self.device)), lstm)
        return d.decoder_projector(out), lstm

    def pieces(self, tokens):
        return self.processor.tokenizer.convert_ids_to_tokens(tokens)


class Turn:
    """`words`: [text, where its first and its last piece were heard (s), how much audio had to be there for that (s)],
    the newest last."""

    def __init__(self, model, before=None):
        self.model, self.words = model, []
        self.state = before.state if before else {}
        # What is still to be heard, and where in the stream it begins; mel frames and encoder frames taken.
        self.audio, self.base = (before.audio, before.base) if before else (np.zeros(0, np.float32), 0)
        self.mels, self.frames = (before.mels, before.frames) if before else (0, 0)
        self.begun = self.base + len(self.audio)                # the turn's start in the stream, in samples
        self.heard = 0.0                                        # seconds of the turn taken

    def feed(self, audio):
        self.audio = np.concatenate([self.audio, np.asarray(audio, np.float32)])

    def _wants(self):
        return self.model.later[0] if self.mels else self.model.first[0]

    def ready(self):
        return len(self.audio) >= self._wants()

    def step(self):
        """Hear the next chunk. From which word on `words` has changed, or None."""
        m, n, first = self.model, self._wants(), not self.mels
        chunk = self.audio[:n]
        with m.torch.inference_mode():
            frames = m.encode(m.features(chunk, first), self.state)
            tokens = m.decode(frames, self.state)
        self.heard = max(0.0, (self.base + n - self.begun) / RATE)
        self.mels += (m.first if first else m.later)[1]
        start = self.mels * m.hop - m.half          # where the next chunk's first mel frame looks from
        self.audio, self.base = self.audio[start - self.base:], start
        changed = self.add(tokens)
        self.frames += frames.shape[0]
        return changed

    def add(self, tokens):
        tokens = [(i, t) for i, t in tokens if t not in self.model.silent]
        changed = None
        for (i, _), piece in zip(tokens, self.model.pieces([t for _, t in tokens])):
            at, known = round((self.frames + i + 1) * FRAME_S - self.begun / RATE, 3), round(self.heard, 3)
            begins = piece.startswith("\u2581")
            if not self.words and self.begun and (at <= 0 or not begins):
                continue                    # the end of what the turn before said
            if begins or not self.words:
                self.words.append([piece.replace("\u2581", ""), at, at, known])
            else:
                word = self.words[-1]
                word[0], word[2], word[3] = word[0] + piece, at, known
            if changed is None:
                changed = len(self.words) - 1
        return changed
