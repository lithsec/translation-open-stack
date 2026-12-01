# Multi-sentence clips for the Chirp 3 pieces test: the language's FLEURS set (the first 100, as fetch.py chose) in
# order, cut into runs of 4-6 consecutive sentences, each sentence trimmed of the silence its recording carries at
# each end (as ../../2026-10-real-voices/fetch_audio.to_pcm: 20 ms frames, loud = over a tenth of the recording's
# 90th-percentile level, 160 ms kept either side), joined by 0.6-1.5 s pauses (a last run of under 4 is left out) after a 1 s lead. Pauses and lead are
# faint room noise (Gaussian, RMS 0.002, about -54 dBFS), not digital silence. Sentences over 40 s are dropped.
# Each sentence is brought to a phone microphone's speech level (LEVEL, default 0.05: its 75th-percentile 100 ms RMS;
# a logged Pair call measured 0.05 on AirPods and 0.12 on the phone): FLEURS levels vary widely (Lao's are near 0.014,
# so the app's fixed 0.012 floor would chop it as no real microphone would). LEVEL=0 keeps the recordings' own level.
# Seeded (2026). Writes OUT/<code>/clipNN.raw (16 kHz mono PCM16) and OUT/<code>/clips.json: per clip the FLEURS
# files, and each sentence's start, speech end and end in ms. Reference text stays in DATA's set.json.
#   python3 -I pieces_clips.py DATA OUT km:km_kh lo:lo_la mn:mn_mn
import json, os, random, sys
import numpy as np, soundfile as sf
DATA, OUT = sys.argv[1:3]
RATE, FRAME, PAD = 16000, 320, 8
LEVEL = float(os.environ.get("LEVEL", "0.05"))

def trim(x):
    """(pcm int16, speech_end_samples): trimmed like fetch_audio.to_pcm; speech end = the last loud frame's end."""
    n = len(x) // FRAME
    rms = np.sqrt((x[: n * FRAME].astype(np.float64).reshape(n, FRAME) ** 2).mean(axis=1))
    loud = np.where(rms > max(np.percentile(rms, 90) * 0.1, 30))[0]
    if not len(loud): return x, len(x)
    lo, hi = max(0, loud[0] - PAD), min(n, loud[-1] + PAD + 1)
    if (hi - lo) < 0.4 * n: return x, (loud[-1] + 1) * FRAME
    return x[lo * FRAME: hi * FRAME], (loud[-1] + 1 - lo) * FRAME

def level(y, se):
    """Scaled so its 75th-percentile 100 ms RMS over the speech is LEVEL (peaks kept under 0.98)."""
    f = y[:se].astype(np.float64) / 32768; n = len(f) // 1600
    if n < 3: return y
    p75 = np.percentile(np.sqrt((f[: n * 1600].reshape(n, 1600) ** 2).mean(axis=1)), 75)
    g = min(LEVEL / max(p75, 1e-6), 0.98 / max(np.abs(f).max(), 1e-6) if len(f) else 1)
    return np.clip(np.round(y.astype(np.float64) * g), -32768, 32767).astype("<i2")

for spec in sys.argv[3:]:
    code, cfg = spec.split(":")
    rnd = random.Random(f"2026-{code}"); noise = np.random.default_rng([2026, ord(code[0]), ord(code[1])])
    sset = json.load(open(os.path.join(DATA, cfg, "set.json")))
    keep = []
    for s in sset:
        x, sr = sf.read(os.path.join(DATA, cfg, s["file"]), dtype="float32"); assert sr == RATE and x.ndim == 1
        x = (np.clip(x, -1, 1) * 32767).astype("<i2")  # as hear_chirp.py (the files are float WAV)
        if len(x) / RATE > 40: continue
        keep.append((s["file"], x))
    groups, i = [], 0
    while i < len(keep):
        k = rnd.randint(4, 6)
        if len(keep) - i >= 4: groups.append(keep[i: i + k])  # a last run under 4 sentences is left out
        i += k
    d = os.path.join(OUT, code); os.makedirs(d, exist_ok=True); clips = []
    hiss = lambda sec: np.clip(noise.normal(0, 0.002 * 32768, int(sec * RATE)), -32768, 32767).astype("<i2")
    for c, g in enumerate(groups):
        parts, marks, t = [hiss(1.0)], [], RATE
        for j, (f, x) in enumerate(g):
            y, se = trim(x)
            y = level(y, se) if LEVEL else y
            marks.append({"file": f, "start_ms": round(t / 16), "speech_end_ms": round((t + se) / 16), "end_ms": round((t + len(y)) / 16)})
            parts.append(y.astype("<i2")); t += len(y)
            gap = round(rnd.uniform(0.6, 1.5), 2); parts.append(hiss(gap)); t += int(gap * RATE)
        open(os.path.join(d, f"clip{c:02d}.raw"), "wb").write(np.concatenate(parts).tobytes())
        clips.append({"clip": f"clip{c:02d}", "seconds": round(t / RATE, 3), "sentences": marks})
    json.dump({"code": code, "cfg": cfg, "dropped_over_40s": len(sset) - len(keep), "clips": clips},
              open(os.path.join(d, "clips.json"), "w"), indent=1)
    print(code, len(clips), "clips", sum(len(c["sentences"]) for c in clips), "sentences",
          round(sum(c["seconds"] for c in clips) / 60, 1), "min", "dropped", len(sset) - len(keep), flush=True)
