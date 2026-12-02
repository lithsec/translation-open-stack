# Scores, the owner's rule, today's routing, tiers and the major-error split for sq, zh-Hant and bn-BD (FLORES-200 text).
# The scoring of ../../2026-12-talk-translators-extra/code/analyze_extra.py (judge adequacy 1-5 rescaled to 0-100, 2,000
# bootstrap 95% intervals, paired intervals against sol, major-error rate, corpus chrF, latency, $/h at 9,000 English
# words an hour) for #113's translators (Gemma, sol, terra, gpt-6.2-sol; no Flash), with the answer-key drops
# (EVAL/dropped.json, both directions) and, once the split has run, the "meaning really changed" rate
# (../../2026-12-major-error-split's method: a major error is name only only when Gemini and Fable both say so).
#
# Modes:
#   collect: write W/flagged.json (texts: off-repo) with every major-flagged translation of the rule's pick and of
#            today's first translator in each direction (after the drops), for classify.py.
#   report:  EVAL/results.json and EVAL/languages-extra2.json, and the README tables on stdout.
#   venv/bin/python -I analyze_x2.py DATA EVAL collect W
#   venv/bin/python -I analyze_x2.py DATA EVAL report W
import collections, glob, json, os, random, statistics, sys
import sacrebleu

DATA, EVAL, MODE, W = sys.argv[1:5]
T = ["gemma", "sol", "terra", "sol62"]
SHORT = {"gemma": "Gemma", "sol": "sol", "terra": "terra", "sol62": "6.2-sol"}
LANGS = ["sq", "zh-Hant", "bn-BD"]
B, WPH = 2000, 9000

items = json.load(open(os.path.join(DATA, "items.json")))
picks = json.load(open(os.path.join(DATA, "picks.json")))
today = json.load(open(os.path.join(EVAL, "routing-today.json")))
dropped = {(l, str(i)) for l, ids in json.load(open(os.path.join(EVAL, "dropped.json"))).items() for i in ids}
calls = {}
for f in sorted(glob.glob(os.path.join(DATA, "calls", "*.jsonl"))):
    for line in open(f):
        r = json.loads(line)
        k = (r["translator"], r["key"])
        if r["text"] or k not in calls:
            calls[k] = r
judg, judge_cost, judge_models = {}, 0.0, collections.Counter()
for f in sorted(glob.glob(os.path.join(DATA, "judgments-*.jsonl"))):
    for line in open(f):
        j = json.loads(line)
        judge_cost += j["costUsd"]; judge_models[j.get("model")] += 1
        for ik, sc in j["scores"].items():
            judg.setdefault(ik, {}).update(sc)

pts = lambda a: (a - 1) / 4 * 100
def boot(xs, seed):
    rnd = random.Random(seed); n = len(xs)
    ms = sorted(sum(xs[rnd.randrange(n)] for _ in range(n)) / n for _ in range(B))
    return ms[int(0.025 * B)], ms[int(0.975 * B) - 1]
def pct(xs, q):
    xs = sorted(xs); return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else None
tier = lambda m: "excellent" if m <= 0.02 else "great" if m <= 0.05 else "good" if m <= 0.10 else "fair" if m <= 0.20 else "basic"
def passes(c, ref):  # the owner's rule: at least ref; below, within 5 points and at least 80
    return c >= ref or (ref - c <= 5 and c >= 80)

dirs = collections.defaultdict(list)
for it in items:
    for d in ("x-en", "en-x"):
        dirs[(it["lang"], d)].append(it)

def score(lang, d, its, tag):
    row = {"n": len(its), "by": {}}
    adeq = {}
    for t in T:
        a, major, hyps, refs, first, total, cost, words, over = [], [], [], [], [], [], 0.0, 0, 0
        for it in its:
            ik = f"{lang}|{d}|{it['id']}"
            c, s = calls.get((t, ik), {}), judg.get(ik, {}).get(t)
            if s is None:
                sys.exit(f"no grade for {t} {ik}")
            a.append(pts(s["adequacy"])); major.append(bool(s["major"]))
            hyps.append(c.get("text") or ""); refs.append(it["ref_en"] if d == "x-en" else it["ref_x"])
            if c.get("text"):
                first.append(c["firstMs"]); total.append(c["totalMs"]); over += bool(c.get("overProdTimeout"))
            cost += c.get("costUsd") or 0; words += len(it["ref_en"].split())
        adeq[t] = a
        lo, hi = boot(a, f"{lang}{d}{t}{tag}")
        row["by"][t] = {"adequacy": round(statistics.mean(a), 1), "ci95": [round(lo, 1), round(hi, 1)],
                        "majors": sum(major), "major_rate": round(sum(major) / len(major), 4),
                        "chrf": round(sacrebleu.corpus_chrf(hyps, [refs]).score, 1),
                        "first_p50_ms": pct(first, .5), "total_p50_ms": pct(total, .5), "total_p90_ms": pct(total, .9),
                        "over_prod_timeout": over, "no_translation": sum(1 for h in hyps if not h),
                        "usd_per_hour": round(cost / words * WPH, 3), "n": len(a)}
    s = {t: row["by"][t]["adequacy"] for t in T}
    order = sorted(T, key=lambda t: (-s[t], row["by"][t]["major_rate"], -row["by"][t]["chrf"]))
    w = order[0]
    row["best"] = w
    row["level_with_best"] = [t for t in T if t != w and boot([x - y for x, y in zip(adeq[w], adeq[t])], f"{lang}{d}{t}tie{tag}")[0] <= 0]
    row["vs_sol"] = {t: {"diff": round(statistics.mean([x - y for x, y in zip(adeq[t], adeq["sol"])]), 1),
                         "ci95": [round(v, 1) for v in boot([x - y for x, y in zip(adeq[t], adeq["sol"])], f"{lang}{d}{t}sol{tag}")]}
                     for t in ("gemma", "terra", "sol62")}
    # The rule (#113, Talk since lithos-server #210): Gemma against sol; where it ends on sol, the cheapest (this
    # direction's measured $/h) of terra and gpt-6.2-sol that passes the same rule against sol goes in front of sol.
    gemma_ok = passes(s["gemma"], s["sol"])
    fronts = sorted((t for t in ("terra", "sol62") if passes(s[t], s["sol"])), key=lambda t: row["by"][t]["usd_per_hour"])
    pick = "gemma" if gemma_ok else (fronts[0] if fronts else "sol")
    row["rule"] = {"gemma_vs_sol": gemma_ok, "terra_vs_sol": passes(s["terra"], s["sol"]), "sol62_vs_sol": passes(s["sol62"], s["sol"]), "pick": pick}
    td = today[f"{lang}|{d}"]["standard"]
    row["today"] = {"first": td["first"], "translator": td["translator"], "route": td["route"], "reason": td["reason"],
                    "private_first": today[f"{lang}|{d}"]["private"]["first"], "soniox_first": today[f"{lang}|{d}"]["standard_soniox"]["first"]}
    row["change"] = pick != td["first"]
    return row

rows = {}
for (lang, d), its in dirs.items():
    kept = [it for it in its if (lang, str(it["id"])) not in dropped]
    rows[f"{lang}|{d}"] = {"lang": lang, "name": picks[lang]["name"], "flores": picks[lang]["flores"], "dir": d,
                           "after_drops": score(lang, d, kept, ""), "before_drops": score(lang, d, its, "all"),
                           "dropped": len(its) - len(kept)}

if MODE == "collect":
    out = []
    for dk, r in rows.items():
        a = r["after_drops"]
        lang, d = dk.split("|")
        for t in sorted({a["rule"]["pick"], a["today"]["first"]}):
            for it in dirs[(lang, d)]:
                i = str(it["id"])
                if (lang, i) in dropped or not judg[f"{dk}|{i}"][t]["major"]:
                    continue
                src, ref = (it["ref_x"], it["ref_en"]) if d == "x-en" else (it["ref_en"], it["ref_x"])
                out.append({"uid": f"x2|{lang}|{d}|{i}|{t}", "set": "x2", "lang": lang, "dir": d, "id": i, "translator": t, "cand": t,
                            "source": src, "reference": ref, "reference_en": None if d == "x-en" else it["ref_en"],
                            "candidate": (calls.get((t, f"{dk}|{i}")) or {}).get("text") or "(no translation)"})
    os.makedirs(W, exist_ok=True)
    json.dump(out, open(os.path.join(W, "flagged.json"), "w"), ensure_ascii=False, indent=0)
    print(len(out), "flagged items")
    sys.exit()

# report: join the split (Gemini every flagged item, Fable every Gemini name_only; name only only when both say so)
gem, gcost = {}, 0.0
for line in open(os.path.join(W, "verdicts-gemini.jsonl")):
    j = json.loads(line); gem.update(j["verdicts"]); gcost += j["costUsd"]
fab = {}
mp = json.load(open(os.path.join(W, "fable", "map.json"))) if os.path.exists(os.path.join(W, "fable", "map.json")) else {}
for vf in sorted(glob.glob(os.path.join(W, "fable", "batch-*.verdicts.json"))):
    for iid, v in json.load(open(vf)).items():
        fab[mp[iid]] = v
labels = {}
for it in json.load(open(os.path.join(W, "flagged.json"))):
    g, f = gem[it["uid"]], fab.get(it["uid"])
    if g["class"] == "name_only" and f is None:
        sys.exit(f"no Fable verdict for {it['uid']}")
    labels[it["uid"]] = {"gemini": g, "fable": f, "final": "name_only" if g["class"] == "name_only" and f["class"] == "name_only" else "meaning"}

def split(lang, d, t, a):
    names = sum(1 for u, v in labels.items() if u.startswith(f"x2|{lang}|{d}|") and u.endswith(f"|{t}") and v["final"] == "name_only")
    flagged = sum(1 for u in labels if u.startswith(f"x2|{lang}|{d}|") and u.endswith(f"|{t}"))
    b = a["by"][t]
    assert flagged == b["majors"], (lang, d, t, flagged, b["majors"])
    meaning = b["majors"] - names
    return {"translator": t, "adequacy": b["adequacy"], "adequacy_ci95": b["ci95"], "majors": b["majors"], "name_only": names,
            "major_rate": b["major_rate"], "meaning_rate": round(meaning / a["n"], 4),
            "tier_major": tier(b["major_rate"]), "tier_meaning": tier(meaning / a["n"]), "n": a["n"]}

page = {}
for dk, r in rows.items():
    a = r["after_drops"]
    lang, d = dk.split("|")
    r["chosen"] = split(lang, d, a["rule"]["pick"], a)
    r["today_split"] = split(lang, d, a["today"]["first"], a)
    c = r["chosen"]
    page.setdefault(lang, {})["x_en" if d == "x-en" else "en_x"] = {k: c[k] for k in ("translator", "adequacy", "major_rate", "meaning_rate", "tier_major", "tier_meaning", "n")}

lat = {}
for t in T:
    rs = [c for (tt, _), c in calls.items() if tt == t]
    ok = [c for c in rs if c["text"]]
    lat[t] = {"calls": len(rs), "failed": len(rs) - len(ok), "retried": sum(1 for c in rs if c["errors"]),
              "first_p50": pct([c["firstMs"] for c in ok], .5), "total_p50": pct([c["totalMs"] for c in ok], .5),
              "total_p90": pct([c["totalMs"] for c in ok], .9), "over_prod_timeout": sum(1 for c in ok if c.get("overProdTimeout")),
              "hosts": dict(collections.Counter(c.get("host") for c in rs)), "usd": round(sum(c.get("costUsd") or 0 for c in rs), 2)}
summary = {"latency": lat, "judge": {"usd": round(judge_cost, 2), "models": dict(judge_models)}, "split_gemini_usd": round(gcost, 4),
           "split_labels": {"flagged": len(labels), "gemini_name_only": sum(1 for v in labels.values() if v["gemini"]["class"] == "name_only"),
                            "both_name_only": sum(1 for v in labels.values() if v["final"] == "name_only")},
           "translators_usd": round(sum(v["usd"] for v in lat.values()), 2)}
json.dump({"summary": summary, "directions": rows}, open(os.path.join(EVAL, "results.json"), "w"), indent=1)
json.dump({l: page[l] for l in LANGS}, open(os.path.join(EVAL, "languages-extra2.json"), "w"), indent=1)
json.dump(dict(sorted((u, v) for u, v in labels.items())), open(os.path.join(EVAL, "labels.json"), "w"), indent=0)

dn = lambda lang, d: f"{lang}→en" if d == "x-en" else f"en→{lang}"
keys = [f"{l}|{d}" for l in LANGS for d in ("x-en", "en-x")]
print("### Per direction (after the answer-key drops)\n")
print("| direction | n | today (first) | rule's pick | adequacy [95% CI] | major (rate) | names only | meaning rate | tier by major | tier by meaning | change? |")
print("|---|---|---|---|---|---|---|---|---|---|---|")
for k in keys:
    r = rows[k]; a = r["after_drops"]; c = r["chosen"]
    print(f"| {dn(r['lang'], r['dir'])} | {a['n']} | {SHORT[a['today']['first']]} | {SHORT[c['translator']]} | {c['adequacy']} [{c['adequacy_ci95'][0]}, {c['adequacy_ci95'][1]}] | "
          f"{c['majors']} ({c['major_rate']*100:.1f}%) | {c['name_only']} | {c['meaning_rate']*100:.1f}% | {c['tier_major']} | {c['tier_meaning']} | "
          f"{'**yes**: ' + SHORT[a['today']['first']] + ' → ' + SHORT[c['translator']] if r['after_drops']['change'] else 'no'} |")
print("\n### Today's translator where the rule differs\n")
for k in keys:
    r = rows[k]
    if r["after_drops"]["change"]:
        t = r["today_split"]
        print(f"- {dn(r['lang'], r['dir'])}: today {SHORT[t['translator']]} {t['adequacy']}, major {t['majors']}/{t['n']} ({t['major_rate']*100:.1f}%, {t['tier_major']}), meaning {t['meaning_rate']*100:.1f}% ({t['tier_meaning']})")
print("\n### Scores, every translator (after drops)\n")
print("| direction | Gemma | sol | terra | 6.2-sol | Gemma − sol | terra − sol | 6.2-sol − sol | major G / s / t / 6.2 | chrF G / s / t / 6.2 | $/h G / s / t / 6.2 |")
print("|---|---|---|---|---|---|---|---|---|---|---|")
for k in keys:
    r = rows[k]; a = r["after_drops"]; b = a["by"]
    cell = lambda t: f"{b[t]['adequacy']} [{b[t]['ci95'][0]}, {b[t]['ci95'][1]}]"
    v = lambda t: f"{a['vs_sol'][t]['diff']:+} [{a['vs_sol'][t]['ci95'][0]}, {a['vs_sol'][t]['ci95'][1]}]"
    print(f"| {dn(r['lang'], r['dir'])} | {cell('gemma')} | {cell('sol')} | {cell('terra')} | {cell('sol62')} | {v('gemma')} | {v('terra')} | {v('sol62')} | "
          + " / ".join(f"{b[t]['major_rate']*100:.0f}%" for t in T) + " | " + " / ".join(str(b[t]["chrf"]) for t in T) + " | "
          + " / ".join(f"{b[t]['usd_per_hour']:.3f}" for t in T) + " |")
print("\n### Before the drops (all 100)\n")
print("| direction | rule's pick | adequacy | major rate |")
print("|---|---|---|---|")
for k in keys:
    r = rows[k]; a = r["before_drops"]; p = a["rule"]["pick"]
    print(f"| {dn(r['lang'], r['dir'])} | {SHORT[p]} | {a['by'][p]['adequacy']} | {a['by'][p]['major_rate']*100:.1f}% |")
print("\n" + json.dumps(summary))
