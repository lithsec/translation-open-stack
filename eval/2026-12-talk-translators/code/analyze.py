# Scores, rankings and the routing comparison. Text never leaves DATA: results.json holds ids, numbers and names only.
#   /path/to/venv/bin/python -I analyze.py DATA_DIR EVAL_DIR   (needs sacrebleu)
import collections, glob, json, os, random, statistics, sys
import sacrebleu

DATA, EVAL = sys.argv[1], sys.argv[2]
T = ["gemma", "sol", "terra", "flash"]
WORDS_PER_HOUR = 9000
B = 2000

items = json.load(open(os.path.join(DATA, "items.json")))
picks = json.load(open(os.path.join(DATA, "picks.json")))
routing = json.load(open(os.path.join(EVAL, "routing-today.json")))
calls = {}
for f in sorted(glob.glob(os.path.join(DATA, "calls", "*.jsonl"))):
    for line in open(f):
        r = json.loads(line)
        k = (r["translator"], r["key"])
        if r["text"] or k not in calls:
            calls[k] = r
        else:
            calls[k]["errors"] = calls[k]["errors"] + r["errors"]
judg = {}
judge_cost, judge_models = 0.0, collections.Counter()
for line in open(os.path.join(DATA, "judgments.jsonl")):
    j = json.loads(line)
    judge_cost += j["costUsd"]
    judge_models[j.get("model")] += 1
    for ik, sc in j["scores"].items():
        judg[ik] = sc

def pts(a):  # adequacy 1-5 as 0-100
    return (a - 1) / 4 * 100

def boot(xs, seed):
    rnd = random.Random(seed)
    n = len(xs)
    ms = sorted(sum(xs[rnd.randrange(n)] for _ in range(n)) / n for _ in range(B))
    return ms[int(0.025 * B)], ms[int(0.975 * B) - 1]

def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else None

# per direction
dirs = collections.defaultdict(list)
for it in items:
    for d in ("x-en", "en-x"):
        dirs[(it["lang"], d)].append(it)

rows, item_rows = {}, []
for (lang, d), its in sorted(dirs.items()):
    row = {"lang": lang, "name": picks[lang]["name"], "dir": d, "n": len(its),
           "recogniser": picks[lang]["recogniser"] if d == "x-en" else None, "by": {}}
    adeq = {t: [] for t in T}
    for t in T:
        hyps, refs, flu, major, first, total, cost, words, fails, over = [], [], [], [], [], [], 0.0, 0, 0, 0
        for it in its:
            ik = f"{lang}|{d}|{it['id']}"
            c = calls.get((t, ik), {})
            s = judg.get(ik, {}).get(t)
            if s is None:
                continue
            adeq[t].append(pts(s["adequacy"]))
            flu.append(s["fluency"]); major.append(bool(s["major"]))
            hyps.append(c.get("text") or ""); refs.append(it["ref_en"] if d == "x-en" else it["ref_x"])
            if c.get("text"):
                first.append(c["firstMs"]); total.append(c["totalMs"]); over += bool(c.get("overProdTimeout"))
            else:
                fails += 1
            cost += c.get("costUsd") or 0
            words += len(it["ref_en"].split())  # English words: the source (en-x) or the reference meaning (x-en)
        a = adeq[t]
        lo, hi = boot(a, f"{lang}{d}{t}") if a else (None, None)
        row["by"][t] = {
            "adequacy": round(statistics.mean(a), 1) if a else None, "ci95": [round(lo, 1), round(hi, 1)] if a else None,
            "adequacy_1to5": round(statistics.mean(a) / 25 + 1, 2) if a else None,
            "fluency": round(statistics.mean(flu), 2) if flu else None,
            "major_rate": round(sum(major) / len(major), 2) if major else None,
            "chrf": round(sacrebleu.corpus_chrf(hyps, [refs]).score, 1) if hyps else None,
            "first_p50_ms": pct(first, 0.5), "total_p50_ms": pct(total, 0.5), "total_p90_ms": pct(total, 0.9),
            "failed": fails, "over_prod_timeout": over,
            "usd_per_hour": round(cost / words * WORDS_PER_HOUR, 3) if words else None,
            "hosts": dict(collections.Counter(calls.get((t, f"{lang}|{d}|{it['id']}"), {}).get("host") for it in its)),
        }
    # winner by adequacy (ties: fewer major errors, then chrF); paired bootstrap of the lead over the runner-up
    order = sorted(T, key=lambda t: (-(row["by"][t]["adequacy"] or -1), row["by"][t]["major_rate"] or 0, -(row["by"][t]["chrf"] or 0)))
    w, r2 = order[0], order[1]
    diffs = [x - y for x, y in zip(adeq[w], adeq[r2])]
    lo, hi = boot(diffs, f"{lang}{d}lead") if diffs else (0, 0)
    row["winner"], row["runner_up"] = w, r2
    row["lead"] = round(statistics.mean(diffs), 1) if diffs else 0
    row["lead_ci95"] = [round(lo, 1), round(hi, 1)]
    row["clear"] = lo > 0
    row["chrf_winner"] = max(T, key=lambda t: row["by"][t]["chrf"] or -1)
    # tied leaders: every translator whose paired difference from the winner has a CI including 0
    tied = []
    for t in T:
        if t == w: continue
        dd = [x - y for x, y in zip(adeq[w], adeq[t])]
        l2, _ = boot(dd, f"{lang}{d}{t}tie")
        if l2 <= 0: tied.append(t)
    row["tied_with_winner"] = tied
    # each candidate against sol, paired: mean difference in points and its 95% bootstrap interval
    row["vs_sol"] = {}
    for t in ("gemma", "terra", "flash"):
        dd = [x - y for x, y in zip(adeq[t], adeq["sol"])]
        l3, h3 = boot(dd, f"{lang}{d}{t}sol")
        row["vs_sol"][t] = {"diff": round(statistics.mean(dd), 1), "ci95": [round(l3, 1), round(h3, 1)]}
    rows[f"{lang}|{d}"] = row

# the owner's rule: Gemma if >= sol; below sol, Gemma only within 5 points AND >= 80; else sol. Same for terra and
# Flash against sol. "Pick" = the cheapest translator that passes against the direction's best score.
COST_ORDER = ["gemma", "flash", "terra", "sol"]
def passes(c, ref):
    return c >= ref or (ref - c <= 5 and c >= 80)
for k, row in rows.items():
    s = {t: row["by"][t]["adequacy"] for t in T}
    row["rule"] = {f"{t}_vs_sol": passes(s[t], s["sol"]) for t in ("gemma", "terra", "flash")}
    best_std = max(s.values())
    row["pick_standard"] = next(t for t in COST_ORDER if passes(s[t], best_std))
    priv = {t: s[t] for t in ("gemma", "terra", "sol")}  # Private never uses Gemini
    best_priv = max(priv.values())
    row["pick_private"] = next(t for t in COST_ORDER if t in priv and passes(priv[t], best_priv))
    today = routing[k]["hybrid-gemma"]
    row["talk_today"] = {"rule": today["rule"], "live": today["live"]}
    row["lt_terra_today"] = routing[k]["ltTerra"]
    row["gemma_or_sol_by_rule"] = "gemma" if row["rule"]["gemma_vs_sol"] else "sol"

# overall
overall = {}
for d in ("x-en", "en-x"):
    o = {}
    for t in T:
        a = [rows[k]["by"][t]["adequacy"] for k in rows if rows[k]["dir"] == d]
        m = [rows[k]["by"][t]["major_rate"] for k in rows if rows[k]["dir"] == d]
        c = [rows[k]["by"][t]["chrf"] for k in rows if rows[k]["dir"] == d]
        u = [rows[k]["by"][t]["usd_per_hour"] for k in rows if rows[k]["dir"] == d]
        wins = sum(rows[k]["winner"] == t for k in rows if rows[k]["dir"] == d)
        o[t] = {"adequacy": round(statistics.mean(a), 1), "major_rate": round(statistics.mean(m), 3), "chrf": round(statistics.mean(c), 1),
                "usd_per_hour_median": round(statistics.median(u), 3), "wins": wins}
    overall[d] = o
lat = {}
for t in T:
    rs = [c for (tt, _), c in calls.items() if tt == t]
    ok = [c for c in rs if c["text"]]
    lat[t] = {"calls": len(rs), "failed": len(rs) - len(ok), "retried": sum(1 for c in rs if c["errors"]),
              "first_p50": pct([c["firstMs"] for c in ok], .5), "first_p90": pct([c["firstMs"] for c in ok], .9),
              "total_p50": pct([c["totalMs"] for c in ok], .5), "total_p90": pct([c["totalMs"] for c in ok], .9),
              "over_prod_timeout": sum(1 for c in ok if c.get("overProdTimeout")),
              "hosts": dict(collections.Counter(c.get("host") for c in rs)),
              "usd": round(sum(c.get("costUsd") or 0 for c in rs), 2)}
summary = {"overall": overall, "latency": lat, "judge": {"usd": round(judge_cost, 2), "models": dict(judge_models)},
           "total_usd": round(sum(v["usd"] for v in lat.values()) + judge_cost, 2)}
json.dump({"summary": summary, "directions": rows}, open(os.path.join(EVAL, "results.json"), "w"), indent=1)
print(json.dumps(summary, indent=1))
