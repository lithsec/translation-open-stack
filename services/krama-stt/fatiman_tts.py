"""Fatiman-TTS-v2: a Haitian Creole voice on CPU, for krama-stt's /speak (TEST ONLY: TTS_ENABLE=1).

jsbeaudry/Fatiman-TTS-v2 (CC-BY-4.0) is Kyutai's Pocket TTS (French 24-layer model; code MIT, weights CC-BY-4.0)
fine-tuned on 40 h of Kreyòl speech. It streams: audio comes in 80 ms frames (Mimi at 12.5 Hz, 24 kHz) while the
rest of the text is still being generated. Attribution owed if it is ever used: "Fatiman-TTS-v2 by jsbeaudry
(CC-BY-4.0), based on Pocket TTS by Kyutai (CC-BY-4.0)".

Voices: the nine the model ships (voices/*.safetensors, made from 7-10 s of a consenting speaker each):
female1-female6, man1-man3. A voice is a prompt state, computed once at load. The model has no rate control:
pace comes from the voice (68-90 ms per character on the 2026-12-12 screen).

Numbers: the model reads digits poorly (its card), so text is spelled out with omni-stt's Haitian speller
(ht_numbers.py, staged beside this file) before synthesis, as omni-stt's own voices do.

Threads: TTS_THREADS (default 1) torch threads. Pocket TTS already runs generation and decoding on two threads; on
a Mac, 1 torch thread gave a real-time factor of 0.24 against 0.55 with 2 and ~0.45 with 4.
"""
import os
import queue
import threading
import time

FATIMAN_REPO = "jsbeaudry/Fatiman-TTS-v2"
FATIMAN_REVISION = "e61a0a645cd616dc52fb70ff684640a1cb506bd0"   # refs/main on 2026-12-12
FATIMAN_DIR = os.environ.get("FATIMAN_DIR", "/opt/models/fatiman")
ALL_VOICES = ("female1", "female2", "female3", "female4", "female5", "female6", "man1", "man2", "man3")
DEFAULT_VOICE = "man3"   # with female1, the most accurate on the card
RATE = 24000


def log(msg):
    print(f"[fatiman] {msg}", flush=True)


def voices_wanted(env=None):
    env = os.environ if env is None else env
    raw = (env.get("TTS_VOICES") or "man3,female1,female6").replace(" ", "")
    out = [v for v in raw.split(",") if v in ALL_VOICES]
    return out or [DEFAULT_VOICE]


def fetch(dirname=FATIMAN_DIR):
    """Image build: the pinned snapshot (weights, tokenizer, config template, the nine voices)."""
    from huggingface_hub import snapshot_download
    snapshot_download(FATIMAN_REPO, revision=FATIMAN_REVISION, local_dir=dirname,
                      allow_patterns=["model.safetensors", "tokenizer.json", "config.template.yaml", "voices/*",
                                      "README.md"])
    log("model fetched")


class Fatiman:
    """The model, its voices' prompt states, and one generation at a time (Pocket TTS is not thread-safe)."""

    def __init__(self, dirname=FATIMAN_DIR, voices=None, threads=None):
        import torch
        from pocket_tts import TTSModel
        threads = threads or int(os.environ.get("TTS_THREADS", "1") or 1)
        torch.set_num_threads(threads)
        cfg = os.path.join(dirname, "fatiman-v2.yaml")
        if not os.path.exists(cfg) or not os.access(cfg, os.R_OK):
            cfg = os.path.join("/tmp", "fatiman-v2.yaml")
        with open(os.path.join(dirname, "config.template.yaml")) as fh:
            text = fh.read().replace("@MODEL_DIR@", dirname)
        with open(cfg, "w") as fh:
            fh.write(text)
        t0 = time.time()
        # TTS_QUANTIZE=1: Pocket TTS's dynamic int8 for attention and FFN (its doc: ~27% faster on x86, same WER).
        self.quantized = os.environ.get("TTS_QUANTIZE") == "1"
        self.model = TTSModel.load_model(config=cfg, quantize=self.quantized)
        self.rate = self.model.sample_rate
        self.voices = {v: self.model.get_state_for_audio_prompt(os.path.join(dirname, "voices", v + ".safetensors"))
                       for v in (voices or voices_wanted())}
        self.lock = threading.Lock()
        self.threads = threads
        for _ in self.model.generate_audio_stream(self.voices[next(iter(self.voices))], "Bonjou."):
            pass
        log(f"loaded in {time.time() - t0:.1f}s: voices {','.join(self.voices)}, {threads} torch thread(s), quantized {self.quantized}")

    def stream(self, text, voice, out, stop):
        """Generate `text` in `voice`, putting PCM16 bytes on `out` as they come, then None. Runs in a thread."""
        import numpy as np
        try:
            with self.lock:
                for chunk in self.model.generate_audio_stream(self.voices[voice], text, stop=stop):
                    a = chunk.detach().cpu().numpy().reshape(-1)
                    out.put((np.clip(a, -1.0, 1.0) * 32767).astype("<i2").tobytes())
                    if stop.is_set():
                        break
        except Exception as e:   # reported to the client as an error, never raised into the serve loop
            out.put(e)
        finally:
            out.put(None)


def start_stream(model, text, voice):
    """Start a generation thread; returns (queue, stop event)."""
    q, stop = queue.Queue(), threading.Event()
    threading.Thread(target=model.stream, args=(text, voice, q, stop), daemon=True).start()
    return q, stop
