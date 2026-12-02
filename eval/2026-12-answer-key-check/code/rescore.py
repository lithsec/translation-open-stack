# Rescore both translator evals without the sentences whose English answer key does not say what the original says.
# Reuses the existing judgments only (no new translation or grading). Scoring as ../../2026-12-talk-translators-100/
# code/analyze100.py and ../../2026-12-talk-translators-extra/code/analyze_extra.py: adequacy 1-5 rescaled to 0-100,
# 2,000-sample bootstrap 95% intervals with the same seeds, paired intervals against sol, major-error rate.
# The rule as those scripts apply it, plus the owner's 2026-12-02 decision: gpt-6.2-sol both ways for Khmer.
# Tier by the chosen translator's major-error rate: Excellent <=2%, Great <=5%, Good <=10%, Fair <=20%, Basic >20%.
#   python3 -I rescore.py DATA_100 EVAL_100 DATA_EXTRA DROPPED_JSON OUT_JSON
# DROPPED_JSON: {lang: [ids]} (an empty {} gives the published numbers). Ids, numbers and names only.
import collections, glob, json, os, random, statistics, sys

D100, E100, DEX, DROP, OUT = sys.argv[1:6]
dropped = {(l, str(i)) for l, ids in json.load(open(DROP)).items() for i in ids}
B, WPH = 2000, 9000
pts = lambda a: (a - 1) / 4 * 100
def boot(xs, seed):
    rnd = random.Random(seed); n = len(xs)
    ms = sorted(sum(xs[rnd.randrange(n)] for _ in range(n)) / n for _ in range(B))
    return ms[int(0.025 * B)], ms[int(0.975 * B) - 1]
passes = lambda c, ref: c >= ref or (ref - c <= 5 and c >= 80)
def tier(m):
    return "Excellent" if m <= 0.02 else "Great" if m <= 0.05 else "Good" if m <= 0.10 else "Fair" if m <= 0.20 else "Basic"
def adequacy_tier(s):  # the published READMEs' tier, by adequacy, for reference
    return "Excellent" if s >= 95 else "Great" if s >= 90 else "Good" if s >= 85 else "Fair" if s >= 75 else "Basic"

def load_calls(data):
    calls = {}
    for f in sorted(glob.glob(os.path.join(data, "calls", "*.jsonl"))):
        for line in open(f):
            r = json.loads(line); k = (r["translator"], r["key"])
            if r["text"] or k not in calls:
                calls[k] = r
    return calls

def score(dk, lang, ids, ts, judg, calls, item_by, seed_fmt):
    """Per-translator numbers over ids (already filtered). seed_fmt(t) gives the published bootstrap seed."""
    by, adeq = {}, {}
    for t in ts:
        a, major, cost, words = [], [], 0.0, 0
        for i in ids:
            ik = f"{dk}|{i}"
            s = judg.get(ik, {}).get(t)
            if s is None:
                continue
            a.append(pts(s["adequacy"])); major.append(bool(s["major"]))
            cost += (calls.get((t, ik)) or {}).get("costUsd") or 0; words += len(item_by[(lang, i)]["ref_en"].split())
        adeq[t] = a
        lo, hi = boot(a, seed_fmt(t))
        mlo, mhi = boot([float(m) for m in major], seed_fmt(t) + "major")
        by[t] = {"n": len(a), "adequacy": round(statistics.mean(a), 1), "ci95": [round(lo, 1), round(hi, 1)],
                 "major_rate": round(sum(major) / len(major), 3), "major_ci95": [round(mlo, 3), round(mhi, 3)],
                 "usd_per_hour": round(cost / words * WPH, 3)}
    return by, adeq

def run100(drop):
    items = json.load(open(os.path.join(D100, "items.json")))
    picks = json.load(open(os.path.join(D100, "picks.json")))
    cands = json.load(open(os.path.join(D100, "cands-final.json")))
    calls = load_calls(D100)
    judg = {}
    for f in sorted(glob.glob(os.path.join(D100, "judgments-*.jsonl"))):
        for line in open(f):
            for ik, sc in json.loads(line)["scores"].items():
                judg.setdefault(ik, {}).update(sc)
    item_by = {(it["lang"], it["id"]): it for it in items}
    rows = {}
    for lang, p in picks.items():
        ids = [i for i in p["ids"] if (lang, str(i)) not in drop]
        for d in ("x-en", "en-x"):
            dk = f"{lang}|{d}"; surv = cands[dk]
            by, adeq = score(dk, lang, ids, surv, judg, calls, item_by, lambda t: f"{dk}{t}")
            for t in surv:
                if t != "sol":
                    dd = [x - y for x, y in zip(adeq[t], adeq["sol"])]
                    by[t]["vs_sol"] = {"diff": round(statistics.mean(dd), 1), "ci95": [round(v, 1) for v in boot(dd, f"{dk}{t}sol")]}
            s = {t: by[t]["adequacy"] for t in surv}
            gemma_ok = "gemma" in surv and passes(s["gemma"], s["sol"])
            front = sorted([t for t in ("terra", "sol62") if t in surv and passes(s[t], s["sol"])], key=lambda t: by[t]["usd_per_hour"])
            chosen = "gemma" if gemma_ok else (front[0] if front else "sol")
            rule = chosen
            if lang == "km":  # owner 2026-12-02: gpt-6.2-sol both ways for Khmer
                chosen = "sol62"
            rows[dk] = {"lang": lang, "name": p["name"], "dir": d, "eval": "fleurs-100", "survivors": surv, "by": by,
                        "rule_pick": rule, "chosen": chosen, "override": "owner 2026-12-02: gpt-6.2-sol both ways for Khmer" if lang == "km" else None,
                        "adequacy": by[chosen]["adequacy"], "major_rate": by[chosen]["major_rate"], "n": by[chosen]["n"],
                        "tier": tier(by[chosen]["major_rate"]), "adequacy_tier": adequacy_tier(by[chosen]["adequacy"])}
    return rows

def runextra(drop):
    T = ["gemma", "sol", "terra", "flash"]
    items = json.load(open(os.path.join(DEX, "items.json")))
    picks = json.load(open(os.path.join(DEX, "picks.json")))
    calls = load_calls(DEX)
    judg = {}
    for line in open(os.path.join(DEX, "judgments.jsonl")):
        judg.update(json.loads(line)["scores"])
    item_by = {(it["lang"], it["id"]): it for it in items}
    ids_by = collections.defaultdict(list)
    for it in items:
        if (it["lang"], str(it["id"])) not in drop:
            ids_by[it["lang"]].append(it["id"])
    rows = {}
    for lang in ids_by:
        for d in ("x-en", "en-x"):
            dk = f"{lang}|{d}"
            by, adeq = score(dk, lang, ids_by[lang], T, judg, calls, item_by, lambda t: f"{lang}{d}{t}")
            for t in ("gemma", "terra", "flash"):
                dd = [x - y for x, y in zip(adeq[t], adeq["sol"])]
                by[t]["vs_sol"] = {"diff": round(statistics.mean(dd), 1), "ci95": [round(v, 1) for v in boot(dd, f"{lang}{d}{t}sol")]}
            s = {t: by[t]["adequacy"] for t in T}
            chosen = "gemma" if passes(s["gemma"], s["sol"]) else ("terra" if passes(s["terra"], s["sol"]) else "sol")
            rows[dk] = {"lang": lang, "name": picks[lang]["name"], "dir": d, "eval": "flores-extra", "by": by, "rule_pick": chosen,
                        "chosen": chosen, "override": None, "adequacy": by[chosen]["adequacy"], "major_rate": by[chosen]["major_rate"],
                        "n": by[chosen]["n"], "tier": tier(by[chosen]["major_rate"]), "adequacy_tier": adequacy_tier(by[chosen]["adequacy"])}
    return rows

before = {**run100(set()), **runextra(set())}
after = {**run100(dropped), **runextra(dropped)}
# Check: with nothing dropped the numbers must equal the published results.json files.
pub = json.load(open(os.path.join(E100, "results.json")))["directions"]
pubx = json.load(open(os.path.join(os.path.dirname(E100.rstrip("/")), "2026-12-talk-translators-extra", "results.json")))["directions"]
mism = []
for dk, r in before.items():
    p = (pub if r["eval"] == "fleurs-100" else pubx)[dk]
    for t, b in r["by"].items():
        if b["adequacy"] != p["by"][t]["adequacy"] or b["ci95"] != p["by"][t]["ci95"] or b["major_rate"] != p["by"][t]["major_rate"]:
            mism.append((dk, t))
    pick = p["chosen"] if r["eval"] == "fleurs-100" else p["rule"]["first"]
    if r["rule_pick"] != pick:
        mism.append((dk, "pick"))
print("reproduces published numbers:", not mism, mism[:10])
json.dump({"before": before, "after": after, "reproduces_published": not mism}, open(OUT, "w"), indent=1)
