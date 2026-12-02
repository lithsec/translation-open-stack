# results.md from results.json (and results-dropped.json when present): per-direction clean vs heard, both ways.
#   python3 -I tables_heard.py EVAL
import json, os, sys
EVAL = sys.argv[1]
NAME = {"gemma": "Gemma 4", "terra": "gpt-6.1-terra", "sol62": "gpt-6.2-sol"}
out = []
for f, title in (("results.json", "All sentences"), ("results-dropped.json", "Answer-key contradictions dropped")):
    p = os.path.join(EVAL, f)
    if not os.path.exists(p):
        continue
    R = json.load(open(p)); s = R["summary"]
    po = s["pooled"]
    out += [f"## {title}", "",
            f"{s['directions']} directions, {s['direction_sentences']} sentences" + (f" ({s['dropped']['sentences']} dropped)" if s["dropped"]["sentences"] else "") + ".", "",
            f"- Pooled adequacy: clean {po['clean']['adequacy']}, heard {po['heard']['adequacy']}; heard − clean {po['diff_adequacy']['mean']} "
            f"(95% CI {po['diff_adequacy']['ci95'][0]} to {po['diff_adequacy']['ci95'][1]}).",
            f"- Pooled major-error rate: clean {po['clean']['major_rate']*100:.2f}%, heard {po['heard']['major_rate']*100:.2f}%; heard − clean "
            f"{po['diff_major_rate']['mean']*100:.2f} points (95% CI {po['diff_major_rate']['ci95'][0]*100:.2f} to {po['diff_major_rate']['ci95'][1]*100:.2f}).",
            f"- Tiers by major-error rate, clean: {s['tiers']['clean']}; heard: {s['tiers']['heard']}. "
            f"{len(s['tier_changes'])} directions change tier ({s['tier_down']} down, {s['tier_up']} up).",
            f"- Adequacy significantly lower when heard (CI below 0): {len(s['adequacy_significantly_lower'])} directions; higher: {len(s['adequacy_significantly_higher'])}. "
            f"Major-error rate significantly higher: {len(s['major_rate_significantly_higher'])}; lower: {len(s['major_rate_significantly_lower'])}.", "",
            "By how well Azure heard the sentence (sentence WER, %):", "",
            "| WER | sentences | clean adequacy | heard adequacy | clean major | heard major |", "|---|---:|---:|---:|---:|---:|"]
    for b, v in s["by_sentence_wer"].items():
        out.append(f"| {b} | {v['sentences']} | {v['clean_adequacy']} | {v['heard_adequacy']} | {v['clean_major_rate']*100:.1f}% | {v['heard_major_rate']*100:.1f}% |")
    out += ["", "| lang | translator | n | English WER | clean adequacy | heard adequacy | diff (95% CI) | clean major | heard major | clean tier | heard tier |",
            "|---|---|---:|---:|---:|---:|---|---:|---:|---|---|"]
    for k, r in sorted(R["directions"].items()):
        d = r["diff"]
        out.append(f"| {k} {r['name']} | {NAME.get(r['translator'], r['translator'])} | {r['n']} | {r['english_heard']['wer']} | {r['clean']['adequacy']} | "
                   f"{r['heard']['adequacy']} | {d['adequacy']} ({d['adequacy_ci95'][0]} to {d['adequacy_ci95'][1]}) | {r['clean']['major_rate']*100:.1f}% | "
                   f"{r['heard']['major_rate']*100:.1f}% | {r['clean']['tier']} | {r['heard']['tier']}{' ←' if r['tier_change'] else ''} |")
    out.append("")
open(os.path.join(EVAL, "results.md"), "w").write("# English heard first: results\n\n" + "\n".join(out))
