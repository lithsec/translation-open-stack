"""Fatiman-TTS-v2: a Haitian Creole voice, for fatiman-tts's /speak (server.py).

jsbeaudry/Fatiman-TTS-v2 (CC-BY-4.0) is Kyutai's Pocket TTS (French 24-layer model; code MIT, weights CC-BY-4.0)
fine-tuned on 40 h of Kreyol speech. It streams: audio comes in 80 ms frames (Mimi at 12.5 Hz, 24 kHz) while the
rest of the text is still being generated. Credit owed wherever it is used: "Fatiman-TTS-v2 by jsbeaudry
(CC-BY-4.0), based on Pocket TTS by Kyutai (CC-BY-4.0)" (README.md "Licence").

Voices: only the model's own stock voices (voices/*.safetensors, each made by the model's author from a consenting
speaker): TTS_VOICES, default female6,man2 (the owner's 2026-12-13 picks, for pace: 67 / 70 ms per character). No
cloned voices: this module loads nothing but the snapshot's own voices. The model has no rate control.

Numbers: the model reads digits poorly (its card), so server.py spells them out with omni-stt's Haitian speller
(ht_numbers.py, staged beside this file) before synthesis.

TTS_DEVICE (cuda when there is one, else cpu) and TTS_ENGINE:
  batch   (default on cuda) one model; every live stream is stepped in one batched forward pass (fatiman_batch.py),
          up to TTS_SLOTS (16) at once, with TTS_CUDA_GRAPH=1 (default on cuda) replaying each step as a CUDA graph.
          2026-12-13 on an L4: 16 streams at a real-time factor of 0.49 or better, first audio p90 ~0.2 s.
  lock    (default on cpu: tests, a laptop) one model, one generation at a time; the others wait.
TTS_THREADS (1) torch threads.
"""
import os
import queue
import threading
import time

FATIMAN_REPO = "jsbeaudry/Fatiman-TTS-v2"
FATIMAN_REVISION = "e61a0a645cd616dc52fb70ff684640a1cb506bd0"   # refs/main on 2026-12-12
FATIMAN_DIR = os.environ.get("FATIMAN_DIR", "/opt/models/fatiman")
ALL_VOICES = ("female1", "female2", "female3", "female4", "female5", "female6", "man1", "man2", "man3")
DEFAULT_VOICES = ("female6", "man2")
DEFAULT_VOICE = "female6"
RATE = 24000
ENGINES = ("batch", "lock")


def log(msg):
    print(f"[fatiman] {msg}", flush=True)


def voices_wanted(env=None):
    """TTS_VOICES, stock voices only (anything else is dropped); the defaults when none is left."""
    env = os.environ if env is None else env
    raw = (env.get("TTS_VOICES") or ",".join(DEFAULT_VOICES)).replace(" ", "")
    out = [v for v in raw.split(",") if v in ALL_VOICES]
    return out or list(DEFAULT_VOICES)


def voice_path(dirname, name):
    """The voice's prompt state: a pathlib.Path (Pocket TTS reads a str as a URL or a predefined voice name)."""
    from pathlib import Path
    if name not in ALL_VOICES:
        raise ValueError(f"{name!r} is not one of the model's own voices")
    return Path(dirname, "voices", name + ".safetensors")


def settings(env=None, cuda=False):
    env = os.environ if env is None else env
    engine = (env.get("TTS_ENGINE") or ("batch" if cuda else "lock")).strip()
    if engine not in ENGINES:
        raise ValueError(f"TTS_ENGINE must be one of {', '.join(ENGINES)}, not {engine!r}")
    slots = (env.get("TTS_SLOTS") or "").strip()
    graph = (env.get("TTS_CUDA_GRAPH") or ("1" if cuda else "0")).strip() == "1"
    threads = (env.get("TTS_THREADS") or "").strip()
    return {"engine": engine, "slots": int(slots) if slots.isdigit() and int(slots) > 0 else 16,
            "cuda_graph": graph and cuda, "threads": int(threads) if threads.isdigit() and int(threads) > 0 else 1}


def fetch(dirname=FATIMAN_DIR):
    """Image build: the pinned snapshot (weights, tokenizer, config template, the stock voices, the card)."""
    from huggingface_hub import snapshot_download
    snapshot_download(FATIMAN_REPO, revision=FATIMAN_REVISION, local_dir=dirname,
                      allow_patterns=["model.safetensors", "tokenizer.json", "config.template.yaml", "voices/*",
                                      "README.md"])
    log("model fetched")


def _config(dirname):
    cfg = os.path.join(dirname, "fatiman-v2.yaml")
    if not os.access(dirname, os.W_OK):
        cfg = os.path.join("/tmp", "fatiman-v2.yaml")
    with open(os.path.join(dirname, "config.template.yaml")) as fh:
        text = fh.read().replace("@MODEL_DIR@", dirname)
    with open(cfg, "w") as fh:
        fh.write(text)
    return cfg


def _pcm16(chunk):
    import numpy as np
    a = chunk.detach().cpu().numpy().reshape(-1)
    return (np.clip(a, -1.0, 1.0) * 32767).astype("<i2").tobytes()


class Fatiman:
    """The model, the voices' prompt states, and how concurrent generations share it (TTS_ENGINE)."""

    def __init__(self, dirname=FATIMAN_DIR, voices=None, env=None):
        import torch
        from pocket_tts import TTSModel
        env = os.environ if env is None else env
        self.device = env.get("TTS_DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu")
        self.cfg = settings(env, cuda=self.device.startswith("cuda"))
        self.engine = self.cfg["engine"]
        torch.set_num_threads(self.cfg["threads"])
        names = voices or voices_wanted(env)
        t0 = time.time()
        self.model = TTSModel.load_model(config=_config(dirname))
        self.model.to(self.device)
        self.voices = {v: self.model.get_state_for_audio_prompt(voice_path(dirname, v)) for v in names}
        for _ in self.model.generate_audio_stream(self.voices[names[0]], "Bonjou."):
            pass
        self.rate = self.model.sample_rate
        self.batch = None
        self.lock = threading.Lock()
        if self.engine == "batch":
            import fatiman_batch
            self.batch = fatiman_batch.BatchEngine(self.model, self.voices, slots=self.cfg["slots"],
                                                   cuda_graph=self.cfg["cuda_graph"])
        self.load_s = round(time.time() - t0, 1)
        gpu = torch.cuda.get_device_name(0) if self.device.startswith("cuda") else "-"
        extra = f", {self.batch.slots} slots, cuda graphs {bool(self.batch.graphs)}" if self.batch else ""
        log(f"loaded in {self.load_s}s: voices {','.join(self.voices)}, device {self.device} ({gpu}), "
            f"engine {self.engine}{extra}")

    def stats(self):
        out = {"engine": self.engine, "device": self.device, "load_s": self.load_s}
        if self.batch:
            b = self.batch
            out.update(slots=b.slots, cuda_graph=bool(b.graphs), steps=b.stats["steps"], rows=b.stats["rows"],
                       live=b.live(), step_ms=round(1000 * b.stats["step_s"] / max(1, b.stats["steps"]), 2),
                       capture_s=round(getattr(b, "capture_s", 0.0), 1))
        return out

    def _stream_locked(self, text, voice, out, stop):
        try:
            with self.lock:
                for chunk in self.model.generate_audio_stream(self.voices[voice], text, stop=stop):
                    out.put(_pcm16(chunk))
                    if stop.is_set():
                        break
        except Exception as e:   # reported to the client as an error, never raised into the serve loop
            out.put(e)
        finally:
            out.put(None)

    def start(self, text, voice):
        """Start a generation; returns (queue, stop event). The queue gets PCM16 bytes, maybe an exception, then
        None."""
        q, stop = queue.Queue(), threading.Event()
        if self.batch is not None:
            self.batch.submit(voice, text, q, stop)
        else:
            threading.Thread(target=self._stream_locked, args=(text, voice, q, stop), daemon=True).start()
        return q, stop
