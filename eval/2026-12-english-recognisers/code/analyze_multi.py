# Per en→x direction, the translator Talk answers with first (routing-now.json sonioxOff.first) given the English as each
# recogniser heard it, all candidates graded in the same judge request (grade_multi.py, WORK/judgments-multi.jsonl).
# Adequacy points = (1-5 score - 1) / 4 * 100; major-error rate = share of sentences the judge flagged major (#115's
# analyze_heard.py). Paired differences against Azure (the recogniser Talk uses for English today) per direction and
# pooled, 95% intervals from 2,000 bootstrap resamples of the per-sentence differences (#113's boot()).
# Tiers by major-error rate (lithos-server scripts/gen-languages-page.py): excellent <=2%, great <=5%, good <=10%,
# fair <=20%, basic above. DROPPED (optional): {lang: [FLEURS ids]} whose English answer key contradicts the original
# text (eval/2026-12-answer-key-check/dropped.json); those sentences are left out and outputs get SUFFIX.
#   CANDS=clean,azure,mai python3 -I analyze_multi.py WORK EVAL answer-key-dropped.json ""   (headline: results.json)
#   CANDS=clean,azure,mai python3 -I analyze_multi.py WORK EVAL "" -all                       (all sentences)
# Writes EVAL/results{SUFFIX}.json and EVAL/languages-heard-<recogniser>{SUFFIX}.json (ids, numbers and names only).
import collections, json, os, random, statistics, sys
WORK, EVAL = sys.argv[1:3]
DROP = sys.argv[3] if len(sys.argv) > 3 else None
SUFFIX = sys.argv[4] if len(sys.argv) > 4 else ("-dropped" if DROP else "")
CANDS = os.environ["CANDS"].split(",")
RECS = [c for c in CANDS if c not in ("clean", "azure")]
B = 2000
picks = json.load(open(os.path.join(EVAL, "../2026-12-talk-translators-100/items.json")))
routing = json.load(open(os.path.join(EVAL, "routing-now.json")))
hearing = json.load(open(os.path.join(EVAL, "hearing-en.json")))["recognisers"]
dropped = set()
if DROP:
    dropped = {(l, int(i)) for l, ids in json.load(open(DROP)).items() if not l.startswith("_") for i in ids}
judg, jcost, jreq, models = {}, 0.0, 0, collections.Counter()
for line in open(os.path.join(WORK, "judgments-multi.jsonl")):
    j = json.loads(line); jreq += 1; jcost += j["costUsd"]; models[j.get("model")] += 1
    for ik, sc in j["scores"].items():
        judg.setdefault(ik, {}).update(sc)

pts = lambda a: (a - 1) / 4 * 100
mean = statistics.mean
def boot(xs, seed):
    rnd = random.Random(seed); n = len(xs)
    ms = sorted(sum(xs[rnd.randrange(n)] for _ in range(n)) / n for _ in range(B))
    return ms[int(0.025 * B)], ms[int(0.975 * B) - 1]
mtier = lambda m: "excellent" if m <= 0.02 else "great" if m <= 0.05 else "good" if m <= 0.10 else "fair" if m <= 0.20 else "basic"
order = ["excellent", "great", "good", "fair", "basic"]
r1 = lambda x: round(x, 1)

rows, P, missing = {}, collections.defaultdict(list), 0
for lang, p in sorted(picks.items()):
    if lang not in routing:
        continue
    t = routing[lang]["sonioxOff"]["first"]
    S = collections.defaultdict(list); nd = 0
    for i in p["ids"]:
        if (lang, int(i)) in dropped:
            nd += 1; continue
        g = judg.get(f"{lang}|en-x|{i}", {})
        if any(c not in g for c in CANDS):
            missing += 1; continue
        for c in CANDS:
            S[c].append(pts(g[c]["adequacy"])); S[c + "_m"].append(1.0 if g[c]["major"] else 0.0)
    if not S[CANDS[0]]:
        continue
    r = {"lang": lang, "name": p["name"], "translator": t, "n": len(S[CANDS[0]]), "dropped": nd, "by": {}}
    for c in CANDS:
        a, m = mean(S[c]), mean(S[c + "_m"])
        r["by"][c] = {"adequacy": r1(a), "major_rate": round(m, 3), "tier": mtier(m)}
        P[c] += S[c]; P[c + "_m"] += S[c + "_m"]
        if c != "azure" and "azure" in CANDS:
            d = [y - x for x, y in zip(S["azure"], S[c])]; dm = [y - x for x, y in zip(S["azure_m"], S[c + "_m"])]
            lo, hi = boot(d, f"{lang}{t}{c}a"); mlo, mhi = boot(dm, f"{lang}{t}{c}m")
            r["by"][c]["vs_azure"] = {"adequacy": r1(mean(d)), "adequacy_ci95": [r1(lo), r1(hi)],
                                      "major_rate": round(mean(dm), 3), "major_rate_ci95": [round(mlo, 3), round(mhi, 3)]}
            P[c + "_d"] += d; P[c + "_dm"] += dm
        if c not in ("clean",):
            r["by"][c]["english_wer"] = hearing[c]["by_language"][lang]["wer"] if c in hearing else None
    rows[lang] = r

rs = list(rows.values())
summary = {"directions": len(rs), "direction_sentences": len(P[CANDS[0]]), "missing_grades": missing,
           "dropped": {"file": os.path.relpath(DROP, EVAL) if DROP else None, "sentences": sum(r["dropped"] for r in rs)},
           "candidates": CANDS, "pooled": {}, "tiers": {}, "judge": {"usd": round(jcost, 2), "requests": jreq, "models": dict(models)}}
for c in CANDS:
    s = {"adequacy": r1(mean(P[c])), "major_rate": round(mean(P[c + "_m"]), 4),
         "mean_of_directions_major_rate": round(mean([r["by"][c]["major_rate"] for r in rs]), 4)}
    if c in hearing:
        s["english"] = {k: hearing[c]["unique"][k] for k in ("cer", "wer", "exact")}
    if c + "_d" in P:
        lo, hi = boot(P[c + "_d"], f"pool{c}a"); mlo, mhi = boot(P[c + "_dm"], f"pool{c}m")
        s["vs_azure"] = {"adequacy": round(mean(P[c + "_d"]), 2), "adequacy_ci95": [round(lo, 2), round(hi, 2)],
                         "major_rate": round(mean(P[c + "_dm"]), 4), "major_rate_ci95": [round(mlo, 4), round(mhi, 4)],
                         "directions_major_lower_sig": sorted(r["lang"] for r in rs if r["by"][c]["vs_azure"]["major_rate_ci95"][1] < 0),
                         "directions_major_higher_sig": sorted(r["lang"] for r in rs if r["by"][c]["vs_azure"]["major_rate_ci95"][0] > 0),
                         "directions_adequacy_higher_sig": sorted(r["lang"] for r in rs if r["by"][c]["vs_azure"]["adequacy_ci95"][0] > 0),
                         "directions_adequacy_lower_sig": sorted(r["lang"] for r in rs if r["by"][c]["vs_azure"]["adequacy_ci95"][1] < 0),
                         "tier_up": sorted(r["lang"] for r in rs if order.index(r["by"][c]["tier"]) < order.index(r["by"]["azure"]["tier"])),
                         "tier_down": sorted(r["lang"] for r in rs if order.index(r["by"][c]["tier"]) > order.index(r["by"]["azure"]["tier"]))}
    summary["pooled"][c] = s
    summary["tiers"][c] = {t: sum(1 for r in rs if r["by"][c]["tier"] == t) for t in order}
json.dump({"summary": summary, "directions": rows}, open(os.path.join(EVAL, f"results{SUFFIX}.json"), "w"), indent=1)
for c in [x for x in CANDS if x != "clean"]:
    nm = hearing[c]["recogniser"] if c in hearing else c
    json.dump({"_about": f"English into each language (FLEURS, 70 languages), as Talk does it at Standard but with the English heard by {nm} "
               "off the FLEURS recordings, translated by the translator Talk answers with first (routing-now.json). heard_* = that; "
               "clean_* = the same translator given the FLEURS English text, graded in the same judge request (with the other "
               f"recognisers' translations: {', '.join(CANDS)}). Rates: share of sentences with a major error; tiers: "
               "gen-languages-page.py's (2/5/10/20%); heard_adequacy: judge adequacy 0-100."
               + (f" Sentences in {os.path.relpath(DROP, EVAL)} left out." if DROP else ""),
               "languages": {r["lang"]: {"heard_major_rate": r["by"][c]["major_rate"], "heard_tier": r["by"][c]["tier"],
                                         "heard_adequacy": r["by"][c]["adequacy"], "clean_major_rate": r["by"]["clean"]["major_rate"],
                                         "clean_tier": r["by"]["clean"]["tier"], "n": r["n"]} for r in sorted(rs, key=lambda r: r["lang"])}},
              open(os.path.join(EVAL, f"languages-heard-{c}{SUFFIX}.json"), "w"), indent=1)
print(json.dumps(summary, indent=1))
