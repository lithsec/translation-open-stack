# Characters wrong per variant: each clip's units' text joined against its sentences' FLEURS transcripts joined
# (../2026-12-hearing-all-languages/code/cer.py: NFC, lower case, no spaces or punctuation), summed over clips;
# with the units per minute of audio and the units' text length.   python3 -I score_cer.py WORK LANG VARIANT...
import json, os, sys
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "2026-12-hearing-all-languages", "code"))
from cer import lev, norm
# DATA (env): set.json per language (FLEURS transcripts) and en_by_id.json (English references by FLEURS id).
DATA = os.path.expanduser(os.environ.get("DATA", "~/dev/kmcont-eval/data"))
CFG = {"km": "km_kh", "lo": "lo_la", "ht": "ht_ht"}
work, lang = sys.argv[1:3]
ref = {s["file"]: s["raw"] for s in json.load(open(os.path.join(DATA, CFG[lang], "set.json")))}
meta = {c["clip"]: c for c in json.load(open(os.path.join(work, "clips", lang, "clips.json")))["clips"]}
res = {}
for v in sys.argv[3:]:
    d = json.load(open(os.path.join(work, "units", f"{lang}_{v}.json")))
    e = n = 0; secs = 0.0; chars = []
    for c in d["clips"]:
        m = meta[c["clip"]]; secs += m["seconds"]
        r = norm(" ".join(ref[s["file"]] for s in m["sentences"])); h = norm(" ".join(p.get("hyp", "") for p in c["pieces"]))
        e += lev(r, h); n += len(r); chars += [len(norm(p.get("hyp", ""))) for p in c["pieces"]]
    units = sum(len(c["pieces"]) for c in d["clips"])
    res[v] = {"cer_pct": round(100 * e / n, 1), "units": units, "units_per_min": round(60 * units / secs, 1),
              "unit_chars_p50": int(np.median(chars)), "unit_chars_p90": int(np.percentile(chars, 90))}
    print(f"{lang} {v:4} CER {res[v]['cer_pct']:5.1f}%  units {units} ({res[v]['units_per_min']}/min)  unit chars p50/p90 {res[v]['unit_chars_p50']}/{res[v]['unit_chars_p90']}")
json.dump(res, open(os.path.join(work, f"cer_{lang}.json"), "w"), indent=1)
