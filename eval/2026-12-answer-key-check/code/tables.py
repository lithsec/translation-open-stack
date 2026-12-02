# From results.json (rescore.py's output) and checks.json: writes rescored.json and prints results.md.
# Ids, numbers and names only.
#   python3 -I tables.py EVAL_DIR > results.md
import collections, json, os, statistics, sys
E = sys.argv[1]
R = json.load(open(os.path.join(E, "results.json")))
C = json.load(open(os.path.join(E, "checks.json")))["languages"]
b, a = R["before"], R["after"]
SH = {"gemma": "Gemma", "sol": "sol", "terra": "terra", "sol62": "6.2-sol", "luna": "luna", "flash": "Flash"}
dn = lambda r: f"{r['lang']}→en" if r["dir"] == "x-en" else f"en→{r['lang']}"
order = sorted(b, key=lambda k: (b[k]["eval"] != "fleurs-100", b[k]["name"], b[k]["dir"] != "x-en"))
nmaj = lambda r: round(r["major_rate"] * r["n"])

json.dump({k: {"eval": a[k]["eval"], "chosen": a[k]["chosen"], "rule_pick": a[k]["rule_pick"], "override": a[k]["override"],
               "adequacy": a[k]["adequacy"], "major_rate": a[k]["major_rate"], "n": a[k]["n"], "tier": a[k]["tier"]} for k in order},
          open(os.path.join(E, "rescored.json"), "w"), indent=1)

print("## Dropped sentences per language\n")
print("Checked: distinct sentences in the two evals. Flash: flagged by gemini-flash-latest. Dropped: Flash and Fable both say the English key does not say what the original says.\n")
print("| language | checked | Flash flagged | dropped | dropped ids (kind of difference) |")
print("|---|---|---|---|---|")
names = {r["lang"]: r["name"] for r in b.values()}
for l in sorted(C, key=lambda l: names[l]):
    c = C[l]
    ids = ", ".join(f"{i} ({k})" for i, k in c["kinds"].items()) or "–"
    print(f"| {names[l]} ({l}) | {c['checked']} | {c['flash_flagged']} | {c['dropped']} | {ids} |")
tot = lambda f: sum(c[f] for c in C.values())
print(f"| **all** | {tot('checked')} | {tot('flash_flagged')} | {tot('dropped')} | |")
kinds = collections.Counter(k for c in C.values() for k in c["kinds"].values())
print("\nKinds of difference among the dropped: " + ", ".join(f"{k} {n}" for k, n in kinds.most_common()) + ".\n")

print("## Pick flips\n")
flips = [k for k in order if b[k]["rule_pick"] != a[k]["rule_pick"]]
print("| direction | rule's pick before (score, major) | after (score, major) | used after (with the owner's Khmer decision) |")
print("|---|---|---|---|")
for k in flips:
    pb, pa = b[k]["rule_pick"], a[k]["rule_pick"]
    print(f"| {dn(b[k])} | {SH[pb]} ({b[k]['by'][pb]['adequacy']}, {b[k]['by'][pb]['major_rate']*100:.1f}%) | {SH[pa]} ({a[k]['by'][pa]['adequacy']}, {a[k]['by'][pa]['major_rate']*100:.1f}%) | {SH[a[k]['chosen']]} |")
print(f"\n{len(flips)} rule picks flip; {sum(b[k]['chosen'] != a[k]['chosen'] for k in order)} change the translator used.\n")

print("## Tier changes (by the chosen translator's major-error rate)\n")
print("\"Boundary\": the same number of major errors over fewer sentences crosses a threshold (e.g. 2/100 = 2.0% to 2/94 = 2.1%).\n")
print("| direction | before: translator, majors/n, tier | after: translator, majors/n, tier | note |")
print("|---|---|---|---|")
tc = [k for k in order if b[k]["tier"] != a[k]["tier"]]
for k in tc:
    rb, ra = b[k], a[k]
    note = "boundary" if rb["chosen"] == ra["chosen"] and nmaj(rb) == nmaj(ra) else ("translator changed" if rb["chosen"] != ra["chosen"] else "")
    print(f"| {dn(rb)} | {SH[rb['chosen']]}, {nmaj(rb)}/{rb['n']}, {rb['tier']} | {SH[ra['chosen']]}, {nmaj(ra)}/{ra['n']}, {ra['tier']} | {note} |")
up = sum(1 for k in tc if ["Basic", "Fair", "Good", "Great", "Excellent"].index(a[k]["tier"]) > ["Basic", "Fair", "Good", "Great", "Excellent"].index(b[k]["tier"]))
print(f"\n{len(tc)} tiers change: {up} up, {len(tc) - up} down.\n")
print("Tiers before → after: " + ", ".join(f"{t} {sum(b[k]['tier'] == t for k in order)} → {sum(a[k]['tier'] == t for k in order)}" for t in ["Excellent", "Great", "Good", "Fair", "Basic"]) + ".\n")

print("## Overall\n")
print("| eval | direction | mean chosen adequacy before → after | mean chosen major rate before → after |")
print("|---|---|---|---|")
for ev in ("fleurs-100", "flores-extra"):
    for d in ("x-en", "en-x"):
        ks = [k for k in order if b[k]["eval"] == ev and b[k]["dir"] == d]
        m = lambda R, f: statistics.mean(R[k][f] for k in ks)
        print(f"| {ev} | {'into English' if d == 'x-en' else 'out of English'} ({len(ks)}) | {m(b, 'adequacy'):.1f} → {m(a, 'adequacy'):.1f} | {m(b, 'major_rate')*100:.1f}% → {m(a, 'major_rate')*100:.1f}% |")

print("\n## Every direction, before → after\n")
print("Chosen: the rule's pick (Khmer: gpt-6.2-sol both ways, the owner's 2026-12-02 decision). Adequacy 0-100 [95% CI], major-error rate, tier by major rate. n: sentences scored.\n")
print("| language | direction | chosen before | adequacy before | major before | tier before | chosen after | n after | adequacy after | major after [95% CI] | tier after | chosen − sol after [95% CI] |")
print("|---|---|---|---|---|---|---|---|---|---|---|---|")
for k in order:
    rb, ra = b[k], a[k]
    cb, ca = rb["by"][rb["chosen"]], ra["by"][ra["chosen"]]
    vs = ca.get("vs_sol")
    vs = f"{vs['diff']:+} [{vs['ci95'][0]}, {vs['ci95'][1]}]" if vs else "–"
    print(f"| {rb['name']} | {dn(rb)} | {SH[rb['chosen']]} | {cb['adequacy']} [{cb['ci95'][0]}, {cb['ci95'][1]}] | {cb['major_rate']*100:.1f}% | {rb['tier']} | "
          f"{SH[ra['chosen']]} | {ra['n']} | {ca['adequacy']} [{ca['ci95'][0]}, {ca['ci95'][1]}] | {ca['major_rate']*100:.1f}% [{ca['major_ci95'][0]*100:.1f}, {ca['major_ci95'][1]*100:.1f}] | {ra['tier']} | {vs} |")
