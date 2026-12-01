# Scores, the routing rule, today's plan, tiers and the hearing view for the seven languages FLEURS lacks (FLORES-200
# text). Same scoring as ../2026-12-talk-translators/code/analyze.py: judge adequacy 1-5 rescaled to 0-100, 95%
# bootstrap intervals, paired intervals against sol, major-error rate, corpus chrF, latency, $/h at 9,000 English
# words an hour. Writes EVAL/results.json and prints the README tables. Ids, numbers and names only.
#   /path/to/venv/bin/python -I analyze_extra.py DATA_DIR EVAL_DIR HEARING_RESULTS_EXTRA_JSON   (needs sacrebleu)
import collections, glob, json, os, random, statistics, sys
import sacrebleu

DATA, EVAL, HEAR = sys.argv[1], sys.argv[2], sys.argv[3]
T = ["gemma", "sol", "terra", "flash"]
SHORT = {"gemma": "Gemma", "sol": "sol", "terra": "terra", "flash": "Flash"}
B, WPH = 2000, 9000

items = json.load(open(os.path.join(DATA, "items.json")))
picks = json.load(open(os.path.join(DATA, "picks.json")))
today = json.load(open(os.path.join(EVAL, "routing-today.json")))
hearing = json.load(open(HEAR))
calls = {}
for f in sorted(glob.glob(os.path.join(DATA, "calls", "*.jsonl"))):
    for line in open(f):
        r = json.loads(line)
        k = (r["translator"], r["key"])
        if r["text"] or k not in calls:
            calls[k] = r
judg, judge_cost, judge_models = {}, 0.0, collections.Counter()
for line in open(os.path.join(DATA, "judgments.jsonl")):
    j = json.loads(line)
    judge_cost += j["costUsd"]; judge_models[j.get("model")] += 1
    judg.update(j["scores"])

pts = lambda a: (a - 1) / 4 * 100
def boot(xs, seed):
    rnd = random.Random(seed); n = len(xs)
    ms = sorted(sum(xs[rnd.randrange(n)] for _ in range(n)) / n for _ in range(B))
    return ms[int(0.025 * B)], ms[int(0.975 * B) - 1]
def pct(xs, q):
    xs = sorted(xs); return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else None
def tier(s):
    return "Excellent" if s >= 95 else "Great" if s >= 90 else "Good" if s >= 85 else "Fair" if s >= 75 else "Basic"
def passes(c, ref):  # the owner's rule: at least ref; below, within 5 points and at least 80
    return c >= ref or (ref - c <= 5 and c >= 80)

dirs = collections.defaultdict(list)
for it in items:
    for d in ("x-en", "en-x"):
        dirs[(it["lang"], d)].append(it)

rows = {}
for (lang, d), its in dirs.items():
    row = {"lang": lang, "name": picks[lang]["name"], "flores": picks[lang]["flores"], "dir": d, "n": len(its), "by": {}}
    adeq = {}
    for t in T:
        a, flu, major, hyps, refs, first, total, cost, words, over = [], [], [], [], [], [], [], 0.0, 0, 0
        for it in its:
            ik = f"{lang}|{d}|{it['id']}"
            c, s = calls.get((t, ik), {}), judg.get(ik, {}).get(t)
            if s is None:
                continue
            a.append(pts(s["adequacy"])); flu.append(s["fluency"]); major.append(bool(s["major"]))
            hyps.append(c.get("text") or ""); refs.append(it["ref_en"] if d == "x-en" else it["ref_x"])
            if c.get("text"):
                first.append(c["firstMs"]); total.append(c["totalMs"]); over += bool(c.get("overProdTimeout"))
            cost += c.get("costUsd") or 0; words += len(it["ref_en"].split())
        adeq[t] = a
        lo, hi = boot(a, f"{lang}{d}{t}")
        row["by"][t] = {"adequacy": round(statistics.mean(a), 1), "ci95": [round(lo, 1), round(hi, 1)], "fluency": round(statistics.mean(flu), 2),
                        "major_rate": round(sum(major) / len(major), 3), "chrf": round(sacrebleu.corpus_chrf(hyps, [refs]).score, 1),
                        "first_p50_ms": pct(first, .5), "total_p50_ms": pct(total, .5), "total_p90_ms": pct(total, .9), "over_prod_timeout": over,
                        "usd_per_hour": round(cost / words * WPH, 3), "n": len(a)}
    s = {t: row["by"][t]["adequacy"] for t in T}
    order = sorted(T, key=lambda t: (-s[t], row["by"][t]["major_rate"], -row["by"][t]["chrf"]))
    w = order[0]
    row["winner"] = w
    row["tied_with_winner"] = [t for t in T if t != w and boot([x - y for x, y in zip(adeq[w], adeq[t])], f"{lang}{d}{t}tie")[0] <= 0]
    lead = [x - y for x, y in zip(adeq[w], adeq[order[1]])]
    row["lead"], row["lead_ci95"] = round(statistics.mean(lead), 1), [round(v, 1) for v in boot(lead, f"{lang}{d}lead")]
    row["clear"] = row["lead_ci95"][0] > 0
    row["chrf_winner"] = max(T, key=lambda t: row["by"][t]["chrf"])
    row["vs_sol"] = {t: {"diff": round(statistics.mean([x - y for x, y in zip(adeq[t], adeq["sol"])]), 1),
                         "ci95": [round(v, 1) for v in boot([x - y for x, y in zip(adeq[t], adeq["sol"])], f"{lang}{d}{t}sol")]} for t in ("gemma", "terra", "flash")}
    # The rule as Talk applies it (lithos-server #194): Gemma or sol; where it ends on sol, terra in front of sol unless
    # terra fails the same rule against sol.
    gemma = passes(s["gemma"], s["sol"])
    terra_ok = passes(s["terra"], s["sol"])
    rule = "gemma" if gemma else ("terra" if terra_ok else "sol")
    row["rule"] = {"gemma_vs_sol": gemma, "terra_vs_sol": terra_ok, "first": rule}
    # Today (Standard; Private is the same translator here): who answers first.
    td = today[f"{lang}|{d}"]
    tt = td["standard"]["translator"]
    first_today = "gemma" if tt == "gemma" else ("terra" if td["terraFirst"] else "sol")
    row["today"] = {"translator": tt, "terra_first": td["terraFirst"], "first": first_today, "route": td["standard"]["route"],
                    "reason": td["standard"]["reason"][:200], "private_translator": td["private"]["translator"]}
    row["score_today"] = s[first_today]
    row["score_rule"] = s[rule]
    row["tier_rule"] = tier(s[rule])
    row["tier_today"] = tier(s[first_today])
    row["tier_best"] = tier(s[w])
    row["change"] = rule != first_today
    if d == "x-en":
        h = hearing.get(lang, {}).get("_picks", {}).get("standard")
        row["hearing_standard"] = {"recogniser": h[0], "cer": h[1]} if h else None
    rows[f"{lang}|{d}"] = row

overall = {}
for d in ("x-en", "en-x"):
    overall[d] = {t: {"adequacy": round(statistics.mean(rows[k]["by"][t]["adequacy"] for k in rows if rows[k]["dir"] == d), 1),
                      "major_rate": round(statistics.mean(rows[k]["by"][t]["major_rate"] for k in rows if rows[k]["dir"] == d), 3),
                      "chrf": round(statistics.mean(rows[k]["by"][t]["chrf"] for k in rows if rows[k]["dir"] == d), 1),
                      "usd_per_hour_median": round(statistics.median(rows[k]["by"][t]["usd_per_hour"] for k in rows if rows[k]["dir"] == d), 3)}
                  for t in T}
lat = {}
for t in T:
    rs = [c for (tt, _), c in calls.items() if tt == t]
    ok = [c for c in rs if c["text"]]
    lat[t] = {"calls": len(rs), "failed": len(rs) - len(ok), "retried": sum(1 for c in rs if c["errors"]),
              "first_p50": pct([c["firstMs"] for c in ok], .5), "first_p90": pct([c["firstMs"] for c in ok], .9),
              "total_p50": pct([c["totalMs"] for c in ok], .5), "total_p90": pct([c["totalMs"] for c in ok], .9),
              "over_prod_timeout": sum(1 for c in ok if c.get("overProdTimeout")),
              "hosts": dict(collections.Counter(c.get("host") for c in rs)), "usd": round(sum(c.get("costUsd") or 0 for c in rs), 2)}
summary = {"overall": overall, "latency": lat, "judge": {"usd": round(judge_cost, 2), "models": dict(judge_models)},
           "total_usd": round(sum(v["usd"] for v in lat.values()) + judge_cost, 2)}
json.dump({"summary": summary, "directions": rows}, open(os.path.join(EVAL, "results.json"), "w"), indent=1)

ORDER = ["ht", "ak", "eu", "rw", "su", "si", "pt-PT"]
dn = lambda r: f"{r['lang']}→en" if r["dir"] == "x-en" else f"en→{r['lang']}"
keys = [f"{l}|{d}" for l in ORDER for d in ("x-en", "en-x")]
print("### Compact\n")
print("| language | direction | today: translator (score) | best (score) | rule's pick (score) | tier | change? |")
print("|---|---|---|---|---|---|---|")
for k in keys:
    r = rows[k]; s = {t: r["by"][t]["adequacy"] for t in T}
    tied = f", tied with {', '.join(SHORT[t] for t in r['tied_with_winner'])}" if r["tied_with_winner"] else " (clear)"
    print(f"| {r['name']} | {dn(r)} | {SHORT[r['today']['first']]} ({r['score_today']}) | {SHORT[r['winner']]} ({s[r['winner']]}{tied}) | "
          f"{SHORT[r['rule']['first']]} ({r['score_rule']}) | {r['tier_rule']} | {'**yes**: ' + SHORT[r['today']['first']] + ' → ' + SHORT[r['rule']['first']] if r['change'] else 'no'} |")
print("\n### Scores\n")
print("| direction | Gemma | sol | terra | Flash | Gemma − sol [95% CI] | terra − sol [95% CI] | chrF G / s / t / F | major G / s / t / F |")
print("|---|---|---|---|---|---|---|---|---|")
for k in keys:
    r = rows[k]; b = r["by"]
    cell = lambda t: f"{b[t]['adequacy']} [{b[t]['ci95'][0]}, {b[t]['ci95'][1]}]"
    v = lambda t: f"{r['vs_sol'][t]['diff']:+} [{r['vs_sol'][t]['ci95'][0]}, {r['vs_sol'][t]['ci95'][1]}]"
    print(f"| {dn(r)} | {cell('gemma')} | {cell('sol')} | {cell('terra')} | {cell('flash')} | {v('gemma')} | {v('terra')} | "
          + " / ".join(str(b[t]["chrf"]) for t in T) + " | " + " / ".join(f"{b[t]['major_rate']*100:.0f}%" for t in T) + " |")
print("\n### Into English with hearing\n")
print("| language | Standard recogniser (CER %, its own set) | best translator on FLORES text | rule's pick on text |")
print("|---|---|---|---|")
for l in ORDER:
    r = rows[f"{l}|x-en"]; h = r["hearing_standard"]
    print(f"| {r['name']} | {h['recogniser']} {h['cer']} | {SHORT[r['winner']]} {r['by'][r['winner']]['adequacy']} | {SHORT[r['rule']['first']]} {r['score_rule']} |")
print("\n### Overall\n")
print("| translator | into English: adequacy / major / chrF | out of English: adequacy / major / chrF | first token p50 / p90 (s) | last word p50 / p90 (s) | $/h median into / out | over production timeout |")
print("|---|---|---|---|---|---|---|")
for t in T:
    a, b, l = overall["x-en"][t], overall["en-x"][t], lat[t]
    print(f"| {SHORT[t]} | {a['adequacy']} / {a['major_rate']*100:.1f}% / {a['chrf']} | {b['adequacy']} / {b['major_rate']*100:.1f}% / {b['chrf']} | "
          f"{l['first_p50']/1000:.2f} / {l['first_p90']/1000:.2f} | {l['total_p50']/1000:.2f} / {l['total_p90']/1000:.2f} | {a['usd_per_hour_median']:.3f} / {b['usd_per_hour_median']:.3f} | {l['over_prod_timeout']} |")
print("\n" + json.dumps({"latency": lat, "judge": summary["judge"], "total_usd": summary["total_usd"]}))
