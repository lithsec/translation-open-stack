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
import fc_batch as fb  # noqa: E402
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

    def finish(self, end_samples, beam=False):
        self.advance()
        keep = [(i, f) for i, f in zip(self.ids, self.frames) if f * 1280 < end_samples]
        self.ids, self.frames = [i for i, _ in keep], [f for _, f in keep]
        return self.text


def pcm(ms, loud):
    return (np.full(int(ms * 16), 0.3 if loud else 0.0) * 32767).astype("<i2").tobytes()


def run_conn(chunks, onset=None, new_stream=FakeStream):
    sent = []

    async def send(m):
        sent.append(m)

    async def go():
        c = ls.Conn(None, send, new_stream=new_stream, vad=FakeVad(), pool=None, onset=onset)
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


# ---------------------------------------------------------------- onset reset (pre-roll, fresh stream after a pause)

class RecordingStream(FakeStream):
    """FakeStream that records every stream made and the audio each was fed."""
    made = []

    def __init__(self):
        super().__init__()
        RecordingStream.made.append(self)


def _record(chunks, onset):
    RecordingStream.made = []
    sent, c = run_conn(chunks, onset=onset, new_stream=RecordingStream)
    return sent, c, RecordingStream.made


def test_onset_settings_default_on_for_a_fine_tune_off_for_stock():
    stock = "LuoYiSULIXAY/fastconformer-streaming-lao@58801301"
    fine = stock + "+church-b"
    assert ls.onset_settings(stock, {}) is None
    assert ls.onset_settings(fine, {}) == (500, 800)
    assert ls.onset_settings(fine, {"LAO_ONSET_RESET": "0"}) is None
    assert ls.onset_settings(stock, {"LAO_ONSET_RESET": "1"}) == (500, 800)
    assert ls.onset_settings(fine, {"LAO_PREROLL_MS": "150", "LAO_RESET_GAP_MS": "1500"}) == (150, 1500)
    # The pre-roll stays inside the audio kept before an utterance; junk falls back to the default.
    assert ls.onset_settings(fine, {"LAO_PREROLL_MS": "5000", "LAO_RESET_GAP_MS": "x"}) == (ls.MAX_PREROLL_MS, 800)
    assert ls.MAX_PREROLL_MS < ls.KEEP_MS


def test_blank_penalty_default_on_for_a_fine_tune_off_for_stock():
    stock = "LuoYiSULIXAY/fastconformer-streaming-lao@58801301"
    fine = stock + "+church-b"
    off = (0.0, 0.0, 0)
    assert ls.blank_penalty(stock, {}) == off
    assert ls.blank_penalty(fine, {}) == (1.0, 3.0, 14)
    assert ls.blank_penalty(fine, {"LAO_BLANK_PENALTY": "auto"}) == (1.0, 3.0, 14)
    for v in ("0", "off", "OFF", " false ", "no"):
        assert ls.blank_penalty(fine, {"LAO_BLANK_PENALTY": v}) == off
    # On by name for stock too; an explicit triple sets it, clamped; junk turns it off.
    assert ls.blank_penalty(stock, {"LAO_BLANK_PENALTY": "1"}) == (1.0, 3.0, 14)
    assert ls.blank_penalty(stock, {"LAO_BLANK_PENALTY": "0.5,2,14"}) == (0.5, 2.0, 14)
    assert ls.blank_penalty(fine, {"LAO_BLANK_PENALTY": "-1,99,5000"}) == (0.0, 10.0, 1000)
    for v in ("1,2", "a,b,c", "1,2,3,4", "1,2,3.5"):
        assert ls.blank_penalty(fine, {"LAO_BLANK_PENALTY": v}) == off
    assert ls.blank_penalty(None, {}) == off


class _FakeJoint:
    """The joint for greedy(): blank scores 0; token 1 scores `runner_up` on every frame (the runner-up behind
    blank), and after emitting it the next step is blank by a wide margin (one symbol per frame at most)."""

    def __init__(self, runner_up):
        self.runner_up = runner_up

    def run(self, _, feeds):
        logits = np.full(3, -20.0, np.float32)
        logits[2] = 0.0                                          # blank (id 2)
        logits[1] = self.runner_up if feeds["targets"][0, 0] == 2 else -20.0
        st = feeds["input_states_1"]
        return logits.reshape(1, 1, 1, 3), None, st, st


def _greedy_model(runner_up, penalty):
    m = object.__new__(fs.Model)
    m.blank, m.dec, m.blank_penalty = 2, _FakeJoint(runner_up), penalty
    return m


@pytest.mark.parametrize("first_frame", [0, 9])
def test_the_blank_penalty_lets_the_runner_up_through_over_a_streams_first_frames(first_frame):
    enc = np.zeros((512, 10), np.float32)
    st = (np.zeros(1, np.float32), np.zeros(1, np.float32))
    # Off: blank (0) beats the runner-up (-2) on every frame: nothing.
    out, _, _ = fs.Model.greedy(_greedy_model(-2.0, (0.0, 0.0, 0)), enc, first_frame, 2, st)
    assert out == []
    # 1 everywhere is not enough (-2 v -1); 3 over the first 14 frames is (-2 v -3): the token comes out on the
    # first frame and, blank after it, only once.
    out, last, _ = fs.Model.greedy(_greedy_model(-2.0, (1.0, 3.0, 14)), enc, first_frame, 2, st)
    assert out == [(1, first_frame)] and last == 1
    # Past the onset frames only the everywhere penalty applies.
    out, _, _ = fs.Model.greedy(_greedy_model(-2.0, (1.0, 3.0, 14)), enc, 14, 2, st)
    assert out == []
    out, _, _ = fs.Model.greedy(_greedy_model(-0.5, (1.0, 3.0, 14)), enc, 14, 2, st)
    assert out == [(1, 14)]


def test_the_blank_penalty_leaves_the_joints_logits_alone():
    class Shared(_FakeJoint):
        def run(self, _, feeds):
            r = super().run(_, feeds)
            self.last = r[0]
            return r
    m = _greedy_model(-2.0, (1.0, 3.0, 14))
    m.dec = Shared(-2.0)
    fs.Model.greedy(m, np.zeros((512, 1), np.float32), 0, 2, (np.zeros(1), np.zeros(1)))
    assert m.dec.last.reshape(-1)[2] == 0.0   # penalised on a copy, not in the joint's own buffer


def test_final_beam_setting():
    assert ls.final_beam({}) == 0
    assert ls.final_beam({"LAO_FINAL_BEAM": "8"}) == 8
    assert ls.final_beam({"LAO_FINAL_BEAM": "99"}) == 16
    for v in ("", "0", "-3", "eight", "8.5"):
        assert ls.final_beam({"LAO_FINAL_BEAM": v}) == 0


class _FrameJoint:
    """A batched decoder+joint over tokens {0, 1, blank 2} whose logits depend on the frame (the encoder frame's
    value) and the hypothesis' last token. Frame 0: token 1 a little less likely than blank. Frame 1: with no token
    yet, blank a little more likely than token 1; after token 1, blank. Greedy takes blank twice; the best path
    (summed over where token 1 falls) has token 1."""

    def run(self, _, feeds):
        n = feeds["targets"].shape[0]
        out = np.full((n, 3), -20.0, np.float32)
        for i in range(n):
            t = int(feeds["encoder_outputs"][i, 0, 0])
            last = int(feeds["targets"][i, 0])
            out[i, 2] = 0.0
            if last == 2:
                out[i, 1] = -0.3 if t == 0 else -0.1
        st = feeds["input_states_1"]
        return out.reshape(n, 1, 1, 3), None, st, st


def test_the_final_beam_finds_a_path_greedy_misses():
    m = object.__new__(fs.Model)
    m.blank, m.dec, m.blank_penalty, m.pred_hidden = 2, _FrameJoint(), (0.0, 0.0, 0), 1
    enc = np.stack([np.zeros(512, np.float32), np.ones(512, np.float32)], 1)
    st = (np.zeros((1, 1, 1), np.float32), np.zeros((1, 1, 1), np.float32))
    out, _, _ = fs.Model.greedy(m, enc, 0, 2, st)
    assert out == []
    assert [k for k, _ in fs.Model.beam_search(m, enc, 4)] == [1]


def test_a_stream_hears_the_pre_roll_before_the_onset():
    quiet = [pcm(100, False)] * 20
    talk = [pcm(100, True)] * 30
    _, _, off = _record(quiet + talk + quiet, None)
    _, _, on = _record(quiet + talk + quiet, (300, 800))
    assert len(off) == len(on) == 1
    # Off: PAD_MS (100) before the VAD's first speech frame; on: the 300 ms pre-roll (the first loud sample lies
    # inside that 32 ms frame).
    lead = lambda st: int(np.argmax(np.abs(st.audio) > 0.05))
    assert 1600 <= lead(off[0]) < 1600 + ep.FRAME and lead(on[0]) - lead(off[0]) == 16 * 200


def test_speech_after_a_long_pause_inside_an_utterance_gets_a_fresh_stream():
    # 1 s of speech (short: the utterance stays open through up to 2 s of silence), 1.2 s pause, 4 s of speech.
    chunks = [pcm(100, False)] * 10 + [pcm(100, True)] * 10 + [pcm(100, False)] * 12 + [pcm(100, True)] * 40 + \
        [pcm(100, False)] * 10
    sent_off, c_off, made_off = _record(chunks, None)
    sent_on, c_on, made_on = _record(chunks, (300, 800))
    f_off = [m for m in sent_off if m["type"] == "final"]
    f_on = [m for m in sent_on if m["type"] == "final"]
    # One utterance either way (the client sees the same protocol); on, it was heard by two streams.
    assert len(f_off) == len(f_on) == 1 and f_on[0]["utt"] == 1
    assert len(made_off) == 1 and len(made_on) == 2 and c_on.stats["resets"] == 1
    # The second stream starts 300 ms before the new onset: no silence from the pause before that.
    assert 16 * 300 <= int(np.argmax(np.abs(made_on[1].audio) > 0.05)) < 16 * 300 + ep.FRAME
    # Committed text is append-only and the final starts with all of it: nothing lost or repeated across the reset.
    committed = "".join(m["text"] for m in sent_on if m["type"] == "committed")
    assert committed and f_on[0]["text"].startswith(committed)
    starts = [m["start_ms"] for m in sent_on if m["type"] == "committed"]
    assert starts == sorted(starts)
    # The first segment's words are in the final, followed by the second's (no token twice: the fake writes one
    # token per loud 80 ms frame, so the token count is the loud audio both streams heard, once).
    loud_frames = sum(1 for st in made_on for f in range(len(st.audio) // 1280)
                      if float(np.abs(st.audio[f * 1280:(f + 1) * 1280]).mean()) > 0.05)
    assert len(f_on[0]["text"]) == loud_frames
    # Partials carry the whole utterance's text, the first segment's included.
    last_partial = [m for m in sent_on if m["type"] == "partial"][-1]
    assert f_on[0]["text"].startswith(last_partial["text"][:10])


def test_a_short_pause_does_not_reset():
    chunks = [pcm(100, False)] * 10 + [pcm(100, True)] * 10 + [pcm(100, False)] * 5 + [pcm(100, True)] * 40 + \
        [pcm(100, False)] * 10
    _, c, made = _record(chunks, (300, 800))
    assert c.stats["resets"] == 0 and len(made) == 1


def test_a_cap_cut_start_takes_no_pre_roll():
    sent, c, made = _record([pcm(100, True)] * 200, (300, 800))
    finals = [m for m in sent if m["type"] == "final"]
    assert [f["reason"] for f in finals] == ["cap", "flush"]
    # The next utterance's stream starts exactly at the cut (the speech goes on), not 300 ms before it.
    assert len(made) == 2 and len(made[1].audio) == (200 * 1600 - round(finals[0]["end_ms"] * 16))


def test_committed_text_survives_a_finish_that_would_rewrite_it():
    class Rewriter(RecordingStream):
        def finish(self, end_samples, beam=False):
            self.ids = [25] * len(self.ids)   # a finish that changes tokens already committed
            return self.text

    chunks = [pcm(100, False)] * 10 + [pcm(100, True)] * 20 + [pcm(100, False)] * 12 + [pcm(100, True)] * 30 + \
        [pcm(100, False)] * 10
    RecordingStream.made = []
    sent, c = run_conn(chunks, onset=(300, 800), new_stream=Rewriter)
    assert c.stats["resets"] == 1
    cm = [m for m in sent if m["type"] == "committed"]
    first = "".join(m["text"] for m in cm if m["start_ms"] < 3000)
    final = [m for m in sent if m["type"] == "final"][0]["text"]
    # The reset kept the first stream's committed tokens; the rewrite cannot reach them.
    assert first and final.startswith(first)


# ---------------------------------------------------------------- the batch engine (fc_batch.py)

class _BatchJoint:
    """A batched decoder+joint over tokens {0, 1, 2, blank 3}: each row's logits depend on its encoder frame's
    value v and its last token, and the state carries a count of tokens emitted. v % 3 == 0: blank; 1: token 1
    once (then blank); 2: token 2 runner-up behind blank by 2 nats (so a 3-nat penalty lets it through), then 0
    after it. The state (1, n, 1) counts each row's tokens."""

    def __init__(self):
        self.calls = []

    def run(self, _, feeds):
        n = feeds["targets"].shape[0]
        self.calls.append(n)
        out = np.full((n, 4), -20.0, np.float32)
        st = feeds["input_states_1"].copy()
        for i in range(n):
            v = int(feeds["encoder_outputs"][i, 0, 0])
            last = int(feeds["targets"][i, 0])
            out[i, 3] = 0.0
            if last == 3 and v % 3 == 1:
                out[i, 1] = 5.0
            elif last == 3 and v % 3 == 2:
                out[i, 2] = -2.0
            elif last == 2:
                out[i, 0] = 4.0
            st[0, i, 0] += 1
        return out.reshape(n, 1, 1, 4), None, st, st


def _joint_model(penalty):
    m = object.__new__(fs.Model)
    m.blank, m.dec, m.blank_penalty = 3, _BatchJoint(), penalty
    return m


@pytest.mark.parametrize("penalty", [(0.0, 0.0, 0), (1.0, 3.0, 14)])
def test_batched_greedy_gives_each_stream_what_greedy_gives_it_alone(penalty):
    rng = np.random.default_rng(5)
    encs = [np.repeat(rng.integers(0, 6, size=(1, t)).astype(np.float32), 512, 0) for t in (14, 9, 14, 1, 0)]
    firsts = [0, 10, 28, 13, 3]
    zero = np.zeros((1, 1, 1), np.float32)
    lasts = [3, 1, 3, 2, 3]
    m = _joint_model(penalty)
    got = fs.Model.greedy_batch(m, encs, firsts, lasts, [(zero, zero)] * 5)
    m1 = _joint_model(penalty)
    for e, f, last, (out, last_b, st_b) in zip(encs, firsts, lasts, got):
        out1, last1, st1 = fs.Model.greedy(m1, e, f, last, (zero, zero))
        assert out == out1 and last_b == last1
        np.testing.assert_array_equal(st_b[0], st1[0])
    # Batched: one joint call per frame (and symbol step) for all rows, not one per row.
    assert max(m.dec.calls) > 1 and len(m.dec.calls) < len(m1.dec.calls)


def test_batch_engine_settings():
    s = fb.settings({})
    assert s["max_batch"] == 32 and s["batch_buckets"] == (1, 2, 4, 8, 16, 32)
    assert s["decoder_device"] == "cuda" and not s["tf32"] and s["mem_gb"] == 0 and s["wait_ms"] == 0
    s = fb.settings({"LAO_MAX_BATCH": "24", "LAO_DECODER_DEVICE": "cpu", "LAO_GPU_MEM_GB": "4", "LAO_TF32": "1"})
    assert s["batch_buckets"] == (1, 2, 4, 8, 16, 24) and s["decoder_device"] == "cpu" and s["mem_gb"] == 4 and s["tf32"]
    with pytest.raises(SystemExit):
        fb.settings({"LAO_DECODER_DEVICE": "tpu"})
    assert fb.bucket_of(3, (1, 2, 4, 8)) == 4 and fb.bucket_of(9, (1, 2, 4, 8)) == 9


def test_engine_is_cpu_unless_batch_is_asked_for():
    assert ls.engine_name({}) == "cpu" and ls.engine_name({"LAO_ENGINE": " Batch "}) == "batch"
    with pytest.raises(SystemExit):
        ls.engine_name({"LAO_ENGINE": "gpu"})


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


@pytest.mark.skipif(not os.environ.get("LAO_STT_MODEL_DIR"), reason="set LAO_STT_MODEL_DIR to an export_onnx.py output")
def test_a_final_beam_keeps_the_live_text_greedy_and_re_decodes_only_the_final():
    m = fs.Model(os.environ["LAO_STT_MODEL_DIR"])
    m.beam = 8
    rng = np.random.default_rng(11)
    t = np.arange(16000 * 6) / 16000
    a = (0.1 * np.sin(2 * np.pi * 200 * t) * (np.sin(2 * np.pi * 1.3 * t) > 0) + 0.01 * rng.standard_normal(len(t))).astype(np.float32)
    s1, s2 = fs.Stream(m), fs.Stream(m)
    for s in (s1, s2):
        for i in range(0, len(a), 1600):
            s.push(a[i:i + 1600])
            s.advance()
    assert s1.ids == s2.ids                       # the live text is greedy either way
    greedy = s1.finish(len(a))
    s2.finish(len(a), beam=True)
    assert sum(e.shape[1] for e in s2.encs) == s2.out_frames
    assert isinstance(greedy, str) and all(0 <= k < m.blank for k in s2.ids)


@pytest.mark.skipif(not os.environ.get("LAO_STT_MODEL_DIR"), reason="set LAO_STT_MODEL_DIR to an export_onnx.py output")
def test_the_batch_engine_hears_what_the_cpu_stream_hears():
    """Five streams at different points (first chunks beside later ones, an utterance's short last chunk), run
    through one BatchEngine (on the CPU here: the same batches as on CUDA) with a gather window so their chunks
    share passes: the same tokens as each stream alone on fc_stream, and the passes really were batched."""
    m = fs.Model(os.environ["LAO_STT_MODEL_DIR"])
    m.blank_penalty = (1.0, 3.0, 14)
    eng = fb.BatchEngine(os.environ["LAO_STT_MODEL_DIR"], env={"LAO_BATCH_WAIT_MS": "50", "LAO_MAX_BATCH": "8"},
                         log=lambda *_: None)
    eng.m.blank_penalty = m.blank_penalty
    rng = np.random.default_rng(11)
    t = np.arange(16000 * 7) / 16000
    clips = [(0.1 * np.sin(2 * np.pi * (150 + 40 * k) * t) * (np.sin(2 * np.pi * (0.9 + 0.2 * k) * t) > 0)
              + 0.01 * rng.standard_normal(len(t))).astype(np.float32)[k * 8000:] for k in range(5)]
    from concurrent.futures import ThreadPoolExecutor

    def run(stream, a, end):
        for i in range(0, len(a), 4000):
            stream.push(a[i:i + 4000])
            stream.advance()
        stream.finish(end)
        return stream.ids

    ends = [len(a) - 3000 * k for k, a in enumerate(clips)]
    with ThreadPoolExecutor(5) as pool:
        got = list(pool.map(lambda k: run(fb.BatchStream(eng.m, eng), clips[k], ends[k]), range(5)))
    want = [run(fs.Stream(m), a, e) for a, e in zip(clips, ends)]
    assert got == want
    assert eng.stats["max_batch_seen"] > 1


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
    assert "\\^@\\^STT_MAX_CONNECTIONS=4@DECODE_THREADS=1 " in out  # %q quoting; ^@^: gcloud's custom separator
    assert "LAO_" not in out
    assert "gpu" not in out and "--no-cpu-throttling" not in out
    assert "STT_TOKEN=omni-stt-token:latest" in out and "STT_SIGNING_KEY=omni-stt-signing-key:latest" in out
    assert "us-east4-docker.pkg.dev/p-test/omni-stt/lao-stt:t1" in out
    assert "--timeout 3600" in out and "testing-only=true" in out


def test_deploy_passes_the_decoding_settings_for_stock_fixed():
    env = dict(os.environ, PROJECT="p-test", DRY_RUN="1", TAG="t1", NO_TRAFFIC_TAG="stock-fixed",
               LAO_BLANK_PENALTY="1,3,14", LAO_FINAL_BEAM="8", LAO_ONSET_RESET="1")
    out = subprocess.run(["bash", os.path.join(SVC, "deploy.sh"), "deploy"], env=env, capture_output=True, text=True, check=True).stdout
    assert "@LAO_ONSET_RESET=1@LAO_BLANK_PENALTY=1\\,3\\,14@LAO_FINAL_BEAM=8 " in out
    assert "--no-traffic --tag stock-fixed" in out
    for k, v in (("LAO_FINAL_BEAM", "8; rm"), ("LAO_BLANK_PENALTY", "1,3"), ("LAO_ONSET_RESET", "yes")):
        r = subprocess.run(["bash", os.path.join(SVC, "deploy.sh"), "deploy"], env=dict(env, **{k: v}), capture_output=True, text=True)
        assert r.returncode == 3


def test_deploy_gpu_is_its_own_l4_service_on_the_batch_engine():
    env = dict(os.environ, PROJECT="p-test", DRY_RUN="1", GPU="1", LAO_BLANK_PENALTY="1,3,14")
    env.pop("TAG", None)
    out = subprocess.run(["bash", os.path.join(SVC, "deploy.sh"), "deploy"], env=env, capture_output=True, text=True, check=True).stdout
    assert out.startswith("+ gcloud run deploy lao-stt-gpu ")
    assert "--gpu 1 --gpu-type nvidia-l4 --no-gpu-zonal-redundancy" in out and "--no-cpu-throttling" in out
    assert "--min-instances 0 --max-instances 1 " in out and "--concurrency 56 " in out
    assert "STT_MAX_CONNECTIONS=48@LAO_ENGINE=batch@LAO_GPU_MEM_GB=4@LAO_BLANK_PENALTY=1\\,3\\,14 " in out
    assert "DECODE_THREADS" not in out and "-gpu --service-account" in out and "engine=batch" in out
    out = subprocess.run(["bash", os.path.join(SVC, "deploy.sh"), "build"], env=dict(env, FC_LAO_DIR="/nonexistent"),
                         capture_output=True, text=True)
    assert out.returncode == 3   # the model must be staged first, GPU or not
    # Never onto the CPU service live rooms use.
    r = subprocess.run(["bash", os.path.join(SVC, "deploy.sh"), "deploy"], env=dict(env, SERVICE="lao-stt"),
                       capture_output=True, text=True)
    assert r.returncode == 3 and "lao-stt is the CPU service" in r.stderr


def test_the_build_context_has_every_file_the_dockerfile_copies():
    """deploy.sh stages a fixed list of files: every one the Dockerfile COPYs from the context must be in it."""
    import re
    docker = open(os.path.join(SVC, "Dockerfile")).read()
    stage = open(os.path.join(SVC, "deploy.sh")).read().split("stage() {", 1)[1].split("\n}", 1)[0]
    wanted = set()
    for line in docker.splitlines():
        if line.startswith("COPY ") and "--from=" not in line:
            wanted.update(w for w in line.split()[1:-1] if not w.startswith("--") and w != "model/")
    staged = set(re.findall(r'\$HERE/([A-Za-z0-9_.-]+)', stage)) | {"stack_auth.py"}
    assert wanted and wanted <= staged, wanted - staged


def test_deploy_refuses_a_public_registry():
    env = dict(os.environ, PROJECT="p-test", DRY_RUN="1", REPO_REGION="ghcr.io")
    r = subprocess.run(["bash", os.path.join(SVC, "deploy.sh"), "build"], env=env, capture_output=True, text=True)
    assert r.returncode == 3
