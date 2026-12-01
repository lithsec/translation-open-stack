# Characters wrong per language and recogniser, against the FLEURS transcripts, with each language's production hearer
# (Pair, Automatic, Standard) marked. Writes results.json and prints a table, worst first.
#   python3 -I score.py languages.json DATA RUNS results.json
import glob, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cer import cer
LANGS, DATA, RUNS, OUT = sys.argv[1:5]
langs = {l["code"]: l for l in json.load(open(LANGS))["languages"]}
res = {}
runs = [json.load(open(p)) | {"_system": os.path.basename(p).split("_")[0]} for p in sorted(glob.glob(os.path.join(RUNS, "*.json")))]
# Each language is scored on the sentences every recogniser of it answered (Omnilingual refuses audio over 40 s: a few
# long FLEURS recordings; production cuts an utterance at 10-15 s, so it never meets one).
common = {}
for d in runs:
    ok = {r["file"] for r in d["rows"] if not r.get("error")}
    common[d["code"]] = common.get(d["code"], ok) & ok
for d in runs:
    system = d["_system"]; l = langs[d["code"]]
    ref = {s["file"]: s["raw"] for s in json.load(open(os.path.join(DATA, l["fleurs"], "set.json")))}
    rows = d["rows"]; ok = [r for r in rows if not r.get("error") and r["file"] in common[d["code"]]]
    own = [r for r in rows if not r.get("error")]  # every sentence this recogniser answered, when that's more
    res.setdefault(d["code"], {})[system] = ({"cer_own": round(cer([(ref[r["file"]], r["hyp"]) for r in own]), 1),
                                              "sentences_own": len(own)} if len(own) > len(ok) else {}) | {
        "cer": round(cer([(ref[r["file"]], r["hyp"]) for r in ok]), 1), "sentences": len(ok), "errors": sum(1 for r in rows if r.get("error")),
        "empty": sum(1 for r in ok if not r["hyp"].strip()), "locale": d.get("locale")}
json.dump(res, open(OUT, "w"), ensure_ascii=False, indent=1, sort_keys=True)
hearer = lambda c: {"omni-7b": "omni7b", "omni": "omni300m"}.get(langs[c]["hear"]["standard"], langs[c]["hear"]["standard"])
table = []
for c, by in res.items():
    h = hearer(c); prod = by.get(h)
    table.append((prod["cer"] if prod else -1, c, langs[c]["name"], h, prod, by))
for cer_, c, name, h, prod, by in sorted(table, key=lambda t: -t[0]):
    others = ", ".join(f"{s} {v['cer']}" for s, v in by.items() if s != h)
    print(f"{c:8} {name:24} {h:6} {('%.1f%%' % prod['cer']) if prod else 'n/a':>7}  n={prod['sentences'] if prod else 0:<3} {others}")
