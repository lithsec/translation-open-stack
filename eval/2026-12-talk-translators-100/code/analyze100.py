# Final scores, the rule and tiers at 100 sentences (ids, numbers and names only in EVAL/results.json).
# Each direction's scores: items 1-30 from the stage-1 round (all five candidates, one blind round) and items 31-100
# from the final round (that direction's survivors, one blind round). Judge scores are absolute (each candidate
# against the reference), so the two rounds join per item. Dropped candidates keep their stage-1 numbers.
#   /path/to/venv/bin/python -I analyze100.py DATA_DIR EVAL_DIR     (needs sacrebleu)
import collections, glob, json, os, random, statistics, sys
import sacrebleu

DATA, EVAL = sys.argv[1], sys.argv[2]
ALL = ["gemma", "sol", "terra", "sol62", "luna"]
NAME = {"gemma": "Gemma 4", "sol": "gpt-6-sol", "terra": "gpt-6.1-terra", "sol62": "gpt-6.2-sol", "luna": "gpt-6-luna"}
B, WPH = 2000, 9000
items = json.load(open(os.path.join(DATA, "items.json")))
picks = json.load(open(os.path.join(DATA, "picks.json")))
today = json.load(open(os.path.join(EVAL, "routing-today.json")))
s1 = json.load(open(os.path.join(EVAL, "stage1.json")))
cands = json.load(open(os.path.join(DATA, "cands-final.json")))
calls = {}
for f in sorted(glob.glob(os.path.join(DATA, "calls", "*.jsonl"))):
    for line in open(f):
        r = json.loads(line)
        k = (r["translator"], r["key"])
        if r["text"] or k not in calls:
            calls[k] = r
judg, jcost, jmodels = {}, 0.0, collections.Counter()
for f in sorted(glob.glob(os.path.join(DATA, "judgments-*.jsonl"))):
    for line in open(f):
        j = json.loads(line)
        jcost += j["costUsd"]; jmodels[j.get("model")] += 1
        for ik, sc in j["scores"].items():
            judg.setdefault(ik, {}).update(sc)

pts = lambda a: (a - 1) / 4 * 100
def boot(xs, seed):
    rnd = random.Random(seed); n = len(xs)
    ms = sorted(sum(xs[rnd.randrange(n)] for _ in range(n)) / n for _ in range(B))
    return ms[int(0.025 * B)], ms[int(0.975 * B) - 1]
pct = lambda xs, q: sorted(xs)[min(len(xs) - 1, int(q * len(xs)))] if xs else None
tier = lambda s: "Excellent" if s >= 95 else "Great" if s >= 90 else "Good" if s >= 85 else "Fair" if s >= 75 else "Basic"
passes = lambda c, ref: c >= ref or (ref - c <= 5 and c >= 80)
item_by = {(it["lang"], it["id"]): it for it in items}

rows = {}
for lang, p in picks.items():
    for d in ("x-en", "en-x"):
        dk = f"{lang}|{d}"
        surv = cands[dk]
        row = {"lang": lang, "name": p["name"], "dir": d, "recogniser": p["recogniser"] if d == "x-en" else None,
               "survivors": surv, "dropped": [t for t in ALL if t not in surv], "by": {}}
        adeq = {}
        for t in surv:
            a, flu, major, hyps, refs, first, total, cost, words, over = [], [], [], [], [], [], [], 0.0, 0, 0
            for i in p["ids"]:
                ik, it = f"{dk}|{i}", item_by[(lang, i)]
                s = judg.get(ik, {}).get(t)
                if s is None:
                    continue
                c = calls.get((t, ik), {})
                a.append(pts(s["adequacy"])); flu.append(s["fluency"]); major.append(bool(s["major"]))
                hyps.append(c.get("text") or ""); refs.append(it["ref_en"] if d == "x-en" else it["ref_x"])
                if c.get("text"):
                    first.append(c["firstMs"]); total.append(c["totalMs"])
                    over += c["totalMs"] > 6000
                else:
                    over += 1
                cost += c.get("costUsd") or 0; words += len(it["ref_en"].split())
            adeq[t] = a
            lo, hi = boot(a, f"{dk}{t}")
            row["by"][t] = {"n": len(a), "adequacy": round(statistics.mean(a), 1), "ci95": [round(lo, 1), round(hi, 1)],
                            "fluency": round(statistics.mean(flu), 2), "major_rate": round(sum(major) / len(major), 3),
                            "chrf": round(sacrebleu.corpus_chrf(hyps, [refs]).score, 1),
                            "first_p50_ms": pct(first, .5), "total_p50_ms": pct(total, .5), "total_p90_ms": pct(total, .9),
                            "over_6s": over, "usd_per_hour": round(cost / words * WPH, 3)}
        for t in surv:
            if t != "sol":
                dd = [x - y for x, y in zip(adeq[t], adeq["sol"])]
                row["by"][t]["vs_sol"] = {"diff": round(statistics.mean(dd), 1), "ci95": [round(v, 1) for v in boot(dd, f"{dk}{t}sol")]}
        for t in row["dropped"]:
            b = s1["directions"][dk]["by"][t]
            row["by"][t] = {"dropped_at_stage1": True, "n": b["n"], "adequacy": b["mean"], "ci95": b["ci95"],
                            "vs_sol": {"diff": b["diff_vs_sol"], "ci95": b["diff_ci95"]},
                            "why": "latency (everywhere)" if b["latency_drop"] else b["why"]}
        s = {t: row["by"][t]["adequacy"] for t in surv}
        order = sorted(surv, key=lambda t: (-s[t], row["by"][t]["major_rate"], -row["by"][t]["chrf"]))
        w = order[0]
        row["best"] = w
        row["tied_with_best"] = [t for t in surv if t != w and boot([x - y for x, y in zip(adeq[w], adeq[t])], f"{dk}{t}tie")[0] <= 0]
        # The rule: Gemma vs sol; if the route ends on sol, the cheapest of terra / gpt-6.2-sol (by this direction's
        # measured $/h) that passes the same rule against sol goes in front of sol.
        gemma_ok = "gemma" in surv and passes(s["gemma"], s["sol"])
        front = sorted([t for t in ("terra", "sol62") if t in surv and passes(s[t], s["sol"])], key=lambda t: row["by"][t]["usd_per_hour"])
        chosen = "gemma" if gemma_ok else (front[0] if front else "sol")
        row["rule"] = {"gemma_passes": gemma_ok, "in_front_of_sol": front[0] if front else None,
                       "passing_vs_sol": {t: passes(s[t], s["sol"]) for t in surv if t not in ("sol",)}}
        row["chosen"] = chosen
        row["chosen_score"] = s[chosen]
        row["tier"] = tier(s[chosen])
        t0 = today[dk]["standard"]["first"]
        row["today"] = t0
        row["today_score"] = s.get(t0)
        row["today_tier"] = tier(s[t0]) if t0 in s else None
        row["change"] = chosen != t0
        rows[dk] = row

overall = {}
for d in ("x-en", "en-x"):
    o = {}
    for t in ["gemma", "sol", "terra", "sol62"]:
        rs = [r for r in rows.values() if r["dir"] == d and t in r["survivors"]]
        o[t] = {"directions": len(rs), "adequacy": round(statistics.mean(r["by"][t]["adequacy"] for r in rs), 1),
                "major_rate": round(statistics.mean(r["by"][t]["major_rate"] for r in rs), 3),
                "chrf": round(statistics.mean(r["by"][t]["chrf"] for r in rs), 1),
                "usd_per_hour_median": round(statistics.median(r["by"][t]["usd_per_hour"] for r in rs), 3)}
    # the same directions for all: where every one of the four survived
    common = [r for r in rows.values() if r["dir"] == d and all(t in r["survivors"] for t in ["gemma", "sol", "terra", "sol62"])]
    o["_common"] = {"directions": len(common), **{t: round(statistics.mean(r["by"][t]["adequacy"] for r in common), 1) for t in ["gemma", "sol", "terra", "sol62"]}}
    o["_chosen"] = round(statistics.mean(r["chosen_score"] for r in rows.values() if r["dir"] == d), 1)
    o["_today"] = round(statistics.mean(r["today_score"] for r in rows.values() if r["dir"] == d), 1)
    overall[d] = o
lat, spent = {}, {}
for t in ALL:
    rs = [c for (tt, _), c in calls.items() if tt == t]
    ok = [c for c in rs if c["text"]]
    lat[t] = {"calls": len(rs), "failed": len(rs) - len(ok), "first_p50": pct([c["firstMs"] for c in ok], .5), "first_p90": pct([c["firstMs"] for c in ok], .9),
              "total_p50": pct([c["totalMs"] for c in ok], .5), "total_p90": pct([c["totalMs"] for c in ok], .9),
              "over_6s": sum(1 for c in rs if not c["text"] or c["totalMs"] > 6000), "hosts": dict(collections.Counter(c.get("host") for c in rs))}
# spend: every record in every calls file (reruns included); #108's reused rows are listed apart
for f in sorted(glob.glob(os.path.join(DATA, "calls", "*.jsonl"))):
    t = os.path.basename(f).rsplit("-", 1)[0]
    key = f"{t} (#108, reused)" if f.endswith("-108.jsonl") else t
    spent[key] = round(spent.get(key, 0) + sum(json.loads(l).get("costUsd") or 0 for l in open(f)), 2)
new_usd = round(sum(v for k, v in spent.items() if "#108" not in k) + jcost, 2)
summary = {"overall": overall, "latency": lat, "stage1_latency": s1["latency"], "spend": spent, "judge": {"usd": round(jcost, 2), "models": dict(jmodels)}, "new_usd": new_usd,
           "chosen": dict(collections.Counter(r["chosen"] for r in rows.values())), "changes": sum(r["change"] for r in rows.values()),
           "tiers": dict(collections.Counter(r["tier"] for r in rows.values()))}
json.dump({"summary": summary, "directions": rows}, open(os.path.join(EVAL, "results.json"), "w"), indent=1)
print(json.dumps(summary, indent=1))
