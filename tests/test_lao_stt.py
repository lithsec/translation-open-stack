"""services/lao-stt: the features against a whole-signal reference, one connection's messages with a fake stream
and a fake VAD (no onnxruntime, no weights), the hold rule near a cap, the token rules (omni-stt's) and deploy.sh's
dry run. With LAO_STT_MODEL_DIR set to an export (export_onnx.py), the real stream's cut-ends are checked too."""
import asyncio
import os
import subprocess
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SVC = os.path.join(HERE, "..", "services", "lao-stt")
sys.path.insert(0, os.path.abspath(SVC))
import endpointer as ep  # noqa: E402
import fc_stream as fs  # noqa: E402

import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location("lao_server", os.path.join(SVC, "server.py"))
ls = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ls)


# ---------------------------------------------------------------- features

def _feature_model():
    m = object.__new__(fs.Model)
    rng = np.random.default_rng(3)
    m.fb = np.abs(rng.standard_normal((80, 257))).astype(np.float32)
    w = np.zeros(512, np.float32)
    w[56:456] = np.hanning(400).astype(np.float32)
    m.window, m.n_fft, m.hop, m.preemph, m.guard = w, 512, 160, 0.97, 2.0 ** -24
    return m


def _reference_features(m, x):
    """The whole signal at once: pre-emphasis, centred STFT, power, mel, log, frames past len // 160 zeroed."""
    y = np.concatenate([[x[0]], x[1:] - m.preemph * x[:-1]]).astype(np.float32)
    y = np.pad(y, (256, 256))
    frames = 1 + (len(y) - 512) // 160
    spec = np.fft.rfft(np.stack([y[i * 160:i * 160 + 512] for i in range(frames)]) * m.window, axis=1)
    mel = np.log(m.fb @ (np.abs(spec) ** 2).T.astype(np.float32) + m.guard)
    mel[:, len(x) // 160:] = 0.0
    return mel.astype(np.float32)


@pytest.mark.parametrize("n", [16000, 16000 * 3 + 77, 12345])
def test_windowed_features_equal_the_whole_signal_features(n):
    m = _feature_model()
    x = (np.random.default_rng(n).standard_normal(n) * 0.1).astype(np.float32)
    ref = _reference_features(m, x)
    assert fs.Model.features(m, x).shape == ref.shape
    for f0, f1 in [(0, 10), (5, 50), (ref.shape[1] - 20, ref.shape[1]), (0, ref.shape[1])]:
        got = fs.Model.features(m, x, f0, f1)
        np.testing.assert_allclose(got, ref[:, f0:f1], rtol=1e-4, atol=1e-4)


# ---------------------------------------------------------------- one connection (fake stream, fake VAD)

class FakeVad:
    def prob(self, frame):
        return 0.9 if float(np.abs(frame).mean()) > 0.05 else 0.0


class FakeStream:
    """One token per encoder output frame of loud audio, every 14 frames (a 1120 ms chunk), like the real stream's
    pace; finish(end) keeps the tokens before end."""

    def __init__(self):
        self.audio = np.zeros(0, np.float32)
        self.ids, self.frames = [], []
        self.step = 0
        self.idx = 0

    def push(self, x):
        self.audio = np.concatenate([self.audio, x])

    def advance(self, final=False):
        n0 = len(self.ids)
        while (self.step + 1) * 1120 * 16 <= len(self.audio):
            for f in range(self.step * 14, self.step * 14 + 14):
                if float(np.abs(self.audio[f * 1280:(f + 1) * 1280]).mean()) > 0.05:
                    self.ids.append(f % 26)
                    self.frames.append(f)
            self.step += 1
            self.idx = self.step * 112
        return len(self.ids) > n0

    def text_of(self, ids):
        return "".join(chr(0x0E81 + i) for i in ids)

    @property
    def text(self):
        return self.text_of(self.ids)

    def finish(self, end_samples):
        self.advance()
        keep = [i for i, f in zip(self.ids, self.frames) if f * 1280 < end_samples]
        return self.text_of(keep)


def pcm(ms, loud):
    return (np.full(int(ms * 16), 0.3 if loud else 0.0) * 32767).astype("<i2").tobytes()


def run_conn(chunks):
    sent = []

    async def send(m):
        sent.append(m)

    async def go():
        c = ls.Conn(None, send, new_stream=FakeStream, vad=FakeVad(), pool=None)
        for ch in chunks:
            c.write(ch)
            await asyncio.sleep(0)
        await c.flush()
        await c.close()
        return c

    c = asyncio.run(go())
    return sent, c


def test_committed_text_grows_then_the_final_closes_the_utterance():
    sent, c = run_conn([pcm(100, False)] * 3 + [pcm(100, True)] * 50 + [pcm(100, False)] * 10)
    kinds = [m["type"] for m in sent]
    assert "committed" in kinds and "partial" in kinds and kinds[-1] == "final"
    fin = sent[-1]
    assert fin["reason"] == "pause" and fin["utt"] == 1
    committed = "".join(m["text"] for m in sent if m["type"] == "committed")
    assert committed and fin["text"].startswith(committed)
    # Committed times are the tokens' frames on the connection clock, in order.
    cm = [m for m in sent if m["type"] == "committed"]
    assert all(a["end_ms"] <= b["start_ms"] + 1 for a, b in zip(cm, cm[1:]))
    assert cm[0]["start_ms"] >= fin["start_ms"]
    assert c.stats["finals"] == 1


def test_tokens_past_the_hold_line_wait_for_the_end_and_a_cap_repeats_nothing():
    # 20 s of speech with no pause: a cap near 12 s, then the rest flushed.
    sent, _ = run_conn([pcm(100, True)] * 200)
    finals = [m for m in sent if m["type"] == "final"]
    assert [f["reason"] for f in finals] == ["cap", "flush"]
    cap = finals[0]
    u1 = [m for m in sent if m["type"] == "committed" and m["utt"] == 1]
    # Nothing committed from audio past the hold line, so nothing past the cap's cut.
    assert u1 and max(m["end_ms"] for m in u1) <= cap["start_ms"] + ls.HOLD_FROM_MS + 1
    assert max(m["end_ms"] for m in u1) <= cap["end_ms"]
    committed1 = "".join(m["text"] for m in u1)
    assert cap["text"].startswith(committed1) and len(cap["text"]) > len(committed1)
    # The next utterance starts where the cap cut.
    assert finals[1]["start_ms"] == cap["end_ms"]


def test_flush_gives_the_utterance_under_way_as_a_final():
    sent, _ = run_conn([pcm(100, True)] * 30)
    assert sent[-1]["type"] == "final" and sent[-1]["reason"] == "flush"


def test_silence_sends_nothing():
    sent, c = run_conn([pcm(100, False)] * 50)
    assert sent == [] and c.stats["utts"] == 0


def test_audio_before_the_oldest_unfinished_utterance_is_dropped():
    sent, c = run_conn(([pcm(100, True)] * 40 + [pcm(100, False)] * 30) * 4)
    assert len([m for m in sent if m["type"] == "final"]) == 4
    assert c.pcm_from > 0 and len(c.pcm) < 16000 * 12


# ---------------------------------------------------------------- the real stream, when an export is at hand

@pytest.mark.skipif(not os.environ.get("LAO_STT_MODEL_DIR"), reason="set LAO_STT_MODEL_DIR to an export_onnx.py output")
def test_finish_equals_a_stream_fed_exactly_the_utterance():
    m = fs.Model(os.environ["LAO_STT_MODEL_DIR"])
    rng = np.random.default_rng(11)
    t = np.arange(16000 * 8) / 16000
    a = (0.1 * np.sin(2 * np.pi * 200 * t) * (np.sin(2 * np.pi * 1.3 * t) > 0) + 0.01 * rng.standard_normal(len(t))).astype(np.float32)
    for end in (16000 * 3 + 500, 16000 * 5 + 9000, 16000 * 7):
        s1 = fs.Stream(m)
        for i in range(0, min(len(a), end + 16000), 1600):
            s1.push(a[i:min(i + 1600, end + 16000)])
            s1.advance()
        s2 = fs.Stream(m)
        for i in range(0, end, 1600):
            s2.push(a[i:min(i + 1600, end)])
            s2.advance()
        s2.advance(final=True)
        assert s1.finish(end) == s2.text.strip()
        assert s1.ids == s2.ids and s1.step == s2.step


# ---------------------------------------------------------------- tokens (omni-stt's)

class H(dict):
    def get(self, k, d=None):
        return super().get(k, d)


def test_tokens_as_omni_stt():
    env = {"STT_TOKEN": "static-token", "STT_TOKEN_NONPROFIT": "np-token"}
    assert ls.subject_for(H({"Authorization": "Bearer static-token"}), env) == "static"
    assert ls.subject_for(H({"Authorization": "Bearer np-token"}), env) == "static:nonprofit"
    assert ls.subject_for(H({"Authorization": "Bearer nope"}), env) is None
    assert ls.subject_for(H({}), env) is None
    assert ls.auth_mode({}) is None and ls.auth_mode({"STT_OPEN": "1"}) == "open"


def test_query_is_lo_and_16k_only():
    ls.parse_query({})
    ls.parse_query({"lang": ["lo"], "rate": ["16000"]})
    with pytest.raises(ls.BadRequest):
        ls.parse_query({"lang": ["km"]})
    with pytest.raises(ls.BadRequest):
        ls.parse_query({"rate": ["24000"]})


def test_endpointer_is_krama_stt_s():
    assert (ep.ON, ep.OFF, ep.SIL_MS, ep.LONE_MS, ep.MIN_S, ep.MAX_S, ep.PAD_MS, ep.CAP_BACK_MS) == \
        (0.5, 0.35, 500, 2000, 3.0, 12.0, 100, 1000)
    e = ep.Endpointer()
    ev = []
    for p in [0.9] * int(4000 / ep.FRAME_MS) + [0.0] * int(600 / ep.FRAME_MS):
        ev += e.feed(p)
    assert [x[0] for x in ev] == ["start", "end"] and ev[1][3] == "pause"


# ---------------------------------------------------------------- deploy.sh

def test_deploy_is_cpu_only_scaled_to_zero_with_omni_stt_secrets():
    env = dict(os.environ, PROJECT="p-test", DRY_RUN="1", TAG="t1", SIGNING_SECRET="omni-stt-signing-key")
    out = subprocess.run(["bash", os.path.join(SVC, "deploy.sh"), "deploy"], env=env, capture_output=True, text=True, check=True).stdout
    assert "--min-instances 0" in out and "--max-instances 2" in out and "--concurrency 4 " in out
    assert "--cpu 1 " in out and "--memory 2Gi" in out
    assert "STT_MAX_CONNECTIONS=4\\,DECODE_THREADS=1" in out  # %q quoting
    assert "gpu" not in out and "--no-cpu-throttling" not in out
    assert "STT_TOKEN=omni-stt-token:latest" in out and "STT_SIGNING_KEY=omni-stt-signing-key:latest" in out
    assert "us-east4-docker.pkg.dev/p-test/omni-stt/lao-stt:t1" in out
    assert "--timeout 3600" in out and "testing-only=true" in out


def test_deploy_refuses_a_public_registry():
    env = dict(os.environ, PROJECT="p-test", DRY_RUN="1", REPO_REGION="ghcr.io")
    r = subprocess.run(["bash", os.path.join(SVC, "deploy.sh"), "build"], env=env, capture_output=True, text=True)
    assert r.returncode == 3
