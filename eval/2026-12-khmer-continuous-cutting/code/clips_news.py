# Continuous, news-style clips: a language's FLEURS set (the first 100 test recordings, as
# ../2026-12-hearing-all-languages/code/fetch.py chose) in order, consecutive sentences joined with short pauses into
# clips of 60-120 s. Each sentence is trimmed and levelled as that eval's pieces_clips.py does (20 ms frames, loud =
# over a tenth of the recording's 90th-percentile level, 160 ms kept either side; 75th-percentile 100 ms RMS brought
# to LEVEL 0.05, a phone microphone's speech level). The pause between one sentence's last loud frame and the next
# one's first is drawn per join: 0.25-0.6 s (85%) or 0.8-1.2 s (15%); the trimmed edges count toward it, so the
# speech-to-speech gap is the drawn pause, not the pause plus the kept edges. Pauses, a 1 s lead and a 2 s tail
# are faint room noise (Gaussian, RMS 0.002). Sentences over 40 s are dropped. Seeded (2026-news-<code>).
# Writes OUT/<code>/clipNN.raw (16 kHz mono PCM16) and OUT/<code>/clips.json: per clip the FLEURS files and each
# sentence's start, speech start, speech end and end in ms, and the pause drawn after it.
#   python3 -I clips_news.py DATA OUT km:km_kh lo:lo_la ht:ht_ht
import json, os, random, sys
import numpy as np, soundfile as sf
DATA, OUT = sys.argv[1:3]
RATE, FRAME, PAD = 16000, 320, 8
LEVEL = 0.05

def trim(x):
    """(pcm, first loud sample, last loud sample end), trimmed as pieces_clips.trim."""
    n = len(x) // FRAME
    rms = np.sqrt((x[: n * FRAME].astype(np.float64).reshape(n, FRAME) ** 2).mean(axis=1))
    loud = np.where(rms > max(np.percentile(rms, 90) * 0.1, 30))[0]
    if not len(loud): return x, 0, len(x)
    lo, hi = max(0, loud[0] - PAD), min(n, loud[-1] + PAD + 1)
    if (hi - lo) < 0.4 * n: return x, loud[0] * FRAME, (loud[-1] + 1) * FRAME
    return x[lo * FRAME: hi * FRAME], (loud[0] - lo) * FRAME, (loud[-1] + 1 - lo) * FRAME

def level(y, se):
    f = y[:se].astype(np.float64) / 32768; n = len(f) // 1600
    if n < 3: return y
    p75 = np.percentile(np.sqrt((f[: n * 1600].reshape(n, 1600) ** 2).mean(axis=1)), 75)
    g = min(LEVEL / max(p75, 1e-6), 0.98 / max(np.abs(f).max(), 1e-6) if len(f) else 1)
    return np.clip(np.round(y.astype(np.float64) * g), -32768, 32767).astype("<i2")

for spec in sys.argv[3:]:
    code, cfg = spec.split(":")
    rnd = random.Random(f"2026-news-{code}"); noise = np.random.default_rng([2026, 7, ord(code[0]), ord(code[1])])
    sset = json.load(open(os.path.join(DATA, cfg, "set.json")))
    keep = []
    for s in sset:
        x, sr = sf.read(os.path.join(DATA, cfg, s["file"]), dtype="float32"); assert sr == RATE and x.ndim == 1
        x = (np.clip(x, -1, 1) * 32767).astype("<i2")
        if len(x) / RATE > 40: continue
        y, ss, se = trim(x)
        keep.append((s["file"], level(y, se), ss, se))
    hiss = lambda n: np.clip(noise.normal(0, 0.002 * 32768, max(0, int(n))), -32768, 32767).astype("<i2")
    groups, i = [], 0
    while i < len(keep):
        target, g, sec = rnd.uniform(60, 120), [], 0.0
        while i < len(keep) and sec < target and not (sec >= 60 and sec + len(keep[i][1]) / RATE > 120):
            g.append(keep[i]); sec += len(keep[i][1]) / RATE + 0.5; i += 1
        if sec >= 30 or not groups: groups.append(g)
        else: groups[-1] += g          # a short last run joins the clip before it
    d = os.path.join(OUT, code); os.makedirs(d, exist_ok=True); clips = []
    for c, g in enumerate(groups):
        parts, marks, t = [hiss(RATE)], [], RATE
        g = [list(x) for x in g]
        for j, (f, y, ss, se) in enumerate(g):
            m = {"file": f, "start_ms": round(t / 16), "speech_start_ms": round((t + ss) / 16),
                 "speech_end_ms": round((t + se) / 16), "end_ms": round((t + len(y)) / 16)}
            if j + 1 < len(g):
                pause = round(rnd.uniform(0.8, 1.2) if rnd.random() < 0.15 else rnd.uniform(0.25, 0.6), 2)
                m["pause_after_s"] = pause
                gap = int(pause * RATE) - (len(y) - se) - g[j + 1][2]   # the kept edges count toward the pause
                if gap < 0:   # edges longer than the pause: shorten both, half each (what is left of an edge, at most)
                    a = min(-gap // 2, len(y) - se); y = y[: len(y) - a]; b = min(-gap - a, g[j + 1][2])
                    g[j + 1][1] = g[j + 1][1][b:]; g[j + 1][2] -= b; g[j + 1][3] -= b
                    m["end_ms"] = round((t + len(y)) / 16)
            parts.append(y); t += len(y)
            if j + 1 < len(g):
                parts.append(hiss(gap)); t += max(0, gap)
            marks.append(m)
        parts.append(hiss(2 * RATE)); t += 2 * RATE
        open(os.path.join(d, f"clip{c:02d}.raw"), "wb").write(np.concatenate(parts).tobytes())
        clips.append({"clip": f"clip{c:02d}", "seconds": round(t / RATE, 3), "sentences": marks})
    json.dump({"code": code, "cfg": cfg, "dropped_over_40s": len(sset) - len(keep), "clips": clips},
              open(os.path.join(d, "clips.json"), "w"), indent=1)
    print(code, len(clips), "clips", sum(len(c["sentences"]) for c in clips), "sentences",
          round(sum(c["seconds"] for c in clips) / 60, 1), "min", "clip s", [round(c["seconds"]) for c in clips], flush=True)
