# results.md from hearing-en.json, results.json (answer-key contradictions dropped: the headline) and results-all.json (all sentences).
#   python3 -I tables_multi.py EVAL
import json, os, sys
EVAL = sys.argv[1]
NAME = {"gemma": "Gemma 4", "terra": "gpt-6.1-terra", "sol62": "gpt-6.2-sol"}
H = json.load(open(os.path.join(EVAL, "hearing-en.json")))["recognisers"]
out = ["# English recognisers for Talk: results", "", "## Hearing (449 FLEURS English sentences)", "",
       "| recogniser | CER | WER | heard exactly | WER − Azure (95% CI) | sentences better / worse than Azure | timing after the audio, median (p90), s | $/audio hour |",
       "|---|---:|---:|---:|---|---|---|---:|"]
for k, r in H.items():
    u, v, t = r["unique"], r.get("vs_azure"), r["timing"]
    tm = f"{t['median']} ({t['p90']}) request to text" if k == "azure" else \
         f"last final {t['last_final_median']} ({t['last_final_p90']}); stream end {t['stream_end_median']} ({t['stream_end_p90']})"
    out.append(f"| {r['recogniser']} | {u['cer']}% | {u['wer']}% | {u['exact']} | " +
               (f"{v['wer_diff']:+} ({v['wer_diff_ci95'][0]:+} to {v['wer_diff_ci95'][1]:+}) | {v['sentences_fewer_word_errors']} / {v['sentences_more_word_errors']}" if v else "— | —") +
               f" | {tm} | ${r['usd_per_audio_hour']} |")
out.append("")
for f, title in (("results.json", "Translations, answer-key contradictions dropped (headline)"), ("results-all.json", "Translations, all sentences")):
    p = os.path.join(EVAL, f)
    if not os.path.exists(p):
        continue
    R = json.load(open(p)); s = R["summary"]; C = s["candidates"]
    out += [f"## {title}", "", f"{s['directions']} directions, {s['direction_sentences']} sentences"
            + (f" ({s['dropped']['sentences']} dropped)" if s["dropped"]["sentences"] else "") + f"; missing grades {s['missing_grades']}.", "",
            "| English given to the translator | adequacy | major-error rate | − Azure: adequacy (95% CI) | − Azure: major (95% CI) | excellent / great / good / fair / basic |",
            "|---|---:|---:|---|---|---|"]
    for c in C:
        po = s["pooled"][c]; v = po.get("vs_azure"); ti = s["tiers"][c]
        out.append(f"| {c} | {po['adequacy']} | {po['major_rate']*100:.2f}% | " +
                   (f"{v['adequacy']:+} ({v['adequacy_ci95'][0]:+} to {v['adequacy_ci95'][1]:+}) | {v['major_rate']*100:+.2f} ({v['major_rate_ci95'][0]*100:+.2f} to {v['major_rate_ci95'][1]*100:+.2f})" if v else "— | —") +
                   f" | {' / '.join(str(ti[t]) for t in ('excellent', 'great', 'good', 'fair', 'basic'))} |")
    out.append("")
    for c in C:
        v = s["pooled"][c].get("vs_azure")
        if v:
            out += [f"- {c} against Azure: major-error rate significantly lower in {len(v['directions_major_lower_sig'])} directions "
                    f"({', '.join(v['directions_major_lower_sig']) or 'none'}), higher in {len(v['directions_major_higher_sig'])} "
                    f"({', '.join(v['directions_major_higher_sig']) or 'none'}); adequacy significantly higher in {len(v['directions_adequacy_higher_sig'])}, "
                    f"lower in {len(v['directions_adequacy_lower_sig'])}. Tier up in {len(v['tier_up'])} ({', '.join(v['tier_up']) or 'none'}), "
                    f"down in {len(v['tier_down'])} ({', '.join(v['tier_down']) or 'none'})."]
    out.append("")
    recs = [c for c in C if c not in ("clean", "azure")]
    hdr = "| lang | translator | n | " + " | ".join(f"{c} WER" for c in ["azure"] + recs) + " | " + " | ".join(f"{c} adequacy" for c in C) + " | " + \
          " | ".join(f"{c} major" for c in C) + " | " + " | ".join(f"{c} − azure major (95% CI)" for c in recs) + " | " + " | ".join(f"{c} tier" for c in C) + " |"
    out += [hdr, "|" + "---|" * (hdr.count("|") - 1)]
    for k, r in sorted(R["directions"].items()):
        b = r["by"]
        out.append(f"| {k} {r['name']} | {NAME.get(r['translator'], r['translator'])} | {r['n']} | " +
                   " | ".join(str(b[c]["english_wer"]) for c in ["azure"] + recs) + " | " +
                   " | ".join(str(b[c]["adequacy"]) for c in C) + " | " + " | ".join(f"{b[c]['major_rate']*100:.1f}%" for c in C) + " | " +
                   " | ".join(f"{b[c]['vs_azure']['major_rate']*100:+.1f} ({b[c]['vs_azure']['major_rate_ci95'][0]*100:+.1f} to {b[c]['vs_azure']['major_rate_ci95'][1]*100:+.1f})" for c in recs) + " | " +
                   " | ".join(b[c]["tier"] for c in C) + " |")
    out.append("")
open(os.path.join(EVAL, "results.md"), "w").write("\n".join(out))
