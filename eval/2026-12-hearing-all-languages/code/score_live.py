# Akan and Kinyarwanda heard again through the live omni-stt-7b service (2026-12-01, revision omni-stt-7b-00031-quq,
# image omni-stt:5e7c028-7b: Akan sent as aka_Latn), one signed /listen per clip with langs=ak or langs=rw
# (services/omni-stt/client.mjs --speed 0, 5 streams at once, the clips converted to PCM16 16 kHz). Scores the client's
# outputs with cer.py and writes edit counts only (no transcripts).
#   python3 -I score_live.py DATA OUTS runs_extra_live     (OUTS/<ak|rw>/<file>.json, client.mjs's --out)
import json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cer import lev, norm
DATA, OUTS, DEST = sys.argv[1:4]
os.makedirs(DEST, exist_ok=True)
for code, data in (("ak", "ak_gh"), ("rw", "rw_rw")):
    ref = {s["file"]: s["raw"] for s in json.load(open(os.path.join(DATA, data, "set.json")))}
    rows = []
    for f, raw in ref.items():
        o = json.load(open(os.path.join(OUTS, code, f + ".json")))
        rn, hn = norm(raw), norm(o["heard"])
        rows.append({"file": f, "ref_chars": len(rn), "edits": lev(rn, hn), "hyp_chars": len(hn),
                     "digits": bool(re.search(r"[0-9]", raw + o["heard"])), "utterances": len(o["utterances"])})
    cer = round(100 * sum(r["edits"] for r in rows) / sum(r["ref_chars"] for r in rows), 1)
    print(code, cer, len(rows))
    json.dump({"code": code, "service": "omni-stt-7b revision omni-stt-7b-00031-quq (image omni-stt:5e7c028-7b)", "langs": code,
               "speed": 0, "rows": rows}, open(os.path.join(DEST, f"omni7blive_{code}.json"), "w"), ensure_ascii=False, indent=0)
