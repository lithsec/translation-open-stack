# Unblind the Fable judges' grades (DATA/judgments/<lang>_<dir>.json, by item number and letter) with
# DATA/judge-key.json, and average per direction and translator: adequacy, fluency (1-5), major-error share.
#   python3 -I tally.py ITEMS.json DATA_DIR   -> DATA/judge_results.json, a table on stdout
import json, os, sys
ITEMS, D = sys.argv[1], sys.argv[2]
data = json.load(open(ITEMS)); key = json.load(open(os.path.join(D, "judge-key.json")))
by_n = {}
for ik, k in key.items():
    lang, d, _ = ik.split("|"); by_n[(lang, d, k["n"])] = (ik, k)
res, missing = {}, []
for lang in data["langs"]:
    for d in ("x-en", "en-x"):
        p = os.path.join(D, "judgments", f"{lang}_{d}.json")
        if not os.path.exists(p):
            missing.append(f"{lang}_{d}"); continue
        for it in json.load(open(p))["items"]:
            ik, k = by_n[(lang, d, int(it["item"]))]
            for L, sc in it["scores"].items():
                if L not in k or L == "n":
                    continue
                cell = res.setdefault(lang, {}).setdefault(d, {}).setdefault(k[L], {"n": 0, "adequacy": 0, "fluency": 0, "major": 0})
                cell["n"] += 1; cell["adequacy"] += sc["adequacy"]; cell["fluency"] += sc["fluency"]; cell["major"] += bool(sc["major"])
for lang in res:
    for d in res[lang]:
        for s, c in res[lang][d].items():
            n = c["n"]; res[lang][d][s] = {"n": n, "adequacy": round(c["adequacy"] / n, 2), "fluency": round(c["fluency"] / n, 2), "major_pct": round(100 * c["major"] / n, 1)}
json.dump(res, open(os.path.join(D, "judge_results.json"), "w"), indent=1)
SYS = ["gemma", "hymt", "index", "plamo"]
for d in ("en-x", "x-en"):
    print(f"\n{d}: adequacy (major %)")
    print("lang  " + "".join(f"{s:>14}" for s in SYS))
    for lang in data["langs"]:
        r = res.get(lang, {}).get(d, {})
        print(f"{lang:5} " + "".join(f"{r[s]['adequacy']:7.2f} ({r[s]['major_pct']:3.0f})" if s in r else f"{'-':>14}" for s in SYS))
if missing:
    print("missing:", " ".join(missing))
