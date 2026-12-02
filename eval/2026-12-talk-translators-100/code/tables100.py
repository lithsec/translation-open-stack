# Markdown tables for the README from results.json and stage1.json (numbers and names only).
#   python3 -I tables100.py EVAL_DIR > results.md
import collections, json, os, sys
E = sys.argv[1]
R = json.load(open(os.path.join(E, "results.json")))
S1 = json.load(open(os.path.join(E, "stage1.json")))
S, D = R["summary"], R["directions"]
SH = {"gemma": "Gemma", "sol": "sol", "terra": "terra", "sol62": "6.2-sol", "luna": "luna"}
order = sorted(D.values(), key=lambda r: (r["name"], r["dir"] != "x-en"))
dn = lambda r: f"{r['lang']}→en" if r["dir"] == "x-en" else f"en→{r['lang']}"

print("## Stage 1\n\n### Latency (rule 1), on the stage-1 prompts against gpt-6-sol on the same prompts\n")
print("| model | answers | median total | gpt-6-sol median total | difference | over 6 s | first word p50 | dropped everywhere? |")
print("|---|---|---|---|---|---|---|---|")
for t, v in S1["latency"].items():
    print(f"| {SH[t]} | {v['answers']} | {v['median_total_ms']/1000:.2f} s | {v['sol_median_total_ms']/1000:.2f} s | {v['median_minus_sol_ms']/1000:+.2f} s | {v['over_6s']} ({v['over_6s_share']*100:.1f}%) | {v['first_p50_ms']/1000:.2f} s | {'**yes**' if v['dropped_everywhere'] else 'no'} |")
print("\n### Clear losers per direction (rule 2) and protection (rule 3)\n")
cnt = collections.Counter(); prot = []
for k, r in S1["directions"].items():
    for t, b in r["by"].items():
        if b["clear_loser"]:
            cnt[t] += 1
            if b["protected"]:
                prot.append((k, t))
print("| translator | clear loser in | dropped in |")
print("|---|---|---|")
for t in ["gemma", "terra", "sol62", "luna"]:
    dropped = sum(1 for r in S1["directions"].values() if r["by"][t]["dropped"])
    print(f"| {SH[t]} | {cnt[t]} | {dropped} |")
print(f"\nProtected clear losers kept: {', '.join(f'{t} {k}' for k, t in prot) or 'none'}.\n")
print("Gemma dropped (stage-1 Gemma − sol [95% CI], Gemma's mean [95% CI]):\n")
print("| direction | Gemma − sol | Gemma | why |")
print("|---|---|---|---|")
for k, r in sorted(S1["directions"].items()):
    b = r["by"]["gemma"]
    if b["dropped"]:
        print(f"| {k.replace('|x-en', '→en').replace('|en-x', ' (en→)')} | {b['diff_vs_sol']:+} [{b['diff_ci95'][0]}, {b['diff_ci95'][1]}] | {b['mean']} [{b['ci95'][0]}, {b['ci95'][1]}] | {b['why']} |")

print("\n## Final, per direction\n")
print("Adequacy 0-100 at up to 100 sentences (n per direction in `results.json`). Chosen: the rule's pick. Today: Talk's first translator (lithos-server main). Best: highest mean (ties: fewer major errors, then chrF); \"=\" lists the translators level with it (paired 95% interval includes 0). Dropped translators: \"–\".\n")
print("| language | direction | n | Gemma | sol | terra | 6.2-sol | best | chosen (score, tier) | today (score) | change? | $/h chosen / sol |")
print("|---|---|---|---|---|---|---|---|---|---|---|---|")
for r in order:
    cell = lambda t: (str(r["by"][t]["adequacy"]) if t in r["survivors"] else "–")
    best = SH[r["best"]] + (f" (= {', '.join(SH[t] for t in r['tied_with_best'])})" if r["tied_with_best"] else " (clear)")
    ch = r["chosen"]
    print(f"| {r['name']} | {dn(r)} | {r['by']['sol']['n']} | {cell('gemma')} | {cell('sol')} | {cell('terra')} | {cell('sol62')} | {best} | **{SH[ch]}** ({r['chosen_score']}, {r['tier']}) | {SH[r['today']]} ({r['today_score']}) | {'**yes**' if r['change'] else 'no'} | {r['by'][ch]['usd_per_hour']:.3f} / {r['by']['sol']['usd_per_hour']:.3f} |")

print("\n## Changes from today\n")
print("| direction | today (score) | chosen (score) | why |")
print("|---|---|---|---|")
for r in order:
    if not r["change"]:
        continue
    s = {t: r["by"][t]["adequacy"] for t in r["survivors"]}
    def why():
        bits = []
        if "gemma" in r["survivors"]:
            g = r["by"]["gemma"]["vs_sol"]
            bits.append(f"Gemma − sol {g['diff']:+} [{g['ci95'][0]}, {g['ci95'][1]}]: {'passes' if r['rule']['gemma_passes'] else 'fails'}")
        else:
            bits.append("Gemma dropped at stage 1")
        for t in ("terra", "sol62"):
            if t in r["survivors"]:
                v = r["by"][t]["vs_sol"]
                bits.append(f"{SH[t]} − sol {v['diff']:+} [{v['ci95'][0]}, {v['ci95'][1]}]: {'passes' if r['rule']['passing_vs_sol'][t] else 'fails'}")
        return "; ".join(bits)
    print(f"| {dn(r)} | {SH[r['today']]} ({r['today_score']}) | {SH[r['chosen']]} ({r['chosen_score']}) | {why()} |")
