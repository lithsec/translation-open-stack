"""Oswald-ASR-0.6-V2 as omni-stt's recogniser (OMNI_CARD=oswald): a test-only
Haitian Creole recogniser for Live Translation's developer options.

jsbeaudry/Oswald-ASR-0.6-V2 is Qwen3-ASR-0.6B with a Haitian Creole LoRA merged
in, served through transformers (Qwen3ASRForConditionalGeneration). It hears
Haitian Creole only: a connection on this service may ask for words in `ht`
alone (server.py refuses anything else with 4400). Language ID, the VAD and
endpointing, auth and the protocol are omni-stt's own, unchanged.

TESTING ONLY. The weights are tagged Apache 2.0, but the card's training data
(radio, YouTube, OpenAI TTS output, audio Bibles) carries no stated rights, so
it is not cleared for a product (live-translation docs/decisions.md). Its
service is separate (deploy.sh oswald-build / oswald-deploy): transformers 5.x
does not sit beside the Coqui voices' pins in the omni-stt image.

Decoding as the 2026-12 church eval measured it (lithos-evals-church-
bidirectional eval/2026-12-ht-oswald): the assistant turn prefilled with
"language Haitian Creole<asr_text>", beam 4, max_new_tokens = max(16,
ceil(OSWALD_TPS x seconds)) with OSWALD_TPS 10 (the card's ~6 cut fast church
speakers off mid-sentence), and a phrase of 1-8 words repeated more than 3
times in a row collapsed to one copy. One utterance per generate call.

Nothing here logs audio or text: only counts and lengths.
"""
import math
import os
import time

REPO = "jsbeaudry/Oswald-ASR-0.6-V2"
# The snapshot the eval measured (refs/main on 2026-12-11). Pinned: a re-pushed
# main must not change what the test hears.
REVISION = "d5511c7c6b26c735576e0a314a78d37609a3b150"
CARD = "oswald"
LANGS = frozenset({"ht"})
PREFILL = "language Haitian Creole<asr_text>"


def is_card(card):
    return (card or "").strip().lower() == CARD


def tokens_per_s():
    try:
        v = float(os.environ.get("OSWALD_TPS", "10"))
    except ValueError:
        v = 10.0
    return v if v > 0 else 10.0


def token_cap(audio_s, tps=None):
    """max_new_tokens for an utterance this long."""
    return max(16, math.ceil((tps or tokens_per_s()) * audio_s))


def collapse_loops(text):
    """Any phrase of 1-8 words repeated more than 3 times in a row -> one copy.
    Returns (text, loops collapsed)."""
    ws = text.split()
    n = 0
    changed = True
    while changed:
        changed = False
        for size in range(1, 9):
            i = 0
            while i + size * 4 <= len(ws):
                k = 1
                while ws[i + k * size:i + (k + 1) * size] == ws[i:i + size]:
                    k += 1
                if k > 3:
                    ws = ws[:i + size] + ws[i + k * size:]
                    n += 1
                    changed = True
                i += 1
    return " ".join(ws), n


def fetch():
    """Image build: the pinned snapshot into HF_HOME."""
    from huggingface_hub import snapshot_download
    return snapshot_download(REPO, revision=REVISION)


class Oswald:
    """The engine omni-stt's Models holds where it would hold Omnilingual:
    transcribe_batch([(pcm16k float32, lang), ...]) -> [text, ...]."""

    def __init__(self, device):
        import torch
        from huggingface_hub import snapshot_download
        from transformers import AutoProcessor, Qwen3ASRForConditionalGeneration
        self.torch = torch
        self.device = device
        t0 = time.time()
        local = snapshot_download(REPO, revision=REVISION)
        self.proc = AutoProcessor.from_pretrained(local)
        # bf16 on a GPU, as the eval ran it (the weights are bf16 on disk); fp32 on
        # a CPU (the image build's load check).
        dtype = torch.bfloat16 if device.startswith("cuda") else torch.float32
        self.model = Qwen3ASRForConditionalGeneration.from_pretrained(local, dtype=dtype).to(device).eval()
        self.beams = max(1, int(os.environ.get("OSWALD_BEAMS", "4")))
        print(f"[stt] {REPO}@{REVISION[:8]} loaded in {time.time() - t0:.1f}s ({dtype}, beam {self.beams})",
              flush=True)

    def _one(self, pcm):
        torch = self.torch
        audio_s = len(pcm) / 16000
        conv = [[{"role": "user", "content": [{"type": "audio", "audio": pcm}]},
                 {"role": "assistant", "content": [{"type": "text", "text": PREFILL}]}]]
        inp = self.proc.apply_chat_template(conv, tokenize=True, return_dict=True, continue_final_message=True,
                                            sampling_rate=16000).to(self.device, self.model.dtype)
        cap = token_cap(audio_s)
        with torch.inference_mode():
            ids = self.model.generate(**inp, max_new_tokens=cap, num_beams=self.beams)
        gen = ids[:, inp["input_ids"].shape[1]:]
        raw = self.proc.decode(gen, return_format="transcription_only")[0].strip()
        text, loops = collapse_loops(raw)
        if loops or gen.shape[1] >= cap:
            # Lengths only, never the words (server.py guard_log's rule).
            print(f"[stt] oswald: {audio_s:.1f}s utterance, {gen.shape[1]}/{cap} tokens, {loops} loops collapsed",
                  flush=True)
        return text

    def transcribe_batch(self, items):
        out = []
        for pcm, lang in items:
            if lang not in LANGS:
                raise ValueError(f"Oswald hears Haitian Creole only, not {lang}")
            out.append(self._one(pcm))
        return out
