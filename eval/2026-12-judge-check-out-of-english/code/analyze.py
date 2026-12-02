# Flash (#117's judgments-multi.jsonl) against Fable (this eval's blind verdicts) on the same items and candidates.
#   python3 -I analyze.py D117 DATA OUT_DIR
# D117: #117's work dir (judgments-multi.jsonl). DATA: this eval's batch-key.json + verdicts/. OUT: per-item.json,
# results.json (ids, flags and scores only).
import collections, json, os, random, statistics, sys

D117, DATA, OUT = sys.argv[1:4]
LESS = "uz sd am ka kk hy mn ne pa jv".split()
COMMON = "es fr de ja ru".split()
CANDS = ["clean", "azure", "mai"]
B = 10000
pts = lambda a: (a - 1) / 4 * 100  # analyze_multi.py's adequacy points
tier = lambda m: "excellent" if m <= 0.02 else "great" if m <= 0.05 else "good" if m <= 0.10 else "fair" if m <= 0.20 else "basic"
mean = statistics.mean

flash = {}
for line in open(os.path.join(D117, "judgments-multi.jsonl")):
    j = json.loads(line)
    for ik, sc in j["scores"].items():
        flash.setdefault(ik, {}).update(sc)

bk = json.load(open(os.path.join(DATA, "batch-key.json")))
def load_verdict(name, b):
    out = {}
    for x in json.load(open(os.path.join(DATA, "verdicts", name + ".json")))["items"]:
        m = bk[b]["items"][str(x["item"])]
        out[m["key"]] = {m["letters"][L]: s for L, s in x["scores"].items()}
    return out
fable, lang_of = {}, {}
for b in bk:
    for ik, v in load_verdict(b, b).items():
        fable[ik] = v; lang_of[ik] = bk[b]["lang"]

def kappa(a, b):
    n = len(a); po = sum(x == y for x, y in zip(a, b)) / n
    pa, pb = sum(a) / n, sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return None if pe == 1 else round((po - pe) / (1 - pe), 3)

per_item, rows = [], {}
for lang in LESS + COMMON:
    keys = sorted((k for k in fable if lang_of[k] == lang), key=lambda k: int(k.split("|")[2]))
    r = {"lang": lang, "group": "less_common" if lang in LESS else "common", "n": len(keys), "by": {}}
    for c in CANDS:
        fm = [bool(flash[k][c]["major"]) for k in keys]; am = [bool(fable[k][c]["major"]) for k in keys]
        fa = [pts(flash[k][c]["adequacy"]) for k in keys]; aa = [pts(fable[k][c]["adequacy"]) for k in keys]
        rf, ra = mean(fm), mean(am)
        r["by"][c] = {"flash_major_rate": round(rf, 3), "fable_major_rate": round(ra, 3), "leniency": round(ra - rf, 3),
                      "agree": round(mean(x == y for x, y in zip(fm, am)), 3), "kappa": kappa(fm, am),
                      "fable_only": sum(y and not x for x, y in zip(fm, am)), "flash_only": sum(x and not y for x, y in zip(fm, am)),
                      "both": sum(x and y for x, y in zip(fm, am)),
                      "flash_adequacy": round(mean(fa), 1), "fable_adequacy": round(mean(aa), 1), "adequacy_diff": round(mean(aa) - mean(fa), 1),
                      "flash_tier": tier(rf), "fable_tier": tier(ra)}
    rows[lang] = r
    for k in keys:
        per_item.append({"key": k, **{f"{j}_{c}": {"adequacy": s[k][c]["adequacy"], "fluency": s[k][c]["fluency"], "major": bool(s[k][c]["major"])}
                                      for j, s in (("flash", flash), ("fable", fable)) for c in CANDS}})

# Group leniency on the MAI-heard candidate: mean over languages of (Fable rate - Flash rate), less common minus common.
# Bootstrap: resample items within each language (B reps). Also the pooled-items version.
def lens(c):
    return {l: [(1 if fable[k][c]["major"] else 0) - (1 if flash[k][c]["major"] else 0) for k in fable if lang_of[k] == l] for l in LESS + COMMON}
def group_stats(c, seed):
    L = lens(c)
    def stat(d):
        g1 = mean(mean(d[l]) for l in LESS); g2 = mean(mean(d[l]) for l in COMMON)
        p1 = mean(x for l in LESS for x in d[l]); p2 = mean(x for l in COMMON for x in d[l])
        return g1, g2, g1 - g2, p1 - p2
    point = stat(L)
    rnd = random.Random(seed); reps = []
    for _ in range(B):
        reps.append(stat({l: [v[rnd.randrange(len(v))] for _ in v] for l, v in L.items()}))
    ci = lambda i: [round(sorted(x[i] for x in reps)[int(0.025 * B)], 4), round(sorted(x[i] for x in reps)[int(0.975 * B) - 1], 4)]
    return {"less_common_leniency": round(point[0], 4), "less_common_ci95": ci(0), "common_leniency": round(point[1], 4), "common_ci95": ci(1),
            "difference": round(point[2], 4), "difference_ci95": ci(2), "difference_pooled_items": round(point[3], 4), "difference_pooled_items_ci95": ci(3)}

groups = {c: group_stats(c, f"group-{c}") for c in CANDS}
pooled = {}
for g, ls in (("less_common", LESS), ("common", COMMON)):
    ks = [k for k in fable if lang_of[k] in ls]
    fm = [bool(flash[k]["mai"]["major"]) for k in ks]; am = [bool(fable[k]["mai"]["major"]) for k in ks]
    pooled[g] = {"n": len(ks), "flash_major_rate": round(mean(fm), 4), "fable_major_rate": round(mean(am), 4), "kappa": kappa(fm, am),
                 "agree": round(mean(x == y for x, y in zip(fm, am)), 4),
                 "fable_only": sum(y and not x for x, y in zip(fm, am)), "flash_only": sum(x and not y for x, y in zip(fm, am)),
                 "flash_adequacy": round(mean(pts(flash[k]["mai"]["adequacy"]) for k in ks), 1),
                 "fable_adequacy": round(mean(pts(fable[k]["mai"]["adequacy"]) for k in ks), 1)}

# Self-consistency: b16 graded twice by separate Fable agents.
rep = {}
for f in sorted(os.listdir(os.path.join(DATA, "verdicts"))):
    if "_" in f:
        b = f.split("_")[0]
        v1, v2 = load_verdict(b, b), load_verdict(f[:-5], b)
        m1 = [bool(v1[k][c]["major"]) for k in v1 for c in CANDS]; m2 = [bool(v2[k][c]["major"]) for k in v1 for c in CANDS]
        a1 = [v1[k][c]["adequacy"] for k in v1 for c in CANDS]; a2 = [v2[k][c]["adequacy"] for k in v1 for c in CANDS]
        fm = [bool(flash[k][c]["major"]) for k in v1 for c in CANDS]
        rep[f[:-5]] = {"batch": b, "lang": bk[b]["lang"], "items": len(v1), "grades": len(m1),
                       "major_run1": sum(m1), "major_run2": sum(m2), "major_agree": round(mean(x == y for x, y in zip(m1, m2)), 3),
                       "major_kappa": kappa(m1, m2), "adequacy_exact": round(mean(x == y for x, y in zip(a1, a2)), 3),
                       "adequacy_mean_abs_diff": round(mean(abs(x - y) for x, y in zip(a1, a2)), 3),
                       "flash_vs_run1_kappa": kappa(fm, m1), "flash_vs_run2_kappa": kappa(fm, m2)}

# Pooled over the repeated batches: Fable run 1 vs run 2, against Flash vs Fable run 1 on the same grades.
M1, M2, MF = [], [], []
for f in sorted(os.listdir(os.path.join(DATA, "verdicts"))):
    if "_" in f:
        b = f.split("_")[0]; v1, v2 = load_verdict(b, b), load_verdict(f[:-5], b)
        M1 += [bool(v1[k][c]["major"]) for k in v1 for c in CANDS]; M2 += [bool(v2[k][c]["major"]) for k in v1 for c in CANDS]
        MF += [bool(flash[k][c]["major"]) for k in v1 for c in CANDS]
if M1:
    rep["pooled"] = {"grades": len(M1), "major_run1": sum(M1), "major_run2": sum(M2), "fable_fable_agree": round(mean(x == y for x, y in zip(M1, M2)), 3),
                     "fable_fable_kappa": kappa(M1, M2), "flash_fable1_agree": round(mean(x == y for x, y in zip(MF, M1)), 3), "flash_fable1_kappa": kappa(MF, M1),
                     "flash_major": sum(MF)}

changes = [{"lang": l, "flash_tier": rows[l]["by"]["mai"]["flash_tier"], "fable_tier": rows[l]["by"]["mai"]["fable_tier"]}
           for l in rows if rows[l]["by"]["mai"]["flash_tier"] != rows[l]["by"]["mai"]["fable_tier"]]
res = {"what": "Flash (gemini-flash-latest, #117 judgments-multi) vs Claude Fable (blind, same rubric and candidates) on en->x items; answer-key drops removed",
       "languages": {"less_common": LESS, "common": COMMON}, "items": len(fable), "bootstrap": B,
       "rows": rows, "pooled_mai": pooled, "group_leniency": groups, "tier_changes_mai": changes, "self_consistency": rep}
os.makedirs(OUT, exist_ok=True)
json.dump(res, open(os.path.join(OUT, "results.json"), "w"), indent=1)
json.dump(per_item, open(os.path.join(OUT, "per-item.json"), "w"), indent=0)
print(json.dumps({"pooled_mai": pooled, "group_leniency": groups, "tier_changes_mai": changes, "self_consistency": rep}, indent=1))
for l, r in rows.items():
    m = r["by"]["mai"]
    print(l, r["n"], m["flash_major_rate"], m["fable_major_rate"], m["kappa"], m["fable_only"], m["flash_only"], m["flash_adequacy"], m["fable_adequacy"], m["flash_tier"], m["fable_tier"],
          "| clean", r["by"]["clean"]["flash_major_rate"], r["by"]["clean"]["fable_major_rate"], "| azure", r["by"]["azure"]["flash_major_rate"], r["by"]["azure"]["fable_major_rate"])
