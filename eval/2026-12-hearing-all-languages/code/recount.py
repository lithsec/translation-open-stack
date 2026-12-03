# Correction (2026-12-03): rewrites the edit counts in runs/ (ref_chars, edits, hyp_chars per sentence) from the saved
# transcripts with cer.py's current normalisation (now also without Unicode format characters). Rows without counts
# (errors) are left as they are.
#   python3 -I recount.py languages.json DATA TRANSCRIPT_RUNS ../runs
import glob, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cer import lev, norm
LANGS, DATA, SRC, DST = sys.argv[1:5]
langs = {l["code"]: l for l in json.load(open(LANGS))["languages"]}
for p in sorted(glob.glob(os.path.join(DST, "*.json"))):
    d = json.load(open(p)); src = os.path.join(SRC, os.path.basename(p))
    hyp = {r["file"]: r.get("hyp", "") for r in json.load(open(src))["rows"]}
    ref = {s["file"]: s["raw"] for s in json.load(open(os.path.join(DATA, langs[d["code"]]["fleurs"], "set.json")))}
    moved = 0
    for r in d["rows"]:
        if "edits" not in r: continue
        rn, hn = norm(ref[r["file"]]), norm(hyp[r["file"]])
        new = {"ref_chars": len(rn), "edits": lev(rn, hn), "hyp_chars": len(hn)}
        moved += any(r[k] != v for k, v in new.items()); r.update(new)
    if moved:
        json.dump(d, open(p, "w"), ensure_ascii=False, indent=0)
        print(os.path.basename(p), moved)
