# Unblinds DIR/judgments/*.jsonl with judge-key.json; per set (domain/flores), direction and candidate: adequacy,
# fluency, major and term rates, chrF (char for lo/km targets, chrF++ into English). python3 -I tally.py ITEMS DIR HYMT
import glob, json, os, statistics as st, sys
import sacrebleu
ITEMS, D, HY = sys.argv[1:4]
data = json.load(open(ITEMS)); ref = {f"{i['lang']}|{i['dir']}|{i['id']}": i["ref"] for i in data["items"]}
key = json.load(open(os.path.join(D, "judge-key.json")))
texts, secs = {}, {}
for f in glob.glob(os.path.join(D, "calls", "*.jsonl")):
    for l in open(f):
        r = json.loads(l); texts[(r["translator"], r["key"])] = r["text"]; secs.setdefault(r["translator"], []).append(r["s"])
for l in open(HY):
    r = json.loads(l); texts[("hymt", r["key"])] = r["text"]
g = {}
for f in sorted(glob.glob(os.path.join(D, "judgments", "*.jsonl"))):
    for l in open(f):
        l = l.strip()
        if not l.startswith("{"):
            continue
        j = json.loads(l); k = j["key"]
        grp = ("flores|" if k.split("|")[2].startswith("fl-") else "domain|") + k.rsplit("|", 1)[0]
        for L, t in key[k].items():
            if L in j:
                g.setdefault((grp, t), []).append((k, j[L]))
res = {}
for (grp, t), rows in sorted(g.items()):
    keys = [k for k, _ in rows]
    en_x = grp.split("|")[2] == "en-x"
    hyp = [texts.get((t, k), "") for k in keys]
    res.setdefault(grp, {})[t] = {"n": len(rows),
        "adequacy": round(st.mean(x["adequacy"] for _, x in rows), 2),
        "fluency": round(st.mean(x["fluency"] for _, x in rows), 2),
        "major_pct": round(100 * sum(bool(x["major"]) for _, x in rows) / len(rows), 1),
        "term_pct": round(100 * sum(bool(x["term"]) for _, x in rows) / len(rows), 1),
        "chrf": round(sacrebleu.corpus_chrf(hyp, [[ref[k] for k in keys]], word_order=0 if en_x else 2).score, 1)}
out = {"groups": res, "median_s_per_call": {t: round(st.median(v), 3) for t, v in secs.items()}}
json.dump(out, open(os.path.join(D, "results.json"), "w"), indent=1)
for grp, rows in res.items():
    print(f"\n{grp}")
    for t, r in sorted(rows.items(), key=lambda kv: -kv[1]["adequacy"]):
        print(f"  {t:8} adeq {r['adequacy']:.2f}  flu {r['fluency']:.2f}  major {r['major_pct']:5.1f}%  "
              f"term {r['term_pct']:5.1f}%  chrF {r['chrf']}  n {r['n']}")
print("\nmedian s/call (16 in flight):", out["median_s_per_call"])
