# Clean English against heard English, per en→x direction, for the translator Talk answers with first today
# (routing-now.json sonioxOff.first). Both candidates of every item were graded in the same judge request
# (grade_heard.py, DATA/judgments-pair.jsonl), so each sentence gives a paired difference.
# Adequacy points = (1-5 score - 1) / 4 * 100. Major-error rate = share of sentences the judge flagged major.
# Paired 95% intervals: 2,000 bootstrap resamples of the per-sentence differences (#113's boot()).
# Tiers: by major-error rate (lithos-server scripts/gen-languages-page.py, owner 2026-12-02): excellent <=2%, great <=5%,
# good <=10%, fair <=20%, basic above; secondary, by adequacy: Excellent 95+, Great 90-95, Good 85-90, Fair 75-85, Basic.
# DROPPED (optional): a JSON {lang: [FLEURS ids]} of sentences whose English answer key contradicts the original text
# (eval/2026-12-answer-key-check/dropped.json); those sentences are left out and the outputs get the suffix SUFFIX.
#   python3 -I analyze_heard.py DATA_113 DATA EVAL [DROPPED_JSON SUFFIX]
# Writes EVAL/results{SUFFIX}.json and EVAL/languages-heard{SUFFIX}.json (ids, numbers and names only).
import collections, glob, json, os, random, statistics, sys
D113, DATA, EVAL = sys.argv[1:4]
DROP = sys.argv[4] if len(sys.argv) > 4 else None
SUFFIX = sys.argv[5] if len(sys.argv) > 5 else ("-dropped" if DROP else "")
B = 2000
R113 = json.load(open(os.path.join(EVAL, "../2026-12-talk-translators-100/results.json")))["directions"]
picks = json.load(open(os.path.join(EVAL, "../2026-12-talk-translators-100/items.json")))
routing = json.load(open(os.path.join(EVAL, "routing-now.json")))
hear = json.load(open(os.path.join(EVAL, "hearing-en.json")))
dropped = set()
if DROP:
    dropped = {(l, int(i)) for l, ids in json.load(open(DROP)).items() if not l.startswith("_") for i in ids}

def judgments(pattern):
    judg, cost, models, n = {}, 0.0, collections.Counter(), 0
    for f in sorted(glob.glob(pattern)):
        for line in open(f):
            j = json.loads(line)
            n += 1; cost += j["costUsd"]; models[j.get("model")] += 1
            for ik, sc in j["scores"].items():
                judg.setdefault(ik, {}).update(sc)
    return judg, cost, models, n
pair, jcost, jmodels, jreq = judgments(os.path.join(DATA, "judgments-pair.jsonl"))
old, _, _, _ = judgments(os.path.join(D113, "judgments-*.jsonl"))  # #113's own grades of the clean translations

def load_calls(d):
    calls = {}
    for f in sorted(glob.glob(os.path.join(d, "calls", "*.jsonl"))):
        for line in open(f):
            r = json.loads(line)
            if r["text"] or (r["translator"], r["key"]) not in calls:
                calls[(r["translator"], r["key"])] = r
    return calls
cc, hc = load_calls(D113), load_calls(DATA)

pts = lambda a: (a - 1) / 4 * 100
mean = statistics.mean
def boot(xs, seed):
    rnd = random.Random(seed); n = len(xs)
    ms = sorted(sum(xs[rnd.randrange(n)] for _ in range(n)) / n for _ in range(B))
    return ms[int(0.025 * B)], ms[int(0.975 * B) - 1]
atier = lambda s: "Excellent" if s >= 95 else "Great" if s >= 90 else "Good" if s >= 85 else "Fair" if s >= 75 else "Basic"
mtier = lambda m: "excellent" if m <= 0.02 else "great" if m <= 0.05 else "good" if m <= 0.10 else "fair" if m <= 0.20 else "basic"
r1 = lambda x: round(x, 1)
wer_of = {int(k): v["wer"] for k, v in hear["by_sentence"].items()}

rows, P, WB = {}, collections.defaultdict(list), collections.defaultdict(list)  # P: pooled per-sentence series
missing = 0
for lang, p in sorted(picks.items()):
    if lang not in routing:
        continue
    t = routing[lang]["sonioxOff"]["first"]
    dk = f"{lang}|en-x"
    S = collections.defaultdict(list)
    for i in p["ids"]:
        if (lang, int(i)) in dropped:
            S["dropped"].append(i); continue
        ik = f"{dk}|{i}"
        g = pair.get(ik, {})
        if "clean" not in g or "heard" not in g:
            missing += 1; continue
        c, h = g["clean"], g["heard"]
        S["c"].append(pts(c["adequacy"])); S["h"].append(pts(h["adequacy"]))
        S["cm"].append(1.0 if c["major"] else 0.0); S["hm"].append(1.0 if h["major"] else 0.0)
        S["cf"].append(c["fluency"]); S["hf"].append(h["fluency"])
        o = old.get(ik, {}).get(t)
        if o is not None:
            S["oc"].append(pts(o["adequacy"])); S["om"].append(1.0 if o["major"] else 0.0)
        ct, ht = (cc.get((t, ik)) or {}).get("text"), (hc.get((t, ik)) or {}).get("text")
        S["same"].append(bool(ct) and ct == ht)
        S["exact"].append(wer_of[int(i)] == 0); S["ids"].append(i); S["has_old"].append(o is not None)
    if not S["c"]:
        continue
    d = [y - x for x, y in zip(S["c"], S["h"])]
    dm = [y - x for x, y in zip(S["cm"], S["hm"])]
    for k in ("c", "h", "cm", "hm"):
        P[k] += S[k]
    P["d"] += d; P["dm"] += dm
    for i_, c_, h_, cm_, hm_ in zip(S["ids"], S["c"], S["h"], S["cm"], S["hm"]):
        w = wer_of[int(i_)]
        b = "0" if w == 0 else "0-10" if w <= 10 else "10-20" if w <= 20 else "20+"
        WB[b].append((c_, h_, cm_, hm_))
    P["oc"] += S["oc"]; P["om"] += S["om"]; P["pc_o"] += [x for x, ok in zip(S["c"], S["has_old"]) if ok]; P["pcm_o"] += [x for x, ok in zip(S["cm"], S["has_old"]) if ok]
    for x, xm, ex, same in zip(d, dm, S["exact"], S["same"]):
        P["d_exact" if ex else "d_err"].append(x); P["dm_exact" if ex else "dm_err"].append(xm)
        if not same:
            P["d_differ"].append(x); P["dm_differ"].append(xm)
    cs, hs, cmr, hmr = mean(S["c"]), mean(S["h"]), mean(S["cm"]), mean(S["hm"])
    lo, hi = boot(d, f"{dk}{t}pair")
    mlo, mhi = boot(dm, f"{dk}{t}pairmajor")
    rows[lang] = {
        "lang": lang, "name": p["name"], "translator": t, "n": len(d), "dropped": len(S["dropped"]),
        "same_translation": sum(S["same"]),
        "english_heard": hear["by_language"][lang],
        "clean": {"adequacy": r1(cs), "fluency": round(mean(S["cf"]), 2), "major_rate": round(cmr, 3),
                  "tier": mtier(cmr), "adequacy_tier": atier(cs)},
        "heard": {"adequacy": r1(hs), "fluency": round(mean(S["hf"]), 2), "major_rate": round(hmr, 3),
                  "tier": mtier(hmr), "adequacy_tier": atier(hs)},
        "diff": {"adequacy": r1(hs - cs), "adequacy_ci95": [r1(lo), r1(hi)],
                 "major_rate": round(hmr - cmr, 3), "major_rate_ci95": [round(mlo, 3), round(mhi, 3)],
                 "sentences_lower": sum(1 for x in d if x < 0), "sentences_higher": sum(1 for x in d if x > 0)},
        "tier_change": mtier(cmr) != mtier(hmr), "adequacy_tier_change": atier(cs) != atier(hs),
        "clean_113_alone": {"adequacy": r1(mean(S["oc"])), "major_rate": round(mean(S["om"]), 3), "n": len(S["oc"])} if S["oc"] else None,
        "chosen_113": R113[dk]["chosen"],
    }

rs = list(rows.values())
def pooled(x, seed, nd=2):
    return {"sentences": len(x), "mean": round(mean(x), nd + 2 if seed.startswith("m") else nd), "ci95": [round(v, nd + 2 if seed.startswith("m") else nd) for v in boot(x, seed)]}
order = ["excellent", "great", "good", "fair", "basic"]
summary = {
    "directions": len(rs), "direction_sentences": len(P["d"]), "missing_grades": missing,
    "dropped": {"file": os.path.relpath(DROP, EVAL) if DROP else None, "sentences": sum(r["dropped"] for r in rs)},
    "english_hearing": {k: hear[k] for k in ("recogniser", "unique", "direction_sentences", "errors", "empty", "audio_seconds")},
    "pooled": {"clean": {"adequacy": r1(mean(P["c"])), "major_rate": round(mean(P["cm"]), 4)},
               "heard": {"adequacy": r1(mean(P["h"])), "major_rate": round(mean(P["hm"]), 4)},
               "diff_adequacy": pooled(P["d"], "a"), "diff_major_rate": pooled(P["dm"], "m")},
    "mean_of_directions": {"clean": {"adequacy": r1(mean([r["clean"]["adequacy"] for r in rs])), "major_rate": round(mean([r["clean"]["major_rate"] for r in rs]), 4)},
                           "heard": {"adequacy": r1(mean([r["heard"]["adequacy"] for r in rs])), "major_rate": round(mean([r["heard"]["major_rate"] for r in rs]), 4)}},
    "by_english_heard": {"exact": {"adequacy": pooled(P["d_exact"], "ae"), "major_rate": pooled(P["dm_exact"], "me")},
                         "with_errors": {"adequacy": pooled(P["d_err"], "aw"), "major_rate": pooled(P["dm_err"], "mw")},
                         "translations_differ": {"adequacy": pooled(P["d_differ"], "ad"), "major_rate": pooled(P["dm_differ"], "md")}},
    "by_sentence_wer": {b: {"sentences": len(v), "clean_adequacy": r1(mean([x[0] for x in v])), "heard_adequacy": r1(mean([x[1] for x in v])),
                            "clean_major_rate": round(mean([x[2] for x in v]), 3), "heard_major_rate": round(mean([x[3] for x in v]), 3)}
                        for b, v in sorted(WB.items())},
    "clean_paired_vs_113_alone": {"sentences": len(P["oc"]), "paired": {"adequacy": r1(mean(P["pc_o"])), "major_rate": round(mean(P["pcm_o"]), 4)},
                                  "alone_113": {"adequacy": r1(mean(P["oc"])), "major_rate": round(mean(P["om"]), 4)}},
    "adequacy_significantly_lower": sorted(r["lang"] for r in rs if r["diff"]["adequacy_ci95"][1] < 0),
    "adequacy_significantly_higher": sorted(r["lang"] for r in rs if r["diff"]["adequacy_ci95"][0] > 0),
    "major_rate_significantly_higher": sorted(r["lang"] for r in rs if r["diff"]["major_rate_ci95"][0] > 0),
    "major_rate_significantly_lower": sorted(r["lang"] for r in rs if r["diff"]["major_rate_ci95"][1] < 0),
    "tiers": {s: {t: sum(1 for r in rs if r[s]["tier"] == t) for t in order} for s in ("clean", "heard")},
    "tier_changes": {r["lang"]: f'{r["clean"]["tier"]} -> {r["heard"]["tier"]}' for r in rs if r["tier_change"]},
    "tier_down": sum(1 for r in rs if r["tier_change"] and order.index(r["heard"]["tier"]) > order.index(r["clean"]["tier"])),
    "tier_up": sum(1 for r in rs if r["tier_change"] and order.index(r["heard"]["tier"]) < order.index(r["clean"]["tier"])),
    "adequacy_tiers": {s: dict(collections.Counter(r[s]["adequacy_tier"] for r in rs)) for s in ("clean", "heard")},
    "adequacy_tier_changes": {r["lang"]: f'{r["clean"]["adequacy_tier"]} -> {r["heard"]["adequacy_tier"]}' for r in rs if r["adequacy_tier_change"]},
    "same_translation": sum(r["same_translation"] for r in rs),
    "translators": dict(collections.Counter(r["translator"] for r in rs)),
    "judge": {"usd": round(jcost, 2), "requests": jreq, "models": dict(jmodels)},
}
json.dump({"summary": summary, "directions": rows}, open(os.path.join(EVAL, f"results{SUFFIX}.json"), "w"), indent=1)
json.dump({"_about": "English into each language (FLEURS, 70 languages), as Talk does it at Standard: English heard by Azure fast "
           "transcription (en-US) off the FLEURS recordings, translated by the translator Talk answers with first "
           "(routing-now.json). heard_* = that; clean_* = the same translator given the FLEURS English text, graded in the same "
           "judge request. Rates: share of sentences with a major error; tiers: gen-languages-page.py's (2/5/10/20%); "
           "heard_adequacy: judge adequacy 0-100." + (f" Sentences in {os.path.relpath(DROP, EVAL)} left out." if DROP else ""),
           "languages": {r["lang"]: {"heard_major_rate": r["heard"]["major_rate"], "heard_tier": r["heard"]["tier"],
                                     "heard_adequacy": r["heard"]["adequacy"], "clean_major_rate": r["clean"]["major_rate"],
                                     "clean_tier": r["clean"]["tier"], "n": r["n"]} for r in sorted(rs, key=lambda r: r["lang"])}},
          open(os.path.join(EVAL, f"languages-heard{SUFFIX}.json"), "w"), indent=1)
print(json.dumps(summary, indent=1))
