# Lag per variant on a simulated clock. A unit's text is ready to translate at `ready` (units.py: close + Chirp round
# trip, in order; E: its flush; E2: flush + the re-hearing's round trip); sol translates units in order, each in its
# measured time, so the translation is done at max(ready, previous done) + solMs. The voice: its first audio 0.4 s
# after the text (TTS_S), never before the previous unit's voice ends; the voice lasts the English characters / 15.6
# per second (diagnostics 7MJNTFP6's English voice: 639 characters in 40.9 s; no catch-up speed-up modelled).
# Reported per variant:
#  - sentence end -> its translation text: from each sentence's speech end to the translation of the unit holding its
#    last audio (p50/p90);
#  - ... -> that unit's first audio (with the voice queue);
#  - speech age: every 100 ms of speech, from when it was said to its unit's translation (p50/p90): how far behind
#    the listener is, the figure the diagnostics' "15 s behind" describes; and the same at first audio.
#   python3 -I lag.py WORK LANG VARIANT...      (WORK/translated.json, WORK/clips/<lang>/clips.json)
import json, os, sys
import numpy as np
work, lang = sys.argv[1:3]
TTS_S, CPS = 0.4, 15.6
# SOL_FIXED=<s>: every translation takes this long instead of its measured time. sol's time barely depends on the
# text (a fit gave 3.1 s + 0.002 s per output character) but swung with load during the run (variant medians
# 2.6-3.4 s), so the fixed time compares the variants' cutting without the run's noise.
SOL_FIXED = os.environ.get("SOL_FIXED")
T = json.load(open(os.path.join(work, "translated.json")))
meta = {c["clip"]: c for c in json.load(open(os.path.join(work, "clips", lang, "clips.json")))["clips"]}
pct = lambda x, p: round(float(np.percentile(x, p)), 2)
res = {}
for v in sys.argv[3:]:
    se_txt, se_aud, age_txt, age_aud, sol = [], [], [], [], []
    for c in T[f"{lang}_{v}"]["clips"]:
        us = c["pieces"]; done = vend = 0.0
        for u in us:
            done = max(done, u["ready"]) + (float(SOL_FIXED) if SOL_FIXED else u.get("solMs", 0) / 1000); u["_done"] = done; sol.append(u.get("solMs", 0) / 1000)
            first = max(done + TTS_S, vend) if u.get("out") else done + TTS_S
            u["_audio"] = first; vend = first + len(u.get("out", "")) / CPS if u.get("out") else vend
        def holder(t):   # the first unit whose audio runs past t (speech in a gap between units goes with the next)
            return next((i for i, u in enumerate(us) if max(b for a, b in u["ranges"]) / 32000 > t), len(us) - 1)
        for s in meta[c["clip"]]["sentences"]:
            E = s["speech_end_ms"] / 1000; k = holder(E - 0.05)
            se_txt.append(us[k]["_done"] - E); se_aud.append(us[k]["_audio"] - E)
            t = s["speech_start_ms"] / 1000 + 0.05
            while t < E:
                k = holder(t); age_txt.append(us[k]["_done"] - t); age_aud.append(us[k]["_audio"] - t); t += 0.1
    res[v] = {"sentence_end_to_text": [pct(se_txt, 50), pct(se_txt, 90)], "sentence_end_to_audio": [pct(se_aud, 50), pct(se_aud, 90)],
              "speech_age_at_text": [pct(age_txt, 50), pct(age_txt, 90)], "speech_age_at_audio": [pct(age_aud, 50), pct(age_aud, 90)],
              "sol_s_p50": pct(sol, 50)}
    print(f"{lang} {v:4} sentence end -> text p50/p90 {res[v]['sentence_end_to_text']}  -> first audio {res[v]['sentence_end_to_audio']}  "
          f"speech age at text {res[v]['speech_age_at_text']}  at audio {res[v]['speech_age_at_audio']}  sol p50 {res[v]['sol_s_p50']} s")
json.dump(res, open(os.path.join(work, f"lag_{lang}{'_fixed' if SOL_FIXED else ''}.json"), "w"), indent=1)
