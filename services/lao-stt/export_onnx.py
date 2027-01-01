#!/usr/bin/env python3
"""Image build (the Dockerfile's export stage): the pinned Lao FastConformer .nemo -> the ONNX files fc_stream.py
runs, then a check that the graphs give NeMo's own streaming numbers.

    python3 export_onnx.py OUT_DIR [SRC_DIR]

SRC_DIR holds the pinned fastconformer-streaming-lao.nemo and the card's streaming.py, checked by hash (the image
build stages them: the Hugging Face repo is gated, so a build cannot download them). Without it they are downloaded
at the pinned revision with the caller's Hugging Face login.

Writes OUT_DIR/
  encoder.onnx, encoder-first.onnx, encoder.weights   the cache-aware encoder at look-ahead 1040 ms ([70,13]);
                                                      -first has the pre-encode drop set to 0 (a stream's first
                                                      chunk drops none); both graphs read one weights file
  decoder_joint.onnx                                  the RNN-T prediction net + joint
  logmel.npz                                          the preprocessor's mel filterbank, window and constants
  stream.json                                         tokens, chunk sizes, cache shapes, the model's pin
  LICENSE.model.txt                                   CC-BY-4.0 attribution

The model: LuoYiSULIXAY/fastconformer-streaming-lao at MODEL_REVISION (CC-BY-4.0). README.md, Licence.
"""
import hashlib
import json
import logging
import math
import os
import shutil
import sys

MODEL_REPO = "LuoYiSULIXAY/fastconformer-streaming-lao"
MODEL_REVISION = "588013019e5315d5fab95d6f1442ec0b57edd824"   # refs/main on 2026-12-11, the one the evals measured
MODEL_FILE = "fastconformer-streaming-lao.nemo"
MODEL_SHA256 = "8dc6d0f53fcd8813b380453de2b78aef5bb46fa2c437d5392476414f9308b6cc"
CARD_FILE = "streaming.py"
CARD_SHA256 = "f3621b6c42286aed5a6fe80b85575f1ac4450cfc139cac9e054e27ba9b958a24"
ATT_CONTEXT = [70, 13]   # look-ahead 1040 ms, 1120 ms chunks: the eval's F-stream

# Weights variants. "stock" is the published model above. "church-b" is a PRIVATE fine-tune of it (same architecture,
# tokenizer and streaming config, so this export and fc_stream.py are unchanged) for one congregation's own rooms:
# never published, built only from a private bucket copy into the private Artifact Registry, and other churches keep
# "stock". The variant comes from FC_LAO_VARIANT or a VARIANT file beside the staged model (deploy.sh writes it).
VARIANTS = {
    "stock": (MODEL_FILE, MODEL_SHA256),
    "church-b": ("fc-lao-church-b.nemo", "bf8809764262233b56f0947520f75b5489598ed7ceb2f3060aed2daa33de3e46"),
    # church-c: the same mix trained with leading/trailing silence padding (fewer dropped openings after silence);
    # church-c1500 is a later checkpoint of the same run, kept for comparison only (dev did not pick it).
    "church-c": ("fc-lao-church-c.nemo", "54afcdafa97a1c026f30cf8f91a6b59f7d86d9fa86ffefe59b64fb12720c7fc2"),
    "church-c1500": ("fc-lao-church-c1500.nemo", "6d335303375974bd6fbcb57dc5f9c2c37ac7a27fb5f7e56ae58cd1aed29b0172"),
}

ATTRIBUTION = f"""Lao speech recognition: FastConformer Streaming Lao
  {MODEL_REPO} (revision {MODEL_REVISION[:12]}), licensed CC-BY-4.0
  (https://creativecommons.org/licenses/by/4.0/).
  Developed by VILAIPHONE Sulixay, Savath Saypadith, Makmeephon Xaysana and SOUNAKHEN Phonesavanh (CEIT),
  in collaboration with and supported by Laligence.
  Base model: NVIDIA FastConformer Hybrid Large Streaming Multi
  (nvidia/stt_en_fastconformer_hybrid_large_streaming_multi), CC-BY-4.0.
Changes: converted to ONNX (the encoder with its streaming caches at look-ahead 1040 ms, and the RNN-T decoder and
joint); the weights are unchanged.
"""
ATTRIBUTION_FT = ATTRIBUTION.replace("the weights are unchanged.", "the weights were further fine-tuned by Lithos "
                                     "(private, for one congregation's own use) on church speech and FLEURS Lao "
                                     "(CC BY 4.0).")


def variant(src=None):
    v = os.environ.get("FC_LAO_VARIANT") or (open(os.path.join(src, "VARIANT")).read().strip()
                                             if src and os.path.exists(os.path.join(src, "VARIANT")) else "stock")
    if v not in VARIANTS:
        raise SystemExit(f"[export] unknown variant {v!r}")
    return v


VARIANT = "stock"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def pinned(name, digest, src=None):
    """The pinned file `name` from SRC_DIR, else from the Hub at MODEL_REVISION; refused unless its hash is pinned."""
    if src:
        path = os.path.join(src, name)
    else:
        from huggingface_hub import hf_hub_download
        path = hf_hub_download(MODEL_REPO, name, revision=MODEL_REVISION)
    if sha256(path) != digest:
        raise SystemExit(f"[export] {name} is not the pinned file")
    return path


def load_model(src=None):
    from nemo.collections.asr.models import ASRModel
    name, digest = VARIANTS[variant(src)]
    if name != MODEL_FILE and not src:
        raise SystemExit("[export] a private variant is only read from SRC_DIR")
    path = pinned(name, digest, src)
    m = ASRModel.restore_from(path, map_location="cpu").eval()
    m.change_decoding_strategy(decoder_type="rnnt")
    m.encoder.set_default_att_context_size(ATT_CONTEXT)
    return m


def same_positions(enc):
    """NeMo's table of positions (sines and cosines), which the graphs hold as a constant, by its own float32 formula
    but each step computed in float64 and rounded. torch's own float32 functions differ in the last bit between
    machines, and the export would then have another hash on each (models.lock lists one)."""
    import numpy as np
    import torch
    pe = enc.pos_enc.pe
    n, d = (pe.shape[1] + 1) // 2, pe.shape[2]
    scale = np.float32(-(math.log(10000.0) / d))
    div = np.array([math.exp(float(np.float32(i) * scale)) for i in range(0, d, 2)], np.float32)
    at = (np.arange(n - 1, -n, -1, dtype=np.float32)[:, None] * div).astype(np.float64)
    table = np.empty((2 * n - 1, d), np.float32)
    table[:, 0::2] = np.vectorize(math.sin)(at)
    table[:, 1::2] = np.vectorize(math.cos)(at)
    table = torch.from_numpy(table)[None]
    worst = float((table - pe).abs().max())
    if table.shape != pe.shape or worst > 1e-3:
        raise SystemExit(f"[export] the position table is not NeMo's (max |diff| {worst:.2e})")
    print(f"[export] position table: max |diff| to this machine's own {worst:.2e}", flush=True)
    enc.pos_enc.pe = table.to(pe.dtype)


def export(m, out, tmp):
    import numpy as np
    import torch
    enc = m.encoder
    same_positions(enc)
    m.set_export_config({"decoder_type": "rnnt", "cache_support": "True"})
    m.export(os.path.join(tmp, "main.onnx"), check_trace=False)          # encoder-main.onnx, decoder_joint-main.onnx
    # The first chunk: the same graph with no pre-encode drop. setup_streaming_params() resets the drop (and export
    # may run it), so it is set after every run of it.
    orig = enc.setup_streaming_params

    def no_drop(*a, **k):
        orig(*a, **k)
        enc.streaming_cfg.drop_extra_pre_encoded = 0
    enc.setup_streaming_params = no_drop
    enc.setup_streaming_params()
    m.export(os.path.join(tmp, "first.onnx"), check_trace=False)
    enc.setup_streaming_params = orig
    enc.setup_streaming_params()
    pack(os.path.join(tmp, "encoder-main.onnx"), os.path.join(tmp, "encoder-first.onnx"), out)
    # shutil.move, not os.replace: tmp (the system temp dir) and out are often on different filesystems (a pod's
    # container disk and its /workspace volume), where a rename fails with EXDEV.
    shutil.move(os.path.join(tmp, "decoder_joint-main.onnx"), os.path.join(out, "decoder_joint.onnx"))

    f = m.preprocessor.featurizer
    guard = f.log_zero_guard_value_fn(torch.zeros(1)) if callable(f.log_zero_guard_value_fn) else f.log_zero_guard_value
    assert f.log_zero_guard_type == "add" and f.mag_power == 2.0 and f.normalize not in ("per_feature", "all_features") and f.frame_splicing == 1
    np.savez(os.path.join(out, "logmel.npz"), fb=f.fb.squeeze(0).numpy().astype(np.float32),
             window=f.window.numpy().astype(np.float32), n_fft=f.n_fft, hop=f.hop_length, win=f.win_length,
             preemph=f.preemph, guard=float(guard))
    sc = enc.streaming_cfg
    c = enc.get_initial_cache_state(batch_size=1)
    cfg = dict(model=f"{MODEL_REPO}@{MODEL_REVISION[:8]}" + ("" if VARIANT == "stock" else f"+{VARIANT}"), licence="CC-BY-4.0", att_context_size=ATT_CONTEXT,
               tokens=m.tokenizer.ids_to_tokens(list(range(m.tokenizer.vocab_size))),
               chunk_size=list(sc.chunk_size), shift_size=list(sc.shift_size),
               pre_encode_cache_size=list(sc.pre_encode_cache_size),
               cache_shapes=[[1, c[0].shape[0], *c[0].shape[2:]], [1, c[1].shape[0], *c[1].shape[2:]]],
               pred_hidden=int(m._cfg.decoder.prednet.pred_hidden))
    with open(os.path.join(out, "stream.json"), "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, ensure_ascii=False)
    with open(os.path.join(out, "LICENSE.model.txt"), "w", encoding="utf-8") as fh:
        fh.write(ATTRIBUTION if VARIANT == "stock" else ATTRIBUTION_FT)


def pack(main_path, first_path, out):
    """Both encoder graphs on one weights file: the first-chunk graph's initializers that equal the main graph's
    (by bytes) point at the same offsets."""
    import onnx
    from onnx import numpy_helper

    def key(t):
        raw = t.raw_data if t.raw_data else numpy_helper.to_array(t).tobytes()
        return hashlib.sha256(raw).hexdigest(), t.data_type, tuple(t.dims)
    a = onnx.load(main_path)
    keys = [key(t) for t in a.graph.initializer]
    onnx.save_model(a, os.path.join(out, "encoder.onnx"), save_as_external_data=True, all_tensors_to_one_file=True,
                    location="encoder.weights", size_threshold=1024)
    saved = onnx.load(os.path.join(out, "encoder.onnx"), load_external_data=False)
    where = {k: t for k, t in zip(keys, saved.graph.initializer) if t.data_location == onnx.TensorProto.EXTERNAL}
    b = onnx.load(first_path)
    shared = 0
    for t in b.graph.initializer:
        r = where.get(key(t))
        if r is None:
            continue
        for field in ("raw_data", "float_data", "int32_data", "int64_data"):
            t.ClearField(field)
        t.data_location = onnx.TensorProto.EXTERNAL
        del t.external_data[:]
        for e in r.external_data:
            t.external_data.add(key=e.key, value=e.value)
        shared += 1
    onnx.save_model(b, os.path.join(out, "encoder-first.onnx"))
    print(f"[export] encoder graphs share {shared} of {len(b.graph.initializer)} initializers", flush=True)


def check(m, out, src=None):
    """The ONNX graphs against NeMo's own stream step on a synthetic chunk sequence, and the full stream
    (fc_stream.py) against the model card's Streamer on synthetic tones: same numbers, same tokens."""
    import numpy as np
    import onnxruntime as ort
    import torch
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import fc_stream
    rng = np.random.default_rng(7)
    enc = m.encoder
    sc = enc.streaming_cfg
    so = ort.SessionOptions()
    so.intra_op_num_threads = 1
    main = ort.InferenceSession(os.path.join(out, "encoder.onnx"), so, providers=["CPUExecutionProvider"])
    first = ort.InferenceSession(os.path.join(out, "encoder-first.onnx"), so, providers=["CPUExecutionProvider"])
    cache = enc.get_initial_cache_state(batch_size=1)
    worst = 0.0
    states = []   # (cache_last_channel, cache_last_time, cache_last_channel_len) before each later chunk, batch first
    with torch.inference_mode():
        for i in range(4):
            n = sc.chunk_size[0] if i == 0 else sc.chunk_size[1] + sc.pre_encode_cache_size[1]
            x = torch.from_numpy(rng.standard_normal((1, 80, n)).astype(np.float32) * 3 - 8)
            ref = enc.cache_aware_stream_step(processed_signal=x, processed_signal_length=torch.tensor([n]),
                                              cache_last_channel=cache[0], cache_last_time=cache[1],
                                              cache_last_channel_len=cache[2], keep_all_outputs=False,
                                              drop_extra_pre_encoded=0 if i == 0 else sc.drop_extra_pre_encoded)
            got = (first if i == 0 else main).run(None, {
                "audio_signal": x.numpy(), "length": np.array([n], np.int64),
                "cache_last_channel": cache[0].transpose(0, 1).numpy(),
                "cache_last_time": cache[1].transpose(0, 1).numpy(), "cache_last_channel_len": cache[2].numpy()})
            assert got[0].shape == tuple(ref[0].shape), (got[0].shape, ref[0].shape)
            worst = max(worst, float(np.abs(got[0] - ref[0].numpy()).max()))
            cache = (ref[2], ref[3], ref[4])
            states.append(tuple(c.transpose(0, 1).numpy() if j < 2 else c.numpy() for j, c in enumerate(cache)))
    print(f"[export] encoder ONNX v NeMo stream step, 4 chunks: max |diff| {worst:.2e}", flush=True)
    if worst > 1e-3:
        raise SystemExit("[export] the ONNX encoder does not match NeMo's stream step")
    check_batch(main, states, sc.chunk_size[1] + sc.pre_encode_cache_size[1], rng)

    import importlib.util
    spec = importlib.util.spec_from_file_location("card_streaming", pinned(CARD_FILE, CARD_SHA256, src))
    card = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(card)
    fm = fc_stream.Model(out)
    t = np.arange(16000 * 6) / 16000
    audio = (0.1 * np.sin(2 * np.pi * (180 + 60 * np.sin(2 * np.pi * 0.7 * t)) * t)
             * (np.sin(2 * np.pi * 2.5 * t) > 0) + 0.01 * rng.standard_normal(len(t))).astype(np.float32)
    ref, got = card.Streamer(m), fc_stream.Stream(fm)
    rt, gt = [], []
    for i in range(0, len(audio), 1600):
        ref.push(audio[i:i + 1600])
        got.push(audio[i:i + 1600])
        ref.advance()
        got.advance()
        rt.append(ref.text.strip())
        gt.append(got.text.strip())
    ref.advance(final=True)
    got.advance(final=True)
    if rt + [ref.text.strip()] != gt + [got.text.strip()] or ref.step != got.step:
        raise SystemExit("[export] fc_stream does not follow the model card's Streamer")
    print(f"[export] fc_stream v the card's Streamer on 6 s of tones: {got.step} chunks, same text at every push "
          f"({len(got.ids)} tokens)", flush=True)


def check_batch(sess, states, n, rng):
    """The batch engine (fc_batch.py) runs streams at different points in one call: rows whose caches hold different
    lengths (cache_last_channel_len) must each get what they get alone."""
    import numpy as np
    rows = [(rng.standard_normal((1, 80, n)).astype(np.float32) * 3 - 8, s) for s in states]
    alone = [sess.run(None, {"audio_signal": x, "length": np.array([n], np.int64), "cache_last_channel": s[0],
                             "cache_last_time": s[1], "cache_last_channel_len": s[2]}) for x, s in rows]
    got = sess.run(None, {"audio_signal": np.concatenate([x for x, _ in rows]),
                          "length": np.full(len(rows), n, np.int64),
                          "cache_last_channel": np.concatenate([s[0] for _, s in rows]),
                          "cache_last_time": np.concatenate([s[1] for _, s in rows]),
                          "cache_last_channel_len": np.concatenate([s[2] for _, s in rows])})
    worst = max(float(np.abs(got[j][i] - alone[i][j][0]).max()) for i in range(len(rows)) for j in (0, 2, 3))
    lens = [int(s[2][0]) for _, s in rows]
    print(f"[export] encoder batch of {len(rows)} (cache lengths {lens}) v each row alone: max |diff| {worst:.2e}",
          flush=True)
    if worst > 1e-3 or len(set(lens)) < 2:
        raise SystemExit("[export] the encoder's batch rows do not each match a one-row run")


def main():
    out = sys.argv[1]
    src = sys.argv[2] if len(sys.argv) > 2 else None
    global VARIANT
    VARIANT = variant(src)
    print(f"[export] variant {VARIANT}", flush=True)
    os.makedirs(out, exist_ok=True)
    logging.disable(logging.WARNING)
    import tempfile
    m = load_model(src)
    with tempfile.TemporaryDirectory() as tmp:
        export(m, out, tmp)
    check(m, out, src)
    for f in sorted(os.listdir(out)):
        print(f"[export] {f} {os.path.getsize(os.path.join(out, f)) / 1e6:.1f} MB", flush=True)


if __name__ == "__main__":
    main()
