# Markdown tables for the README from results.json (numbers and names only).
#   python3 -I tables.py EVAL_DIR > tables.md
import json, os, sys

R = json.load(open(os.path.join(sys.argv[1], "results.json")))
S, D = R["summary"], R["directions"]
T = ["gemma", "sol", "terra", "flash"]
NAME = {"gemma": "Gemma 4", "sol": "gpt-6-sol", "terra": "gpt-6.1-terra", "flash": "Gemini 3.8 Flash"}
SHORT = {"gemma": "Gemma", "sol": "sol", "terra": "terra", "flash": "Flash"}
ARROW = {"x-en": "→en", "en-x": "en→"}

def dname(r):
    return f"{r['lang']}→en" if r["dir"] == "x-en" else f"en→{r['lang']}"

print("### Overall\n")
print("| translator | into English: adequacy / major / chrF / wins | out of English: adequacy / major / chrF / wins | first token p50 / p90 (s) | last word p50 / p90 (s) | $/h median (into / out of en) | failed calls | over production timeout |")
print("|---|---|---|---|---|---|---|---|")
for t in T:
    a, b, l = S["overall"]["x-en"][t], S["overall"]["en-x"][t], S["latency"][t]
    print(f"| {NAME[t]} | {a['adequacy']} / {a['major_rate']*100:.1f}% / {a['chrf']} / {a['wins']} | {b['adequacy']} / {b['major_rate']*100:.1f}% / {b['chrf']} / {b['wins']} | "
          f"{l['first_p50']/1000:.2f} / {l['first_p90']/1000:.2f} | {l['total_p50']/1000:.2f} / {l['total_p90']/1000:.2f} | {a['usd_per_hour_median']:.3f} / {b['usd_per_hour_median']:.3f} | {l['failed']} | {l['over_prod_timeout']} |")

print("\n### Winners per direction\n")
print("Adequacy 0-100 (judge's 1-5 rescaled). \"Clear\": the winner's paired lead over the runner-up has a 95% bootstrap interval above 0; otherwise the tied translators are listed. chrF: the translator with the best chrF, where it differs from the judge's winner.\n")
print("| language | direction | recogniser (x→en) | Gemma | sol | terra | Flash | winner | lead [95% CI] | clear? | tied with winner | chrF winner if different |")
print("|---|---|---|---|---|---|---|---|---|---|---|---|")
for k, r in sorted(D.items(), key=lambda kv: (kv[1]["name"], kv[1]["dir"] != "x-en")):
    sc = " | ".join(f"{r['by'][t]['adequacy']}" for t in T)
    tied = ", ".join(SHORT[t] for t in r["tied_with_winner"]) or "-"
    cw = SHORT[r["chrf_winner"]] if r["chrf_winner"] != r["winner"] else ""
    print(f"| {r['name']} | {dname(r)} | {r['recogniser'] or ''} | {sc} | **{SHORT[r['winner']]}** | +{r['lead']} [{r['lead_ci95'][0]}, {r['lead_ci95'][1]}] | {'yes' if r['clear'] else 'no'} | {tied} | {cw} |")

print("\n### Detail per direction\n")
print("| direction | translator | adequacy [95% CI] | fluency | major | chrF | first p50 (ms) | last p50 (ms) | $/h |")
print("|---|---|---|---|---|---|---|---|---|")
for k, r in sorted(D.items(), key=lambda kv: (kv[1]["name"], kv[1]["dir"] != "x-en")):
    for t in T:
        b = r["by"][t]
        print(f"| {dname(r)} | {SHORT[t]} | {b['adequacy']} [{b['ci95'][0]}, {b['ci95'][1]}] | {b['fluency']} | {b['major_rate']*100:.0f}% | {b['chrf']} | {b['first_p50_ms']} | {b['total_p50_ms']} | {b['usd_per_hour']} |")

def ci(v):
    return f"{v['diff']:+} [{v['ci95'][0]}, {v['ci95'][1]}]"

def noise(v):
    return "outside" if v["ci95"][0] > 0 or v["ci95"][1] < 0 else "within"

print("\n### Gemma or sol: today's rule table against the rule on these scores\n")
print("Only the directions where the rule's pick changes. Today: lithos-server `ruleGemmaTranslates` on hybrid-gemma/mai-gemma (as it runs, `gemmaTranslates`, differs only for en→fr: Gemma by the owner's decision). Gemma − sol: paired mean difference in points, 95% bootstrap interval; \"noise\": whether that interval includes 0.\n")
print("| direction | today (rule) | today (as it runs) | rule on these scores | Gemma | sol | Gemma − sol [95% CI] | difference vs noise |")
print("|---|---|---|---|---|---|---|---|")
for k, r in sorted(D.items(), key=lambda kv: (kv[1]["gemma_or_sol_by_rule"], kv[1]["dir"], kv[1]["name"])):
    if r["gemma_or_sol_by_rule"] == r["talk_today"]["rule"]:
        continue
    v = r["vs_sol"]["gemma"]
    print(f"| {dname(r)} | {r['talk_today']['rule']} | {r['talk_today']['live']} | **{r['gemma_or_sol_by_rule']}** | {r['by']['gemma']['adequacy']} | {r['by']['sol']['adequacy']} | {ci(v)} | {noise(v)} |")

print("\n### Live Translation's terra directions\n")
print("| direction | terra | sol | terra − sol [95% CI] | rule (terra vs sol) |")
print("|---|---|---|---|---|")
for k, r in sorted(D.items(), key=lambda kv: (kv[1]["name"], kv[1]["dir"] != "x-en")):
    if not r["lt_terra_today"]:
        continue
    v = r["vs_sol"]["terra"]
    print(f"| {dname(r)} | {r['by']['terra']['adequacy']} | {r['by']['sol']['adequacy']} | {ci(v)} | {'terra' if r['rule']['terra_vs_sol'] else '**sol**'} |")

print("\n### Where terra or Flash fails the rule against sol\n")
print("| direction | candidate | candidate | sol | candidate − sol [95% CI] |")
print("|---|---|---|---|---|")
for k, r in sorted(D.items(), key=lambda kv: (kv[1]["name"], kv[1]["dir"] != "x-en")):
    for t in ("terra", "flash"):
        if not r["rule"][f"{t}_vs_sol"]:
            print(f"| {dname(r)} | {SHORT[t]} | {r['by'][t]['adequacy']} | {r['by']['sol']['adequacy']} | {ci(r['vs_sol'][t])} |")

print("\n### The rule's pick across all four (Standard) and without Gemini (Private)\n")
print("Cheapest translator (Gemma < Flash < terra < sol, by measured $/h) whose score is at least the direction's best, or within 5 points of it and at least 80. Private: the same over Gemma, terra and sol (never Gemini).\n")
print("| direction | Standard pick | Private pick | today (Talk) |")
print("|---|---|---|---|")
for k, r in sorted(D.items(), key=lambda kv: (kv[1]["name"], kv[1]["dir"] != "x-en")):
    print(f"| {dname(r)} | {SHORT[r['pick_standard']]} | {SHORT[r['pick_private']]} | {r['talk_today']['live']} |")

print("\n### Compact: winner, the rule's picks and today, per language\n")
print("Winner: highest mean judge adequacy (✓ = lead over the runner-up outside noise; otherwise tied with the listed). Std / Priv: the rule's pick at Standard / Private. Today: Talk's Gemma-or-sol as it runs (* = Live Translation runs terra here).\n")
print("| language | x→en winner | tied | Std / Priv / today | en→x winner | tied | Std / Priv / today |")
print("|---|---|---|---|---|---|---|")
langs = sorted({r["lang"]: r["name"] for r in D.values()}.items(), key=lambda kv: kv[1])
for code, name in langs:
    cells = []
    for d in ("x-en", "en-x"):
        r = D[f"{code}|{d}"]
        w = SHORT[r["winner"]] + (" ✓" if r["clear"] else "")
        tied = ", ".join(SHORT[t] for t in r["tied_with_winner"]) or "-"
        today = r["talk_today"]["live"] + ("*" if r["lt_terra_today"] else "")
        cells += [w, tied, f"{SHORT[r['pick_standard']]} / {SHORT[r['pick_private']]} / {today}"]
    print(f"| {name} ({code}) | " + " | ".join(cells) + " |")
