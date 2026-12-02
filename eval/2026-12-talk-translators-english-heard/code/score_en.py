# English hearing: CER (../2026-12-hearing-all-languages/code/cer.py: NFC, lower case, spaces and punctuation removed)
# and WER (NFC, lower case, punctuation and symbols removed, split on spaces) against the FLEURS English transcript
# (the `raw` column, as the hearing eval scores). Pooled over the unique sentences, and over the 6,929 direction-sentences
# (each language's ids; a sentence counts once per language that uses it), and per language.
#   python3 -I score_en.py AUDIO_DIR/set.json HEARD.json ITEMS_JSON OUT.json
import json, os, sys, unicodedata
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../2026-12-hearing-all-languages/code"))
from cer import norm, lev
SET, HEARD, ITEMS, OUT = sys.argv[1:5]
ref = {int(s["id"]): s["raw"] for s in json.load(open(SET))}
hyp = {r["id"]: r for r in json.load(open(HEARD))["rows"]}

def words(s):
    s = "".join(" " if unicodedata.category(c)[0] in "PS" else c for c in unicodedata.normalize("NFC", s).lower())
    return s.split()

def errs(i):
    h = hyp[i]["hyp"]
    return lev(norm(ref[i]), norm(h)), len(norm(ref[i])), lev(words(ref[i]), words(h)), len(words(ref[i]))

per = {i: errs(i) for i in ref}
def pool(ids):
    ce = sum(per[i][0] for i in ids); cn = sum(per[i][1] for i in ids); we = sum(per[i][2] for i in ids); wn = sum(per[i][3] for i in ids)
    return {"sentences": len(ids), "cer": round(100 * ce / cn, 2), "wer": round(100 * we / wn, 2),
            "exact": sum(1 for i in ids if per[i][2] == 0)}
items = json.load(open(ITEMS))
uses = [i for v in items.values() for i in v["ids"]]
out = {"recogniser": "azure fast transcription, en-US", "unique": pool(sorted(ref)), "direction_sentences": pool(uses),
       "errors": sum(1 for r in hyp.values() if r.get("error")), "empty": sum(1 for r in hyp.values() if not r["hyp"].strip()),
       "audio_seconds": round(sum((r.get("audio_ms") or 0) for r in hyp.values()) / 1000, 1),
       "by_language": {l: pool(v["ids"]) for l, v in items.items()},
       "by_sentence": {str(i): {"cer": round(100 * per[i][0] / max(per[i][1], 1), 1), "wer": round(100 * per[i][2] / max(per[i][3], 1), 1)} for i in sorted(ref)}}
json.dump(out, open(OUT, "w"), indent=1)
print({k: out[k] for k in ("unique", "direction_sentences", "errors", "empty", "audio_seconds")})
