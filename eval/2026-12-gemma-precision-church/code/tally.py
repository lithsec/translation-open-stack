# Unblinds the judges' JSONL (DATA/judgments/*.jsonl) with judge-key.json; per direction and candidate: mean adequacy
# and fluency (1-5), major-error and church-term rates, items; chrF++ against the Church's text (sacrebleu); median
# seconds per call for this run's candidates. Writes DATA/results.json and prints a table.
#   python3 -I tally.py ITEMS.json DATA_DIR LT_CALLS_DIR
import glob, json, os, statistics as st, sys
ITEMS, D, LT = sys.argv[1:4]
try:
    import sacrebleu
except ImportError:
    sacrebleu = None
data = json.load(open(ITEMS)); ref = {f"{i['lang']}|{i['dir']}|{i['id']}": i["ref"] for i in data["items"]}
key = json.load(open(os.path.join(D, "judge-key.json")))
texts, secs = {}, {}
for f in glob.glob(os.path.join(D, "calls", "*.jsonl")):
    for l in open(f):
        r = json.loads(l); texts[(r["translator"], r["key"])] = r["text"]; secs.setdefault(r["translator"], []).append(r["s"])
for t in ("gemma", "terra"):
    for l in open(os.path.join(LT, f"{t}.jsonl")):
        r = json.loads(l)
        if r["key"] in ref:
            texts[("lt-" + t, r["key"])] = r["text"]
g = {}
for f in sorted(glob.glob(os.path.join(D, "judgments", "*.jsonl"))):
    for l in open(f):
        l = l.strip()
        if not l.startswith("{"):
            continue
        j = json.loads(l); k = j["key"]
        for L, t in key[k].items():
            if L in j:
                g.setdefault((k.rsplit("|", 1)[0], t), []).append((k, j[L]))
res = {}
for (dirn, t), rows in sorted(g.items()):
    keys = [k for k, _ in rows]
    r = {"n": len(rows),
         "adequacy": round(st.mean(x["adequacy"] for _, x in rows), 2),
         "fluency": round(st.mean(x["fluency"] for _, x in rows), 2),
         "major_pct": round(100 * sum(bool(x["major"]) for _, x in rows) / len(rows), 1),
         "church_pct": round(100 * sum(bool(x["church"]) for _, x in rows) / len(rows), 1)}
    if sacrebleu:
        hyp = [texts.get((t, k), "") for k in keys]
        tok = "char" if dirn.split("|")[1] == "en-x" else None   # lo/km have no spaces between words
        r["chrf"] = round(sacrebleu.corpus_chrf(hyp, [[ref[k] for k in keys]], word_order=0 if tok else 2).score, 1)
    res.setdefault(dirn, {})[t] = r
out = {"directions": res, "median_s_per_call": {t: round(st.median(v), 2) for t, v in secs.items()}}
json.dump(out, open(os.path.join(D, "results.json"), "w"), indent=1)
for dirn, rows in res.items():
    print(f"\n{dirn}")
    for t, r in sorted(rows.items(), key=lambda kv: -kv[1]["adequacy"]):
        print(f"  {t:11} adeq {r['adequacy']:.2f}  flu {r['fluency']:.2f}  major {r['major_pct']:5.1f}%  "
              f"church {r['church_pct']:5.1f}%  chrF {r.get('chrf', '-')}  n {r['n']}")
print("\nmedian s/call (16 in flight):", out["median_s_per_call"])
