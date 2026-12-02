# What each variant's gate did, before any recogniser: pieces per minute, piece length, how many cuts fall inside a
# sentence (not in the pause between two), and the wait from a sentence's speech end to the close of the piece that
# holds it (the gate's share of the lag).   python3 -I gate_stats.py CLIPS_DIR GATE_DIR LANG VARIANT...
import json, os, sys
import numpy as np
clips_dir, gdir, lang = sys.argv[1:4]
meta = {c["clip"]: c for c in json.load(open(os.path.join(clips_dir, lang, "clips.json")))["clips"]}
pct = lambda x, p: round(float(np.percentile(x, p)), 2) if len(x) else None
out = {}
for v in sys.argv[4:]:
    d = json.load(open(os.path.join(gdir, f"{lang}_{v}.json")))
    n = mid = 0; lens, waits, secs, unsent = [], [], 0.0, 0; why = {}
    for c in d["clips"]:
        m = meta[c["clip"]]; ps = c["pieces"]; secs += m["seconds"]; n += len(ps)
        lens += [(p["b"] - p["a"]) / 32000 for p in ps]
        for p in ps: why[p["why"]] = why.get(p["why"], 0) + 1
        for p in ps[:-1]:
            cut = p["b"] / 32000
            if any(s["speech_start_ms"] / 1000 + 0.05 < cut < s["speech_end_ms"] / 1000 - 0.05 for s in m["sentences"]): mid += 1
        for s in m["sentences"]:
            E = s["speech_end_ms"] / 1000
            k = next((p for p in ps if p["b"] / 32000 > E - 0.05), ps[-1] if ps else None)   # the piece holding its last audio (as lag.py)
            if k is None: unsent += 1
            else: waits.append(k["close"] - E)
    out[v] = {"pieces": n, "per_min": round(60 * n / secs, 1), "piece_s_p50": pct(lens, 50), "piece_s_p90": pct(lens, 90),
              "cuts_inside_sentence": round(mid / max(1, n - len(d["clips"])), 3), "gate_wait_p50": pct(waits, 50),
              "gate_wait_p90": pct(waits, 90), "unsent": unsent, "why": why}
    print(f"{lang} {v:4} pieces {n:3} /min {out[v]['per_min']:5.1f}  piece s p50/p90 {pct(lens,50)}/{pct(lens,90)}  "
          f"cuts inside a sentence {mid/max(1,n-len(d['clips'])):.0%}  sentence end -> piece closed p50/p90 "
          f"{pct(waits,50)}/{pct(waits,90)} s  unsent {unsent}  {why}")
json.dump(out, open(os.path.join(gdir, f"stats_{lang}.json"), "w"), indent=1)
