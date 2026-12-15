"""services/krama-stt: the endpointer, the commit rule and one connection's
messages, with a fake model and a fake VAD (no onnxruntime, no weights); the
token rules (omni-stt's); deploy.sh's dry run (GPU only); the batched GPU
engine's scheduler with a fake pass (its padding check needs torch and krama's
checkpoint, else it skips)."""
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

def _deploy(cmd, **extra):
    env = dict(os.environ, PROJECT="p-test", DRY_RUN="1", TAG="t1", **extra)
    for v in ("CPU", "MEMORY", "MAX_STREAMS", "INTRA_THREADS", "DECODE_THREADS", "KRAMA_GPU", "SERVICE", "REPLACE_CPU"):
        if v not in extra:
            env.pop(v, None)
    return subprocess.run(["bash", os.path.join(SVC, "deploy.sh"), cmd], env=env, capture_output=True, text=True)


def test_deploy_is_its_own_l4_service_scaled_to_zero_with_omni_stt_secrets():
    r = _deploy("deploy", SIGNING_SECRET="omni-stt-signing-key")
    assert r.returncode == 0, r.stderr
    out = r.stdout
    assert "gcloud run deploy krama-gpu " in out
    assert "--gpu 1 --gpu-type nvidia-l4 --no-gpu-zonal-redundancy" in out and "--no-cpu-throttling" in out
    assert "--min-instances 0" in out and "--max-instances 1" in out and "--concurrency 32 " in out
    assert "STT_MAX_CONNECTIONS=24\\,KRAMA_GPU_MEM_GB=6" in out  # %q quoting
    assert "INTRA_THREADS" not in out and "DECODE_THREADS" not in out and "KRAMA_ENGINE" not in out
    assert "STT_TOKEN=omni-stt-token:latest" in out and "STT_SIGNING_KEY=omni-stt-signing-key:latest" in out
    assert "us-east4-docker.pkg.dev/p-test/omni-stt/krama-stt:t1" in out
    assert "--timeout 3600" in out


def test_deploy_leaves_the_cpu_service_alone_and_refuses_its_old_settings():
    for cmd in ("deploy", "teardown"):
        r = _deploy(cmd, SERVICE="krama-stt")
        assert r.returncode == 3 and "retired CPU service" in r.stderr
    assert _deploy("deploy", SERVICE="krama-stt", REPLACE_CPU="1").returncode == 0
    for v in ("INTRA_THREADS", "MAX_STREAMS", "CPU", "KRAMA_GPU"):
        r = _deploy("deploy", **{v: "2"})
        assert r.returncode == 3 and "retired CPU engine" in r.stderr, v


def test_build_has_the_gpu_engine_and_a_big_machine():
    r = _deploy("build")
    assert r.returncode == 0, r.stderr
    assert "--config" in r.stdout
    staged = open(os.path.join(SVC, "deploy.sh")).read()
    assert "krama_batch.py" in staged and "requirements-krama-gpu" not in staged
    req = open(os.path.join(SVC, "requirements.txt")).read()
    assert "torch==" in req and "transformers==" in req
    docker = open(os.path.join(SVC, "Dockerfile")).read()
    assert "KRAMA_GPU" not in docker and "KRAMA_PT_DIR" in docker


def test_gpu_tag_adds_a_revision_without_traffic():
    r = _deploy("gpu-tag")
    assert r.returncode == 0, r.stderr
    o = r.stdout
    assert "gcloud run deploy omni-stt-7b" in o and "--no-traffic --tag krama-gpu" in o
    assert "--min-instances 0 --max-instances 1" in o and "--gpu 1 --gpu-type nvidia-l4" in o
    assert "KRAMA_ENGINE=batch\\,STT_MAX_CONNECTIONS=24\\,KRAMA_GPU_MEM_GB=6" in o
    assert "--set-tags" not in o and "update-traffic" not in o
    assert "template" in r.stderr


def test_deploy_refuses_a_public_registry():
    env = dict(os.environ, PROJECT="p-test", DRY_RUN="1", REPO_REGION="ghcr.io")
    r = subprocess.run(["bash", os.path.join(SVC, "deploy.sh"), "build"], env=env, capture_output=True, text=True)
    assert r.returncode == 3


# ---------------------------------------------------------------- the engine (krama_batch.py, GPU only)

def test_the_gpu_engine_is_the_only_one():
    assert ks.engine_name({}) == "batch"
    assert ks.engine_name({"KRAMA_ENGINE": "batch"}) == "batch"
    with pytest.raises(SystemExit, match="retired"):
        ks.engine_name({"KRAMA_ENGINE": "cpu"})
    with pytest.raises(SystemExit):
        ks.engine_name({"KRAMA_ENGINE": "gpu-magic"})
    assert ks.model_name().startswith("Nukthean/krama-asr-khmer@")
    assert not hasattr(ks, "KRAMA_REVISION") and not hasattr(ks, "intra_threads")


def test_batch_settings_and_buckets():
    import krama_batch as kb
    s = kb.settings({})
    assert s["max_batch"] == 16 and s["batch_buckets"] == (1, 2, 4, 8, 16)
    assert s["len_buckets"] == kb.DEFAULT_LEN_BUCKETS and s["cuda_graph"] and s["bf16"] and s["mem_gb"] == 0
    assert s["graph_lazy"]
    s = kb.settings({"KRAMA_MAX_BATCH": "24", "KRAMA_LEN_BUCKETS": "12.5, 4", "KRAMA_CUDA_GRAPH": "0", "KRAMA_GPU_MEM_GB": "6",
                     "KRAMA_GRAPH_LAZY": "0"})
    assert s["batch_buckets"] == (1, 2, 4, 8, 16, 24) and s["len_buckets"] == (4.0, 12.5)
    assert not s["cuda_graph"] and s["mem_gb"] == 6.0 and not s["graph_lazy"]
    with pytest.raises(SystemExit):
        kb.settings({"KRAMA_LEN_BUCKETS": "a,b"})
    assert kb.bucket_of(3, (1, 2, 4, 8)) == 4 and kb.bucket_of(9, (1, 2, 4, 8)) is None
    assert kb.bucket_of(6.0, (3.0, 6.0)) == 6.0


def _fake_engine(pass_s=0.05, pending=(), capture_s=0.0):
    """A KramaBatch with its scheduler but no model: run_batch gives each row a known argmax. pending: graph keys
    left to capture lazily (a stand-in capture that takes capture_s and records the key)."""
    import queue
    import threading
    import krama_batch as kb
    e = kb.KramaBatch.__new__(kb.KramaBatch)
    e.cfg = kb.settings({})
    e.device, e.bf16, e.graphs, e.load_s = "cpu", False, {}, 0.0
    e.pending_graphs, e.graphs_s, e.log = list(pending), 0.0, lambda m: None

    class _Cuda:
        @staticmethod
        def synchronize():
            pass

    class _Torch:
        cuda = _Cuda

    e.torch = _Torch

    def capture_one(B, sec):
        import time
        time.sleep(capture_s)
        e.graphs[(B, sec)] = "graph"

    e._capture_one = capture_one
    e.q = queue.Queue()
    e.stats = {"passes": 0, "decodes": 0, "rows": 0, "padded_rows": 0, "gpu_s": 0.0, "eager": 0, "max_batch_seen": 0,
               "wait_ms_sum": 0.0}
    e.tokens = ["<b>", "<u>", "<s>", "</s>", "<p>"] + [chr(0x1780 + i) for i in range(30)]
    seen = []

    def run_batch(pcms):
        import time
        seen.append(len(pcms))
        time.sleep(pass_s)
        # One character per row, its id from the row's first sample: the answer must reach the right caller.
        return [(np.array([5 + int(p[0])] * 4 + [0] * 4, np.int32), 8) for p in pcms]

    e.run_batch = run_batch
    threading.Thread(target=e._loop, daemon=True).start()
    return e, seen


def test_batch_scheduler_gathers_concurrent_decodes_and_answers_each_caller():
    from concurrent.futures import ThreadPoolExecutor
    e, seen = _fake_engine()
    with ThreadPoolExecutor(12) as pool:
        futs = [pool.submit(e.decode, np.full(8000, float(i), np.float32), 1000.0 * i) for i in range(12)]
        out = [f.result(timeout=10) for f in futs]
    for i, (chars, _) in enumerate(out):
        assert kl.text_of(chars) == e.tokens[5 + i]
        assert chars[0].start_ms == pytest.approx(1000.0 * i)
    assert sum(seen) == 12 and max(seen) > 1   # some passes carried several streams
    assert e.info()["stats"]["decodes"] == 12


def test_batch_scheduler_reports_a_failed_pass_to_its_callers_and_carries_on():
    e, seen = _fake_engine(pass_s=0)
    good = e.run_batch
    e.run_batch = lambda pcms: (_ for _ in ()).throw(RuntimeError("CUDA out of memory"))
    with pytest.raises(RuntimeError):
        e.decode(np.ones(8000, np.float32), 0)
    e.run_batch = good
    chars, _ = e.decode(np.ones(8000, np.float32), 0)
    assert kl.text_of(chars) == e.tokens[6]


def test_graphs_are_captured_lazily_while_idle_and_decodes_go_first():
    """KRAMA_GRAPH_LAZY: the scheduler captures one pending graph at a time when no decode waits; a decode that
    arrives meanwhile is answered (eager) before the next capture, and the order stays largest first."""
    import time
    import krama_batch as kb
    e = kb.KramaBatch.__new__(kb.KramaBatch)
    e.cfg = kb.settings({})
    keys = kb.KramaBatch._graph_keys(e)
    assert keys[0] == (16, 12.5) and keys[-1] == (1, 3.0) and len(keys) == 20
    e, seen = _fake_engine(pass_s=0, pending=keys, capture_s=0.05)
    chars, waited = e.decode(np.ones(8000, np.float32), 0)
    assert kl.text_of(chars) == e.tokens[6] and waited < 0.5      # at most one capture ahead of it
    assert 0 < len(e.graphs) < 20                                  # it did not wait for all of them
    deadline = time.time() + 5
    while e.pending_graphs and time.time() < deadline:
        time.sleep(0.02)
    time.sleep(0.1)
    assert list(e.graphs) == keys and e.info()["graphs_pending"] == 0


def test_batch_engine_skips_a_decode_of_almost_no_audio():
    e, seen = _fake_engine()
    assert e.decode(np.zeros(100, np.float32), 0) == ([], 0.0)
    assert seen == []


def test_padded_batch_hears_each_row_as_alone():
    """Padding a batch to a length bucket changes no row's greedy output (needs krama's PyTorch checkpoint in
    KRAMA_PT_DIR: skipped without it)."""
    torch = pytest.importorskip("torch")
    pytest.importorskip("transformers")
    import krama_batch as kb
    d = os.environ.get("KRAMA_PT_DIR", "")
    if not d or not os.path.exists(os.path.join(d, "model.safetensors")):
        pytest.skip("KRAMA_PT_DIR has no krama checkpoint")
    k = kb.load_krama_asr(d)
    model, _ = k.load_model(d, device="cpu")
    rng = np.random.default_rng(0)
    segs = [(rng.standard_normal(n) * 0.05).astype(np.float32) for n in (11_000, 48_123, 80_000)]
    with torch.inference_mode():
        L = 6 * kl.SR
        W = torch.zeros(4, L)
        lens = torch.full((4,), L)
        for i, s in enumerate(segs):
            W[i, :len(s)] = torch.from_numpy(s)
            lens[i] = len(s)
        lb, olb = kb.encode(model, W, lens)
        for i, s in enumerate(segs):
            a, _, _, ola = model.encode(torch.from_numpy(s)[None], torch.tensor([len(s)]))
            n = int(ola[0])
            assert int(olb[i]) == n
            assert torch.equal(a[0, :n].argmax(-1), lb[i, :n].argmax(-1))
            assert float((a[0, :n] - lb[i, :n]).abs().max()) < 1e-3
