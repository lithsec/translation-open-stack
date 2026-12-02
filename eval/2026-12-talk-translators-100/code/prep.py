# #108's prep.py with N from the environment (default 100). Builds the item set: per language, the first N FLEURS sentence ids that every recogniser in the hearing eval
# answered, the recogniser whose transcript is the x->en source, the English reference and the language-x reference.
#   python3 -I prep.py HEARING_DIR DATA RUNS_DIRS(colon-separated) EN_TSV_DIR OUT_DIR
# Writes OUT_DIR/items.json (with texts: stays off-repo) and OUT_DIR/picks.json (ids and recognisers only).
import csv, io, json, os, sys
HEAR, DATA, RUNS, EN, OUT = sys.argv[1], sys.argv[2], sys.argv[3].split(":"), sys.argv[4], sys.argv[5]
N = int(os.environ.get("N", "100"))
STANDARD = ["azure", "azurert", "mai", "transcribe", "scribe", "gemini", "chirp3"]

langs = json.load(open(os.path.join(HEAR, "code/languages.json")))["languages"]
results = json.load(open(os.path.join(HEAR, "results.json")))

en = {}
for split in ("test", "dev", "train"):
    for r in csv.reader(io.StringIO(open(os.path.join(EN, f"{split}.tsv")).read()), delimiter="\t", quoting=csv.QUOTE_NONE):
        en.setdefault(r[0], r[2])

def run_rows(rec, code):
    for d in RUNS:
        p = os.path.join(d, f"{rec}_{code}.json")
        if os.path.exists(p):
            return {r["file"]: (r.get("hyp") or "").strip() for r in json.load(open(p))["rows"]}
    raise FileNotFoundError(f"{rec}_{code}")

def pick(res):
    std = {k: v["cer"] for k, v in res.items() if k in STANDARD and v.get("cer") is not None}
    best = min(std, key=std.get) if std else None
    omni = next((k for k in ("live7b", "omni7b") if k in res and res[k].get("cer") is not None), None)
    if omni and (best is None or res[omni]["cer"] <= std[best] - 3):
        return omni, res[omni]["cer"], best, (std[best] if best else None)
    return best, std[best], best, std[best]

items, picks = [], {}
for L in langs:
    code = L["code"]
    if code == "en" or code not in results:
        continue
    res = results[code]
    sset = json.load(open(os.path.join(DATA, L["fleurs"], "set.json")))
    recs = sorted(res)
    rows = {r: run_rows(r, code) for r in recs}
    rec, cer, best_std, best_std_cer = pick(res)
    chosen = []
    for s in sset:
        if all(rows[r].get(s["file"]) for r in recs) and s["id"] in en:
            chosen.append(s)
        if len(chosen) == N:
            break
    picks[code] = {"name": L["name"], "recogniser": rec, "cer": cer, "best_standard": best_std, "best_standard_cer": best_std_cer,
                   "recognisers": recs, "ids": [int(s["id"]) for s in chosen]}
    for s in chosen:
        items.append({"lang": code, "id": int(s["id"]), "heard": rows[rec][s["file"]], "ref_x": s["raw"], "ref_en": en[s["id"]]})
os.makedirs(OUT, exist_ok=True)
json.dump(items, open(os.path.join(OUT, "items.json"), "w"), ensure_ascii=False, indent=0)
json.dump(picks, open(os.path.join(OUT, "picks.json"), "w"), ensure_ascii=False, indent=1)
short = {k: len(v["ids"]) for k, v in picks.items() if len(v["ids"]) < N}
print(len(picks), "languages,", len(items), "items; short:", short)
print({k: v["recogniser"] for k, v in picks.items() if v["recogniser"] not in ("azure", "mai")})
