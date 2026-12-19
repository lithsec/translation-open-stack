"""Fatiman-TTS-v2 (jsbeaudry, CC-BY-4.0), a Haitian Creole voice: fatiman = "<voice>".

Kyutai's Pocket TTS fine-tuned on 40 h of Kreyòl speech. It runs in its own
process and virtualenv (services/fatiman-tts/server.py: Pocket TTS needs numpy 2,
the stack pins 1.26); this engine is its client over that service's /speak
WebSocket, the protocol Live Translation's managed rooms use on the shared
low-resource GPU (services/lowres-gpu). scripts/run.sh starts the service when
Haitian Creole is served and FATIMAN=1 (the default when ht is served), and
hands its address to the server in FATIMAN_URL.

Voices: only the model's own stock voices. `fatiman = "female6"` in [ht] (the
default) or "man2": Live Translation's owner picked these two on 2026-12-13 for
pace (67 / 70 ms per character). The service spells digits as Kreyòl words
(the model reads digits poorly, its card says).

Each sentence is generated whole, then levelled and trimmed like every other
whole-sentence voice (its raw peak is 1 to 6 dB under the others'). On a GPU the
service batches up to TTS_SLOTS (16) sentences at once with CUDA graphs: 16
streams at a real-time factor of 0.49 or better on an L4 (2026-12-13).

Any failure (service down, full, a refused voice) returns None: the next voice
in [ht]'s chain (Coqui OpenBible, then MMS where it is loaded) speaks.
"""
import json
import os
import time
from urllib.parse import urlparse

from engines import register
from engines.base import Voice, RATE
from engines.common import peak_normalise, to_pcm16, trim_silence

STOCK_VOICES = ("female1", "female2", "female3", "female4", "female5", "female6", "man1", "man2", "man3")
DEFAULT_VOICE = "female6"
START = time.time()


@register
class Fatiman(Voice):
    name = "fatiman"
    title = "Fatiman-TTS-v2"
    lang_key = str            # fatiman = "female6" | "man2" | another stock voice the service loads
    priority = 25             # before Coqui (30) and MMS (50) in a chain without `voice = [...]`
    lock_policy = "none"      # an HTTP client; the service queues and batches
    licence = "CC-BY-4.0 (Fatiman-TTS-v2 by jsbeaudry, on Kyutai's Pocket TTS, CC-BY-4.0)"

    @classmethod
    def check_lang(cls, lang, value):
        if value not in STOCK_VOICES:
            return f"fatiman must be one of the model's own voices ({', '.join(STOCK_VOICES)}), got {value!r}"
        return None

    @classmethod
    def enabled(cls, ctx):
        """Only where scripts/run.sh started the service (or an operator pointed FATIMAN_URL at one)."""
        return bool(os.environ.get("FATIMAN_URL", "").strip()) and \
            any(cls.name in (e or {}) for lang, e in ctx.table.items() if lang in set(ctx.langs))

    def __init__(self, ctx):
        super().__init__(ctx)
        self.url = os.environ.get("FATIMAN_URL", "").strip().rstrip("/")
        self.token = os.environ.get("FATIMAN_TOKEN", "").strip()
        self.timeout = float(os.environ.get("FATIMAN_TIMEOUT_S", "20"))
        self.failures = 0

    def _ws_url(self, voice):
        u = urlparse(self.url)
        scheme = {"http": "ws", "https": "wss"}.get(u.scheme, u.scheme)
        return f"{scheme}://{u.netloc}{u.path}/speak?voice={voice}"

    def _health(self, timeout=3):
        import urllib.request
        u = urlparse(self.url)
        scheme = {"ws": "http", "wss": "https"}.get(u.scheme, u.scheme)
        with urllib.request.urlopen(f"{scheme}://{u.netloc}{u.path}/health", timeout=timeout) as r:
            return r.status == 200

    def load(self):
        try:
            import websockets.sync.client  # noqa: F401  (websockets >= 12, in the stack's pins)
        except Exception as e:
            print(f"[stack] Fatiman unavailable ({e}) — Haitian Creole keeps its other voices", flush=True)
            return
        self.available = True       # wait_ready() checks the service once every engine has loaded

    def wait_ready(self):
        """The service loads in ~10-40 s beside the stack's own models; wait for it before warm-up."""
        deadline = START + float(os.environ.get("FATIMAN_START_WAIT_S", "300"))
        while time.time() < deadline:
            try:
                if self._health():
                    print(f"[stack] Fatiman up at {self.url}", flush=True)
                    return
            except Exception:
                pass
            time.sleep(2)
        print(f"[stack] Fatiman not answering at {self.url} — Haitian Creole uses the next voice in its chain "
              "until it does", flush=True)

    def synthesise(self, text, lang):
        import numpy as np
        from websockets.sync.client import connect
        voice = self.setting(lang, DEFAULT_VOICE)
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else None
        chunks = []
        try:
            with connect(self._ws_url(voice), additional_headers=headers, open_timeout=5,
                         close_timeout=1, max_size=1 << 22) as ws:
                hello = json.loads(ws.recv(timeout=self.timeout))
                rate = int(hello.get("rate", RATE))
                ws.send(json.dumps({"type": "speak", "text": text, "voice": voice, "id": "1"}))
                while True:
                    msg = ws.recv(timeout=self.timeout)
                    if isinstance(msg, bytes):
                        chunks.append(msg)
                        continue
                    m = json.loads(msg)
                    if m.get("type") == "done":
                        break
                    if m.get("type") == "error":
                        raise RuntimeError(m.get("detail", "error"))
        except Exception as e:
            self.failures += 1
            if self.failures <= 3 or self.failures % 50 == 0:
                print(f"[stack] Fatiman {lang} failed ({type(e).__name__}: {e}) — next voice "
                      f"({self.failures} so far)", flush=True)
            return None
        if not chunks:
            return None
        pcm = np.frombuffer(b"".join(chunks), "<i2").astype("float32") / 32768.0
        return to_pcm16(trim_silence(peak_normalise(pcm), rate), rate)
