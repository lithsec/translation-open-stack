"""Live recognisers: Khmer through krama, Lao through FastConformer Lao, as Live
Translation hears them. Each runs beside the stack as its own service
(services/krama-stt, services/lao-stt; scripts/run.sh starts them) and both
speak krama-stt's /listen protocol: audio in as it is spoken; `committed`
(append-only text), `partial` and, at each pause of 0.5 s or at 12 s, the
`final` of that piece.

What they change: in a simultaneous room (?stream=1) whose speaker's language
is set to km or lo (not auto), the room streams its microphone to the service
and every `final` is translated and voiced as soon as it arrives
(rooms.handle_room, "live hearing"), instead of waiting for the stack's own
turn end (900 ms of quiet, up to 15 s). In Live Translation's church evals
that cut Khmer lag p90 from 21 s to 6.4 s at the same meaning level
(lithos-evals-church-bidirectional eval/2026-12-krama-live-km) and Lao from
25 s to 5.6 s at a meaning tie (lithos-evals eval/lo-km-batch-asr-1211).

They do not replace Omnilingual for whole utterances: heard one sentence at a
time, Omnilingual 7B is as good or better (Khmer 11.3% of characters wrong
against krama's 12.8%; Lao 27.9% against FastConformer's 29.3%, same eval). So
`asr` stays Omnilingual, and `krama = true` / `fclao = true` in a language's
table names the live recogniser. They can still be named as `asr` (transcribe()
below sends the utterance and flushes).

Licences: FastConformer Lao (LuoYiSULIXAY/fastconformer-streaming-lao) is
CC-BY-4.0. krama (Nukthean/krama-asr-khmer) says Apache-2.0, but two of its
training sets carry "research purposes only" notes: unclear, so
EDITION=commercial loads it only after the operator's own review
([licence_review], server/licences.py).

A failed or full service (close 4429) never silences a room: the stream
reports the failure, the room falls back to its own turns and recogniser, and
tries the service again LIVE_STT_RETRY_S (30) later.
"""
import json
import os
import queue
import threading
import time
from urllib.parse import urlparse

from engines import register
from engines.base import Recognizer

RATE = 16000


def _ws(url, path):
    u = urlparse(url.rstrip("/"))
    scheme = {"http": "ws", "https": "wss"}.get(u.scheme, u.scheme)
    return f"{scheme}://{u.netloc}{u.path}{path}"


class LiveStream:
    """One /listen socket for one room. feed() never blocks the caller (a sender
    thread writes); on_final(text, start_ms, end_ms) and on_fail(reason) are
    called from the receiver thread. Times are from the stream's first sample."""

    def __init__(self, url, token, lang, on_final, on_fail, connect_timeout=5.0):
        self.url, self.token, self.lang = url, token, lang
        self.on_final, self.on_fail = on_final, on_fail
        self.connect_timeout = connect_timeout
        self.out = queue.Queue()
        self.ws = None
        self.failed = None          # the reason, once failed
        self.closed = False
        self.samples = 0            # fed so far
        self.ready = threading.Event()
        self.flushed = threading.Event()     # set at each "flushed"
        threading.Thread(target=self._run, daemon=True, name=f"live-{lang}").start()

    def _fail(self, reason):
        if self.failed is None and not self.closed:
            self.failed = reason
            try:
                self.on_fail(reason)
            except Exception:
                pass
        self.ready.set()

    def _run(self):
        try:
            from websockets.sync.client import connect
            headers = {"Authorization": f"Bearer {self.token}"} if self.token else None
            sock = connect(_ws(self.url, f"/listen?lang={self.lang}&rate={RATE}"), additional_headers=headers,
                           open_timeout=self.connect_timeout, close_timeout=1, max_size=1 << 22)
        except Exception as e:
            self._fail(f"{type(e).__name__}: {e}")
            return
        with sock as ws:                    # the socket lives as long as this receiver
            self.ws = ws
            try:
                hello = json.loads(ws.recv(timeout=self.connect_timeout))
                if hello.get("type") != "hello":
                    raise RuntimeError(f"no hello ({hello.get('type')})")
            except Exception as e:
                self._fail(f"{type(e).__name__}: {e}")
                return
            self.ready.set()
            threading.Thread(target=self._send, daemon=True, name=f"live-{self.lang}-send").start()
            try:
                for msg in ws:
                    if isinstance(msg, bytes):
                        continue
                    m = json.loads(msg)
                    t = m.get("type")
                    if t == "final" and (m.get("text") or "").strip():
                        self.on_final(m["text"].strip(), int(m.get("start_ms", 0)), int(m.get("end_ms", 0)))
                    elif t == "flushed":
                        self.flushed.set()
                    elif t == "error":
                        print(f"[stack] live {self.lang}: service error ({m.get('detail', '')})", flush=True)
            except Exception as e:
                if not self.closed:
                    self._fail(f"{type(e).__name__}: {e}")
                    return
            if not self.closed:
                self._fail("the service closed the stream")

    def _send(self):
        while True:
            item = self.out.get()
            if item is None:
                return
            try:
                self.ws.send(item)
            except Exception as e:
                self._fail(f"send: {type(e).__name__}: {e}")
                return

    def feed(self, pcm16k):
        """float32 16 kHz mono in [-1, 1], as the room hears it."""
        if self.failed is not None or self.closed:
            return
        import numpy as np
        self.samples += len(pcm16k)
        self.out.put((np.clip(pcm16k, -1.0, 1.0) * 32767).astype("<i2").tobytes())

    def flush(self):
        """Finish the piece under way now (its final follows)."""
        if self.failed is None and not self.closed:
            self.out.put(json.dumps({"type": "flush"}))

    def close(self):
        if self.closed:
            return
        self.out.put(json.dumps({"type": "end"}))
        self.out.put(None)
        self.closed = True
        ws = self.ws

        def later():                # let "end" reach the service before the socket goes
            time.sleep(1.0)
            try:
                ws and ws.close()
            except Exception:
                pass
        threading.Thread(target=later, daemon=True).start()


class LiveRecognizer(Recognizer):
    """A recogniser served by a krama-stt-protocol service at $<URL_ENV>."""
    live = True
    lang_key = bool                  # krama = true / fclao = true in [km] / [lo]
    url_env = ""
    langs = ()

    @classmethod
    def check_lang(cls, lang, value):
        if lang not in cls.langs:
            return f"{cls.name} hears only {', '.join(cls.langs)}"
        return None

    @classmethod
    def enabled(cls, ctx):
        """Only where scripts/run.sh started the service (or an operator pointed the URL at one)."""
        if not os.environ.get(cls.url_env, "").strip():
            return False
        return any((ctx.table.get(l) or {}).get(cls.name) or
                   (ctx.table.get(l) or {}).get("asr", "").split(":", 1)[0] == cls.name
                   for l in set(ctx.srcs) | set(ctx.langs))

    def __init__(self, ctx):
        super().__init__(ctx)
        self.url = os.environ.get(self.url_env, "").strip().rstrip("/")
        self.token = os.environ.get("LIVE_STT_TOKEN", "").strip()

    def supports(self, lang):
        return self.available and lang in self.langs and (
            bool(self.setting(lang)) or super().supports(lang))

    def supports_live(self, lang):
        """Hear `lang` live in a simultaneous room: its table says `<name> = true`."""
        return self.available and lang in self.langs and bool(self.setting(lang))

    def _health(self, timeout=3):
        import urllib.request
        u = urlparse(self.url)
        scheme = {"ws": "http", "wss": "https"}.get(u.scheme, u.scheme)
        with urllib.request.urlopen(f"{scheme}://{u.netloc}{u.path}/health", timeout=timeout) as r:
            return r.status == 200

    def load(self):
        try:
            import websockets.sync.client  # noqa: F401
        except Exception as e:
            print(f"[stack] {self.title} unavailable ({e}) — {', '.join(self.langs)} keep their own hearing",
                  flush=True)
            return
        self.available = True

    def wait_ready(self):
        deadline = time.time() + float(os.environ.get("LIVE_STT_START_WAIT_S", "300"))
        while time.time() < deadline:
            try:
                if self._health():
                    print(f"[stack] {self.title} up at {self.url} (live {', '.join(self.langs)})", flush=True)
                    return
            except Exception:
                pass
            time.sleep(2)
        print(f"[stack] {self.title} not answering at {self.url} — rooms hear {', '.join(self.langs)} "
              "with their own turns until it does", flush=True)

    def open_live(self, lang, on_final, on_fail):
        return LiveStream(self.url, self.token, lang, on_final, on_fail)

    def transcribe(self, pcm16k, lang, want_segments=False):
        """A whole utterance (asr = "<name>"): sent at once, flushed, its finals joined."""
        finals, failed = [], []
        s = self.open_live(lang, lambda t, a, b: finals.append(t), failed.append)
        s.ready.wait(10)
        if not failed:
            step = RATE // 2
            for i in range(0, len(pcm16k), step):
                s.feed(pcm16k[i:i + step])
            s.flush()
            # "flushed" comes after the last piece's final.
            s.flushed.wait(10 + 2 * len(pcm16k) / RATE)
        s.close()
        if failed:
            print(f"[stack] {self.title} {lang} failed ({failed[0]}) — nothing heard", flush=True)
        text = " ".join(finals).strip()
        return (text, []) if want_segments else text


@register
class Krama(LiveRecognizer):
    name = "krama"
    title = "krama (Khmer, live)"
    licence = "Apache-2.0 as stated; two training sets 'research purposes only': unclear"
    url_env = "KRAMA_URL"
    langs = ("km",)


@register
class FcLao(LiveRecognizer):
    name = "fclao"
    title = "FastConformer Lao (live)"
    licence = "CC-BY-4.0 (LuoYiSULIXAY/fastconformer-streaming-lao)"
    url_env = "FCLAO_URL"
    langs = ("lo",)
