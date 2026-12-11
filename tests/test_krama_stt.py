"""services/krama-stt: the endpointer, the commit rule and one connection's
messages, with a fake model and a fake VAD (no onnxruntime, no weights); the
token rules (omni-stt's); deploy.sh's dry run."""
import asyncio
import os
import subprocess
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SVC = os.path.join(HERE, "..", "services", "krama-stt")
sys.path.insert(0, os.path.abspath(SVC))
import krama_live as kl  # noqa: E402

import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location("krama_server", os.path.join(SVC, "server.py"))
ks = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ks)


def feed(ep, probs):
    out = []
    for p in probs:
        out += ep.feed(p)
    return out


def frames(ms):
    return int(ms / kl.FRAME_MS)


# ---------------------------------------------------------------- endpointer

def test_pause_closes_an_utterance_after_500_ms_once_it_holds_3_s():
    ep = kl.Endpointer()
    ev = feed(ep, [0.0] * frames(320) + [0.9] * frames(4000) + [0.0] * frames(600))
    assert ev[0][0] == "start" and ev[0][1] == pytest.approx(320 - 32 - kl.PAD_MS, abs=40)
    end = [e for e in ev if e[0] == "end"]
    assert len(end) == 1 and end[0][3] == "pause"
    # The end: the last speech frame + 100 ms of pad.
    assert end[0][2] == pytest.approx(320 + 4000 + kl.PAD_MS, abs=70)


def test_a_short_utterance_waits_for_2_s_of_silence():
    ep = kl.Endpointer()
    ev = feed(ep, [0.9] * frames(1000) + [0.0] * frames(1500))
    assert [e[0] for e in ev] == ["start"]
    ev = feed(ep, [0.0] * frames(600))
    assert [e[0] for e in ev] == ["end"] and ev[0][3] == "pause"


def test_hysteresis_keeps_speech_on_between_off_and_on():
    ep = kl.Endpointer()
    ev = feed(ep, [0.9] * frames(4000) + [0.4] * frames(2000))
    assert [e[0] for e in ev] == ["start"]   # 0.4 >= OFF: still speech


def test_cap_cuts_at_the_longest_pause_in_the_last_second_and_opens_the_next():
    ep = kl.Endpointer()
    # 11.5 s of speech, a 200 ms dip, speech on past 12 s.
    ev = feed(ep, [0.9] * frames(11500) + [0.1] * frames(200) + [0.9] * frames(2000))
    ends = [e for e in ev if e[0] == "end"]
    assert len(ends) == 1 and ends[0][3] == "cap"
    assert 11500 <= ends[0][2] <= 11700          # inside the dip
    assert ev[-1][0] == "start" and ev[-1][1] == ends[0][2]


def test_cap_without_a_pause_cuts_at_the_quietest_frames():
    ep = kl.Endpointer()
    probs = [0.9] * frames(12500)
    probs[frames(11800)] = 0.5
    ev = feed(ep, probs)
    ends = [e for e in ev if e[0] == "end"]
    assert ends and ends[0][3] == "cap" and abs(ends[0][2] - 11800) < 200


def test_an_hour_without_a_pause_keeps_the_probabilities_small():
    ep = kl.Endpointer()
    feed(ep, [0.9] * frames(120_000))
    assert len(ep.probs) < frames(13_000)


def test_flush_closes_the_utterance_under_way():
    ep = kl.Endpointer()
    feed(ep, [0.9] * frames(1000))
    assert ep.flush(1000) == [("end", 0.0, 1000, "flush")]
    assert ep.flush(1000) == []


# ---------------------------------------------------------------- CTC and the commit rule

def test_ctc_chars_times_and_spike_cap():
    tokens = ["<b>", "<u>", "<s>", "</s>", "<p>", "ក", "ខ", "គ"]
    am = [0, 5, 5, 5, 0, 6, 0, 6, 7]
    ch = kl.ctc_chars(am, len(am), 9 * 40, 1000, tokens)
    assert [c.text for c in ch] == ["ក", "ខ", "ខ", "គ"]
    assert ch[0].start_ms == 1040 and ch[0].end_ms == 1120      # 3 frames, capped at 80 ms
    assert ch[1].start_ms == 1200


def C(s, t0=0, step=100):
    return [kl.Char(x, t0 + i * step, t0 + i * step + 40) for i, x in enumerate(s)]


def test_commit_holds_500_ms_behind_the_edge_and_appends():
    u = kl.Utterance(1, 0)
    fresh = u.commit(C("កខគឃង"), heard_ms=700)          # starts 0..400: <= 200 kept
    assert kl.text_of(fresh) == "កខគ" and u.held == "កខគ"
    fresh = u.commit(C("កខគឃងច"), heard_ms=1200)
    assert kl.text_of(fresh) == "ឃងច" and u.committed_text == "កខគឃងច"


def test_a_rewrite_inside_committed_text_commits_only_what_follows_it():
    u = kl.Utterance(1, 0)
    u.commit(C("កខគ"), heard_ms=800)
    # The next decode rewrites the second character and adds two after.
    fresh = u.commit(C("កញគឃង"), heard_ms=1000)
    assert kl.text_of(fresh) == "ឃង"
    assert u.committed_text == "កខគឃង"      # never taken back
    assert u.held == "កញគឃង"


def test_nothing_after_a_cap_cut():
    u = kl.Utterance(1, 0)
    fresh = u.commit(C("កខគឃង"), heard_ms=2000, cut_ms=250)
    assert kl.text_of(fresh) == "កខគ"


# ---------------------------------------------------------------- one connection

class FakeVad:
    """Speech where the PCM's frame is loud."""

    def prob(self, frame):
        return 0.9 if float(np.abs(frame).mean()) > 0.05 else 0.0


def pcm(ms, loud):
    n = int(ms * 16)
    a = (np.full(n, 0.3 if loud else 0.0) * 32767).astype("<i2")
    return a.tobytes()


def run_stream(chunks, decode_delay=0.0):
    sent = []
    decodes = []

    async def send(m):
        sent.append(m)

    def decode(x, base_ms):
        decodes.append((round(base_ms), round(len(x) / 16)))
        # One character per 100 ms of audio, at its time.
        n = len(x) // 1600
        return [kl.Char(chr(0x1780 + i % 30), base_ms + i * 100, base_ms + i * 100 + 40) for i in range(n)], 0.001

    async def go():
        st = ks.Stream(None, send, decode=decode, vad=FakeVad())
        for c in chunks:
            st.write(c)
            await asyncio.sleep(decode_delay)
        await st.flush()
        return st

    st = asyncio.run(go())
    return sent, decodes, st


def test_a_connection_commits_partials_then_sends_the_final():
    # 4 s of speech then 1 s of silence, in 100 ms chunks.
    chunks = [pcm(100, False)] * 3 + [pcm(100, True)] * 40 + [pcm(100, False)] * 10
    sent, decodes, st = run_stream(chunks, decode_delay=0.0005)
    kinds = [m["type"] for m in sent]
    assert "committed" in kinds and "partial" in kinds and kinds[-1] == "final"
    final = sent[-1]
    assert final["reason"] == "pause" and final["utt"] == 1
    committed = "".join(m["text"] for m in sent if m["type"] == "committed")
    assert final["text"].startswith(committed[:5])
    # Partials are never ahead of the edge less 500 ms.
    for m in sent:
        if m["type"] == "partial":
            assert m["end_ms"] <= m["heard_ms"] - kl.EDGE_MS + 80
    # The final decodes the whole utterance once.
    assert decodes[-1][1] == pytest.approx(final["end_ms"] - final["start_ms"], abs=2)


def test_flush_gives_the_utterance_under_way_as_a_final():
    sent, _, _ = run_stream([pcm(100, True)] * 20, decode_delay=0.0005)
    assert sent[-1]["type"] == "final" and sent[-1]["reason"] == "flush"


def test_ticks_are_skipped_while_a_decode_runs():
    async def go():
        sent = []
        started = asyncio.Event()
        release = asyncio.Event()

        async def send(m):
            sent.append(m)

        st = ks.Stream(None, send, decode=lambda x, b: ([], 0.0), vad=FakeVad())

        async def slow(pcm_, base):
            started.set()
            await release.wait()
            return []
        st.run_decode = slow
        for _ in range(10):
            st.write(pcm(100, True))
            await asyncio.sleep(0)
        await started.wait()
        for _ in range(20):
            st.write(pcm(100, True))
        skipped = st.stats["skipped"]
        release.set()
        await st.flush()
        return skipped

    assert asyncio.run(go()) >= 3


# ---------------------------------------------------------------- tokens (omni-stt's)

class H(dict):
    def get(self, k, d=None):
        return super().get(k, d)


def test_tokens_as_omni_stt():
    env = {"STT_TOKEN": "static-token", "STT_TOKEN_NONPROFIT": "np-token"}
    assert ks.subject_for(H({"Authorization": "Bearer static-token"}), env) == "static"
    assert ks.subject_for(H({"Authorization": "Bearer np-token"}), env) == "static:nonprofit"
    assert ks.subject_for(H({"Authorization": "Bearer nope"}), env) is None
    assert ks.subject_for(H({}), env) is None
    assert ks.auth_mode({}) is None and ks.auth_mode({"STT_OPEN": "1"}) == "open"


def test_signed_tokens_for_omni_stt_open_it():
    import base64, hashlib, hmac, json, time
    key = "k" * 32

    def tok(aud):
        p = base64.urlsafe_b64encode(json.dumps({"sub": "lt:x", "exp": int(time.time()) + 600, "aud": aud}).encode()).rstrip(b"=")
        s = base64.urlsafe_b64encode(hmac.new(key.encode(), p, hashlib.sha256).digest()).rstrip(b"=")
        return (p + b"." + s).decode()
    env = {"STT_SIGNING_KEY": key}
    assert ks.subject_for(H({"Authorization": f"Bearer {tok('omni-stt')}"}), env) == "lt:x"
    assert ks.subject_for(H({"Authorization": f"Bearer {tok('report')}"}), env) is None


def test_query_is_km_and_16k_only():
    ks.parse_query({})
    ks.parse_query({"lang": ["km"], "rate": ["16000"]})
    with pytest.raises(ks.BadRequest):
        ks.parse_query({"lang": ["lo"]})
    with pytest.raises(ks.BadRequest):
        ks.parse_query({"rate": ["24000"]})


# ---------------------------------------------------------------- deploy.sh

def test_deploy_is_cpu_only_scaled_to_zero_with_omni_stt_secrets():
    env = dict(os.environ, PROJECT="p-test", DRY_RUN="1", TAG="t1", SIGNING_SECRET="omni-stt-signing-key")
    out = subprocess.run(["bash", os.path.join(SVC, "deploy.sh"), "deploy"], env=env, capture_output=True, text=True, check=True).stdout
    assert "--min-instances 0" in out and "--max-instances 2" in out and "--concurrency 1 " in out
    assert "STT_MAX_CONNECTIONS=1\\,DECODE_THREADS=2\\,INTRA_THREADS=2" in out  # %q quoting
    assert "gpu" not in out and "--no-cpu-throttling" not in out
    assert "STT_TOKEN=omni-stt-token:latest" in out and "STT_SIGNING_KEY=omni-stt-signing-key:latest" in out
    assert "us-east4-docker.pkg.dev/p-test/omni-stt/krama-stt:t1" in out
    assert "--timeout 3600" in out


def test_deploy_refuses_a_public_registry():
    env = dict(os.environ, PROJECT="p-test", DRY_RUN="1", REPO_REGION="ghcr.io")
    r = subprocess.run(["bash", os.path.join(SVC, "deploy.sh"), "build"], env=env, capture_output=True, text=True)
    assert r.returncode == 3


# ---------------------------------------------------------------- Haitian Creole (Oswald, oswald_gguf.py)

import oswald_gguf as og  # noqa: E402


def test_ht_query_takes_omni_stt_s_form_and_stt_langs():
    assert ks.parse_query({"lang": ["ht"]}) == "ht"
    assert ks.parse_query({"langs": ["ht"], "transcribe": ["ht"]}) == "ht"   # the app's Oswald address
    assert ks.parse_query({}) == "km"
    with pytest.raises(ks.BadRequest):
        ks.parse_query({"langs": ["ht"], "transcribe": ["en"]})
    with pytest.raises(ks.BadRequest):
        ks.parse_query({"lang": ["ht"]}, ks.served_langs({"STT_LANGS": "km"}))
    assert ks.served_langs({}) == ("km", "ht") and ks.served_langs({"STT_LANGS": "ht"}) == ("ht",)


def test_ht_has_its_own_cap_of_one():
    assert ks.max_ht_connections({}) == 1 and ks.max_ht_connections({"OSWALD_MAX_CONNECTIONS": "2"}) == 2


def test_the_endpointer_takes_a_shorter_pause():
    ep = kl.Endpointer(sil_ms=300, lone_ms=300)
    ev = feed(ep, [0.9] * frames(1000) + [0.0] * frames(400))
    assert [e[0] for e in ev] == ["start", "end"] and ev[1][3] == "pause"


def run_ht(chunks, hear):
    sent = []

    async def send(m):
        sent.append(m)

    async def go():
        st = ks.HtStream(None, send, hear=hear, vad=FakeVad())
        for c in chunks:
            st.write(c)
            await asyncio.sleep(0.001)
        await st.flush()
        return st

    return sent, asyncio.run(go())


def test_ht_sends_omni_stt_s_language_then_words_per_utterance_and_no_partials():
    heard = []

    def hear(x):
        heard.append(round(len(x) / 16))
        return f"mo {len(heard)}", 0.01

    # 1.5 s speech, 0.5 s pause, 2 s speech, 0.5 s pause, a 100 ms click, 0.5 s pause.
    chunks = ([pcm(100, True)] * 15 + [pcm(100, False)] * 5 + [pcm(100, True)] * 20 + [pcm(100, False)] * 5
              + [pcm(100, True)] + [pcm(100, False)] * 5)
    sent, st = run_ht(chunks, hear)
    assert [m["type"] for m in sent] == ["language", "inputTranscript", "language", "inputTranscript"]
    assert all(m["lang"] == "ht" and m["confidence"] == 1.0 for m in sent)
    assert sent[1]["text"] == "mo 1" and sent[3]["text"] == "mo 2"
    assert sent[0]["start_ms"] == sent[1]["start_ms"] and sent[2]["start_ms"] > sent[1]["end_ms"]
    # One decode per utterance (the click is not decoded), of the whole utterance.
    assert len(heard) == 2 and heard[0] == pytest.approx(sent[1]["end_ms"] - sent[1]["start_ms"], abs=2)
    assert st.stats["ticks"] == 0


def test_ht_a_failed_decode_says_so_and_the_socket_hears_on():
    calls = []

    def hear(x):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("llama-server gone")
        return "bonjou", 0.01

    chunks = [pcm(100, True)] * 10 + [pcm(100, False)] * 5 + [pcm(100, True)] * 10 + [pcm(100, False)] * 5
    sent, _ = run_ht(chunks, hear)
    assert sent[0] == {"type": "error", "detail": "recognition failed for one utterance"}
    assert [m["type"] for m in sent[1:]] == ["language", "inputTranscript"] and sent[2]["text"] == "bonjou"


def test_oswald_request_caps_tokens_and_collapses_loops():
    import json
    pcm_ = np.zeros(16000 * 8, np.float32)
    body = og.request_body(pcm_)
    assert body["n_predict"] == 80 and body["temperature"] == 0
    assert body["prompt"]["prompt_string"].count(og.MARKER) == 1
    assert body["prompt"]["prompt_string"].endswith("language Haitian Creole<asr_text>")
    assert len(body["prompt"]["multimodal_data"]) == 1
    json.dumps(body)
    assert og.token_cap(0.5) == 16
    assert og.text_of({"content": "Amen.<|im_end|>"}) == ("Amen.", 0)
    text, n = og.text_of({"content": "Bondye bon " * 6})
    assert text == "Bondye bon" and n == 1


def test_deploy_gives_oswald_every_vcpu_and_one_ht_socket():
    env = dict(os.environ, PROJECT="p-test", DRY_RUN="1", TAG="t1")
    out = subprocess.run(["bash", os.path.join(SVC, "deploy.sh"), "deploy"], env=env, capture_output=True, text=True, check=True).stdout
    assert "OSWALD_THREADS=4\\,OSWALD_MAX_CONNECTIONS=1" in out
