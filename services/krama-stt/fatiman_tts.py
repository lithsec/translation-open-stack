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

Several streams at once (README "Several Haitian rooms on one L4"). TTS_DEVICE (cuda when there is one, else cpu)
and TTS_ENGINE:
  lock    (default) one model, one generation at a time; the others wait.
  copies  TTS_COPIES model instances in this process, one generation each (GIL- and launch-bound on an L4).
  procs   TTS_COPIES worker processes, each with its own model (no shared GIL).
  batch   one model; every live stream is stepped in one batched forward pass (fatiman_batch.py), up to
          TTS_SLOTS (8) at once, with TTS_CUDA_GRAPH=1 (default on cuda) replaying each step as a CUDA graph.

Extra voices (cloning): TTS_VOICE_DIR (default voices-extra/ beside this file) may hold more voices, each a
<name>.wav reference clip (about 10 s of one clean speaker, cut between words; encoded at load) or a
<name>.safetensors prompt state; TTS_VOICES may name them. Only clips with a licence that allows it and the
speaker's consent (the model card's rule); none are committed.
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


def extra_voice_dir(env=None):
    env = os.environ if env is None else env
    return env.get("TTS_VOICE_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "voices-extra")


VOICE_EXTS = (".safetensors", ".wav")


def extra_voices(env=None):
    d = extra_voice_dir(env)
    try:
        return sorted({os.path.splitext(f)[0] for f in os.listdir(d) if f.endswith(VOICE_EXTS)} - set(ALL_VOICES))
    except OSError:
        return []


def voice_path(dirname, name, env=None):
    """The voice's prompt: a pathlib.Path (Pocket TTS reads a str as a URL or a predefined voice name)."""
    from pathlib import Path
    if name in ALL_VOICES:
        return Path(dirname, "voices", name + ".safetensors")
    for ext in VOICE_EXTS:
        p = Path(extra_voice_dir(env), name + ext)
        if p.exists():
            return p
    return Path(extra_voice_dir(env), name + VOICE_EXTS[0])


def voices_wanted(env=None):
    env = os.environ if env is None else env
    raw = (env.get("TTS_VOICES") or "man3,female1,female6").replace(" ", "")
    known = set(ALL_VOICES) | set(extra_voices(env))
    out = [v for v in raw.split(",") if v in known]
    return out or [DEFAULT_VOICE]


def fetch(dirname=FATIMAN_DIR):
    """Image build: the pinned snapshot (weights, tokenizer, config template, the nine voices)."""
    from huggingface_hub import snapshot_download
    snapshot_download(FATIMAN_REPO, revision=FATIMAN_REVISION, local_dir=dirname,
                      allow_patterns=["model.safetensors", "tokenizer.json", "config.template.yaml", "voices/*",
                                      "README.md"])
    log("model fetched")


def _config(dirname):
    cfg = os.path.join(dirname, "fatiman-v2.yaml")
    if not os.path.exists(cfg) or not os.access(cfg, os.R_OK):
        cfg = os.path.join("/tmp", "fatiman-v2.yaml")
    with open(os.path.join(dirname, "config.template.yaml")) as fh:
        text = fh.read().replace("@MODEL_DIR@", dirname)
    with open(cfg, "w") as fh:
        fh.write(text)
    return cfg


def _load(dirname, names, device, quantize=False, env=None):
    """One model on `device` with the voices' prompt states, warmed up once."""
    from pocket_tts import TTSModel
    m = TTSModel.load_model(config=_config(dirname), quantize=quantize)
    m.to(device)
    vs = {v: m.get_state_for_audio_prompt(voice_path(dirname, v, env)) for v in names}
    for _ in m.generate_audio_stream(vs[names[0]], "Bonjou."):
        pass
    return m, vs


def _pcm16(chunk):
    import numpy as np
    a = chunk.detach().cpu().numpy().reshape(-1)
    return (np.clip(a, -1.0, 1.0) * 32767).astype("<i2").tobytes()


def _proc_worker(dirname, names, device, threads, tasks, results, stop, env):
    """TTS_ENGINE=procs: one model in its own process; (text, voice) in, PCM16 bytes / error text / None out."""
    import torch
    torch.set_num_threads(threads)
    model, voices = _load(dirname, names, device, env=env)
    results.put(("ready", model.sample_rate))
    while True:
        text, voice = tasks.get()
        try:
            for chunk in model.generate_audio_stream(voices[voice], text, stop=stop):
                results.put(("pcm", _pcm16(chunk)))
                if stop.is_set():
                    break
        except Exception as e:
            results.put(("error", f"{type(e).__name__}: {str(e)[:200]}"))
        results.put(("done", None))


class Fatiman:
    """The model(s), the voices' prompt states, and how concurrent generations share them (TTS_ENGINE)."""

    def __init__(self, dirname=FATIMAN_DIR, voices=None, threads=None, env=None):
        import torch
        env = os.environ if env is None else env
        threads = threads or int(env.get("TTS_THREADS", "1") or 1)
        torch.set_num_threads(threads)
        self.device = env.get("TTS_DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu")
        self.engine = env.get("TTS_ENGINE") or "lock"
        if self.engine not in ("lock", "copies", "procs", "batch"):
            raise ValueError(f"TTS_ENGINE must be lock, copies, procs or batch, not {self.engine!r}")
        copies = max(1, int(env.get("TTS_COPIES", "1") or 1)) if self.engine != "lock" else 1
        # TTS_QUANTIZE=1: Pocket TTS's dynamic int8 for attention and FFN (CPU only; slower on Cloud Run, README).
        self.quantized = env.get("TTS_QUANTIZE") == "1" and self.device == "cpu"
        names = voices or voices_wanted(env)
        self.threads, self.copies, self.batch, self.batches = threads, copies, None, []
        t0 = time.time()
        if self.engine == "procs":
            import multiprocessing as mp
            ctx = mp.get_context("spawn")
            self.workers = []
            for _ in range(copies):
                tasks, results, stop = ctx.Queue(), ctx.Queue(), ctx.Event()
                p = ctx.Process(target=_proc_worker, args=(dirname, names, self.device, threads, tasks, results, stop, dict(env)),
                                daemon=True)
                p.start()
                self.workers.append((p, tasks, results, stop))
            for p, _, results, _ in self.workers:
                kind, rate = results.get(timeout=600)
                self.rate = rate
            self.voices = {v: None for v in names}
        else:
            self.models = [_load(dirname, names, self.device, self.quantized, env) for _ in range(copies)]
            self.model, self.voices = self.models[0]
            self.rate = self.model.sample_rate
            if self.engine == "batch":
                import fatiman_batch
                graph = (env.get("TTS_CUDA_GRAPH") or ("1" if self.device.startswith("cuda") else "0")) == "1"
                slots = max(1, int(env.get("TTS_SLOTS", "8") or 8))
                # TTS_COPIES > 1 with batch: that many engines (model copies), each with TTS_SLOTS slots; a new
                # stream goes to the least busy. TTS_COPIES=N TTS_SLOTS=1 is "CUDA graphs per stream, no batching".
                self.batches = [fatiman_batch.BatchEngine(m, vs, slots=slots, cuda_graph=graph) for m, vs in self.models]
                self.batch = self.batches[0]
        self.free = queue.Queue()
        for i in range(copies):
            self.free.put(i)
        gpu = torch.cuda.get_device_name(0) if self.device.startswith("cuda") else "-"
        extra = f", {self.batch.slots} slots, cuda graphs {bool(self.batch.graphs)}" if self.batch else ""
        log(f"loaded in {time.time() - t0:.1f}s: voices {','.join(self.voices)}, device {self.device} ({gpu}), "
            f"engine {self.engine} x{copies}{extra}, {threads} torch thread(s), quantized {self.quantized}")

    def stats(self):
        out = {"engine": self.engine, "copies": self.copies, "device": self.device}
        if self.batch:
            steps = sum(b.stats["steps"] for b in self.batches)
            out.update(slots=self.batch.slots, cuda_graph=bool(self.batch.graphs), steps=steps,
                       rows=sum(b.stats["rows"] for b in self.batches),
                       step_ms=round(1000 * sum(b.stats["step_s"] for b in self.batches) / max(1, steps), 2),
                       capture_s=round(getattr(self.batch, "capture_s", 0.0), 1))
        return out

    def stream(self, text, voice, out, stop):
        """Generate `text` in `voice`, putting PCM16 bytes on `out` as they come, then None. Runs in a thread."""
        if self.batch is not None:
            min(self.batches, key=lambda b: b.live()).submit(voice, text, out, stop)
            return
        i = self.free.get()
        try:
            if self.engine == "procs":
                _, tasks, results, wstop = self.workers[i]
                wstop.clear()
                tasks.put((text, voice))
                while True:
                    if stop.is_set():
                        wstop.set()
                    try:
                        kind, val = results.get(timeout=0.5)
                    except queue.Empty:
                        continue
                    if kind == "done":
                        break
                    if kind == "error":
                        out.put(RuntimeError(val))
                    elif kind == "pcm" and not stop.is_set():
                        out.put(val)
            else:
                model, voices = self.models[i]
                for chunk in model.generate_audio_stream(voices[voice], text, stop=stop):
                    out.put(_pcm16(chunk))
                    if stop.is_set():
                        break
        except Exception as e:   # reported to the client as an error, never raised into the serve loop
            out.put(e)
        finally:
            self.free.put(i)
            out.put(None)


def start_stream(model, text, voice):
    """Start a generation; returns (queue, stop event). The queue gets PCM16 bytes, maybe an exception, then None."""
    q, stop = queue.Queue(), threading.Event()
    if model.batch is not None:
        model.stream(text, voice, q, stop)
    else:
        threading.Thread(target=model.stream, args=(text, voice, q, stop), daemon=True).start()
    return q, stop
