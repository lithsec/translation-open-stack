# Reference-based scores, no LLM judge: COMET-22 (Unbabel/wmt22-comet-da, Apache 2.0; source, candidate, reference)
# and chrF++ (sacrebleu, word order 2), each candidate against the FLEURS (FLORES for ht) reference text. Sentence
# scores are averaged per direction; chrF++ is corpus-level per direction. COMET-22's encoder (XLM-R) was not trained
# on Haitian Creole, so ht's COMET is less reliable than its chrF++.
#   /workspace/venv_comet/bin/python -I score_mt.py ITEMS.json DATA_DIR      (DATA/calls/<sys>.jsonl)
# Writes DATA/mt_scores.json: {lang: {dir: {sys: {"n", "comet", "chrf"}}}} and DATA/mt_comet_sent.jsonl.
import glob, json, os, sys
from comet import download_model, load_from_checkpoint
from sacrebleu.metrics import CHRF
ITEMS, D = sys.argv[1], sys.argv[2]
data = json.load(open(ITEMS))
calls = {}
for f in glob.glob(os.path.join(D, "calls", "*.jsonl")):
    for l in open(f):
        r = json.loads(l)
        calls[(r["translator"], r["key"])] = r["text"]
systems = sorted({s for s, _ in calls})
rows = []
for it in data["items"]:
    for d in ("x-en", "en-x"):
        key = f"{it['lang']}|{d}|{it['id']}"
        src, ref = (it["ref_x"], it["ref_en"]) if d == "x-en" else (it["ref_en"], it["ref_x"])
        for s in systems:
            if (s, key) in calls:
                rows.append({"sys": s, "key": key, "lang": it["lang"], "dir": d, "src": src, "mt": calls[(s, key)], "ref": ref})
model = load_from_checkpoint(download_model("Unbabel/wmt22-comet-da"))
out = model.predict([{"src": r["src"], "mt": r["mt"], "ref": r["ref"]} for r in rows], batch_size=64, gpus=1)
with open(os.path.join(D, "mt_comet_sent.jsonl"), "w") as f:
    for r, sc in zip(rows, out.scores):
        r["comet"] = sc
        f.write(json.dumps({"sys": r["sys"], "key": r["key"], "comet": round(sc, 4)}) + "\n")
res = {}
chrf = CHRF(word_order=2)
for lang in data["langs"]:
    for d in ("x-en", "en-x"):
        for s in systems:
            rs = [r for r in rows if r["lang"] == lang and r["dir"] == d and r["sys"] == s]
            if not rs:
                continue
            res.setdefault(lang, {}).setdefault(d, {})[s] = {
                "n": len(rs), "comet": round(100 * sum(r["comet"] for r in rs) / len(rs), 2),
                "chrf": round(chrf.corpus_score([r["mt"] for r in rs], [[r["ref"] for r in rs]]).score, 2)}
json.dump(res, open(os.path.join(D, "mt_scores.json"), "w"), indent=1)
print("done", len(rows), "scored")
