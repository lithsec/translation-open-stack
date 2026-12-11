"""Oswald-ASR-0.6-V2 (GGUF, llama.cpp) for krama-stt's Haitian Creole route (/listen?lang=ht): TEST ONLY.

jsbeaudry/Oswald-ASR-0.6-V2-GGUF (Q8_0 decoder + Q8_0 audio projector, pinned) served by a llama-server
subprocess on 127.0.0.1 (CPU), one utterance per request: the prompt is Qwen3-ASR's chat template with the
assistant turn prefilled "language Haitian Creole<asr_text>", greedy (llama.cpp has no beam search),
n_predict = max(16, ceil(OSWALD_TPS x seconds)) with OSWALD_TPS 10, and a phrase of 1-8 words repeated more
than 3 times in a row collapsed to one copy (as omni-stt's oswald.py). The llama.cpp build is pinned in the
Dockerfile (LLAMA_COMMIT); its server takes the media marker from LLAMA_MEDIA_MARKER (upstream randomises it).

Church CER (eval/2026-12-ht-oswald pieces set, 205 pieces): Q8_0 greedy 24.5 v fp16 beam-4 23.9 v fp16 greedy
24.4 (quantisation ~0.1; the rest is greedy); no loops, no cap hits. Speed (Q8_0, llama.cpp CPU, AVX2): real-time
factor ~0.22 on 4 vCPU of an AMD EPYC 7B12 (Cloud Build), ~0.37 on 2; about 1.7 GB resident. Testing only: the training data's rights are unstated
(live-translation docs/decisions.md#oswald-test-only). Nothing here logs audio or text.
"""
import base64
import io
import json
import math
import os
import subprocess
import time
import urllib.request
import wave

import numpy as np

REPO = "jsbeaudry/Oswald-ASR-0.6-V2-GGUF"
REVISION = "59d31beaedab5174f57afd159bf45c3f5249c461"
FILES = ["Oswald-ASR-0.6-V2-Q8_0.gguf", "mmproj-Oswald-ASR-0.6-V2-Q8_0.gguf"]
MARKER = "<__media__>"
PROMPT = ("<|im_start|>system\n<|im_end|>\n<|im_start|>user\n" + MARKER +
          "<|im_end|>\n<|im_start|>assistant\nlanguage Haitian Creole<asr_text>")
SR = 16000


def tokens_per_s(env=None):
    env = os.environ if env is None else env
    try:
        v = float(env.get("OSWALD_TPS", "10"))
    except ValueError:
        v = 10.0
    return v if v > 0 else 10.0


def token_cap(audio_s, tps=None):
    return max(16, math.ceil((tps or tokens_per_s()) * audio_s))


def collapse_loops(text):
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


def wav_b64(pcm):
    """float32 16 kHz -> base64 of a PCM16 WAV."""
    x = np.clip(pcm, -1.0, 1.0)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((x * 32767).astype("<i2").tobytes())
    return base64.b64encode(buf.getvalue()).decode()


def request_body(pcm):
    audio_s = len(pcm) / SR
    return {"prompt": {"prompt_string": PROMPT, "multimodal_data": [wav_b64(pcm)]},
            "n_predict": token_cap(audio_s), "temperature": 0, "top_k": 1, "cache_prompt": False}


def text_of(reply):
    raw = (reply.get("content") or "").replace("<|im_end|>", "").strip()
    return collapse_loops(raw)


def fetch(model_dir):
    """Image build: the pinned GGUF files into model_dir."""
    from huggingface_hub import hf_hub_download
    for f in FILES:
        hf_hub_download(REPO, f, revision=REVISION, local_dir=model_dir)


def rss_mb(pid):
    """Resident memory of process `pid` in MB (Linux /proc), or None."""
    try:
        with open(f"/proc/{pid}/status") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) // 1024
    except OSError:
        return None
    return None


class Oswald:
    """A llama-server subprocess and a blocking transcribe(pcm) -> text (call from a worker thread)."""

    def __init__(self, model_dir, binary="llama-server", threads=None, port=None, env=None):
        env = dict(os.environ if env is None else env)
        self.port = port or int(env.get("OSWALD_PORT", "8181"))
        t = (env.get("OSWALD_THREADS") or "").strip()
        self.threads = threads or (int(t) if t.isdigit() and int(t) > 0 else 4)
        env["LLAMA_MEDIA_MARKER"] = MARKER
        t0 = time.time()
        self.proc = subprocess.Popen(
            [binary, "-m", os.path.join(model_dir, FILES[0]), "--mmproj", os.path.join(model_dir, FILES[1]),
             "-t", str(self.threads), "--host", "127.0.0.1", "--port", str(self.port), "-c", "1024", "-np", "1",
             "--no-webui", "--log-disable"],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(600):
            if self.proc.poll() is not None:
                raise SystemExit(f"[oswald] llama-server exited ({self.proc.returncode})")
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=2)
                break
            except Exception:
                time.sleep(0.2)
        else:
            raise SystemExit("[oswald] llama-server never became healthy")
        self.loaded_s = time.time() - t0

    def transcribe(self, pcm):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/completion", json.dumps(request_body(pcm)).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            text, loops = text_of(json.load(r))
        if loops:
            print(f"[oswald] {len(pcm) / SR:.1f}s utterance: {loops} loops collapsed", flush=True)   # counts only
        return text

    def rss_mb(self):
        return rss_mb(self.proc.pid)

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
