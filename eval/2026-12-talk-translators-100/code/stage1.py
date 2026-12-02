# Stage-1 decisions (the owner's drop rules, 2026-12-01), from the stage-1 grading round (items 1-30 of every
# direction, all five candidates, one blind round) and the calls. Writes EVAL/stage1.json (decisions, numbers, ids
# only) and DATA/cands-final.json (each direction's survivors, for stage 2 and the final round).
#   python3 -I stage1.py DATA_DIR EVAL_DIR
# Rules:
#   1. Latency, per new model (sol62, luna), on the stage-1 prompts (items 1-30 of every direction), against gpt-6-sol on
#      the same prompts: dropped everywhere if its median total answer time is more than 1.0 s above sol's, or if more
#      than 5% of its answers took over 6 s.
#   2. Clear loser, per direction, from the paired difference with sol (d = candidate - sol, 0-100 points) and the
#      candidate's own mean, each with its 95% bootstrap interval (2,000 resamples, items as the unit):
#      - Gemma: it can't reach the owner's rule against sol: hi(d) < -5, or hi(Gemma) < 80 while hi(d) < 0 (below sol
#        and under 80).
#      - terra, sol62, luna: hi(d) < -5, or hi(candidate) < 80 where sol's mean is at least 80.
#      Incumbents (Gemma, terra) are judged on items 1-25 (their #108 translations), new models on items 1-30.
#   3. Never dropped: sol, and the translator Talk answers first with today (routing-today.json "first").
#   4. No winner is chosen here; survivors run to 100.
import json, os, random, statistics, sys

DATA, EVAL = sys.argv[1], sys.argv[2]
B = 2000
NEW = ["sol62", "luna"]
ALL = ["gemma", "sol", "terra", "sol62", "luna"]
picks = json.load(open(os.path.join(DATA, "picks.json")))
today = json.load(open(os.path.join(EVAL, "routing-today.json")))
judg = {}
import glob
for f in sorted(glob.glob(os.path.join(DATA, "judgments-stage1*.jsonl"))):  # stage1, and stage1b for items judged later
    for line in open(f):
        judg.update(json.loads(line)["scores"])
calls = {}
import glob
for f in sorted(glob.glob(os.path.join(DATA, "calls", "*.jsonl"))):
    for line in open(f):
        r = json.loads(line)
        k = (r["translator"], r["key"])
        if r["text"] or k not in calls:
            calls[k] = r

pts = lambda a: (a - 1) / 4 * 100
def boot_hi(xs, seed):
    rnd = random.Random(seed); n = len(xs)
    ms = sorted(sum(xs[rnd.randrange(n)] for _ in range(n)) / n for _ in range(B))
    return ms[int(0.025 * B)], ms[int(0.975 * B) - 1]

# 1. latency
stage_keys = [f"{l}|{d}|{i}" for l, p in picks.items() for d in ("x-en", "en-x") for i in p["ids"][:30]]
lat = {}
for t in NEW:
    pairs = [(calls[(t, k)]["totalMs"], calls[("sol", k)]["totalMs"]) for k in stage_keys
             if calls.get((t, k), {}).get("text") and calls.get(("sol", k), {}).get("text")]
    tot = [calls[(t, k)] for k in stage_keys if (t, k) in calls]
    over6 = sum(1 for c in tot if not c.get("text") or c["totalMs"] > 6000)
    med_t, med_s = statistics.median(p[0] for p in pairs), statistics.median(p[1] for p in pairs)
    lat[t] = {"answers": len(tot), "paired": len(pairs), "median_total_ms": round(med_t), "sol_median_total_ms": round(med_s),
              "median_minus_sol_ms": round(med_t - med_s), "over_6s": over6, "over_6s_share": round(over6 / len(tot), 4),
              "first_p50_ms": round(statistics.median(c["firstMs"] for c in tot if c.get("text"))),
              "dropped_everywhere": (med_t - med_s) > 1000 or over6 / len(tot) > 0.05}

# 2-3. per direction
decisions, cands = {}, {}
for lang, p in picks.items():
    for d in ("x-en", "en-x"):
        dk = f"{lang}|{d}"
        protected = {"sol", today[dk]["standard"]["first"]}
        row = {"today_first": today[dk]["standard"]["first"], "by": {}}
        keep = []
        for t in ALL:
            n = 30 if t in NEW else 25
            ks = [f"{dk}|{i}" for i in p["ids"][:n]]
            ks = [k for k in ks if k in judg and t in judg[k] and "sol" in judg[k]]
            a = [pts(judg[k][t]["adequacy"]) for k in ks]
            s = [pts(judg[k]["sol"]["adequacy"]) for k in ks]
            diff = [x - y for x, y in zip(a, s)]
            lo_a, hi_a = boot_hi(a, f"{dk}{t}a")
            lo_d, hi_d = boot_hi(diff, f"{dk}{t}d")
            sol_mean = statistics.mean(s)
            if t == "sol":
                loser, why = False, ""
            elif t == "gemma":
                loser = hi_d < -5 or (hi_a < 80 and hi_d < 0)
                why = "hi(Gemma - sol) < -5" if hi_d < -5 else ("hi(Gemma) < 80 and below sol" if loser else "")
            else:
                loser = hi_d < -5 or (sol_mean >= 80 and hi_a < 80)
                why = "hi(cand - sol) < -5" if hi_d < -5 else ("hi(cand) < 80, sol >= 80" if loser else "")
            latency_drop = t in NEW and lat[t]["dropped_everywhere"]
            dropped = (loser or latency_drop) and t not in protected
            row["by"][t] = {"n": len(a), "mean": round(statistics.mean(a), 1), "ci95": [round(lo_a, 1), round(hi_a, 1)],
                            "diff_vs_sol": round(statistics.mean(diff), 1), "diff_ci95": [round(lo_d, 1), round(hi_d, 1)],
                            "clear_loser": loser, "why": why, "latency_drop": latency_drop, "protected": t in protected, "dropped": dropped}
            if not dropped:
                keep.append(t)
        row["survivors"] = keep
        decisions[dk] = row
        cands[dk] = keep

json.dump({"latency": lat, "directions": decisions}, open(os.path.join(EVAL, "stage1.json"), "w"), indent=1)
json.dump(cands, open(os.path.join(DATA, "cands-final.json"), "w"), indent=0)
print(json.dumps(lat, indent=1))
import collections
print("dropped per translator:", collections.Counter(t for r in decisions.values() for t, v in r["by"].items() if v["dropped"]))
print("protected clear losers (kept):", sorted((k, t) for k, r in decisions.items() for t, v in r["by"].items() if v["clear_loser"] and v["protected"]))
