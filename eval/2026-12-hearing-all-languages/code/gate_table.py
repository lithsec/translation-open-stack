# The README's tables for "Does the turn gate drop speech?", from gate_sim.py's results.
#   python3 -I gate_table.py gate/results.json
import json, sys

d = json.load(open(sys.argv[1])); R = d["rows"]
SNRS = [40, 30, 20, 15, 10, 8, 6]
NAMES = {"current": "app today", "a": "(a) floor from quiet chunks only", "b": "(b) fall fast, rise slowly",
         "c": "(c) floor capped at speech / 5", "b-always": "(b) updated while open too"}

def row(level, kind, snr, hub, rule):
    return next(r for r in R if (r["level"], r["kind"], r["snr"], r["hub"], r["rule"]) == (level, kind, snr, hub, rule))

def table(level, kind, hub, rules, cell, head):
    print(f"| {head} | " + " | ".join(f"{s} dB" for s in SNRS) + " |")
    print("|---|" + "---:|" * len(SNRS))
    for rule in rules:
        print(f"| {NAMES[rule]} | " + " | ".join(cell(row(level, kind, s, hub, rule)) for s in SNRS) + " |")
    print()

recall = lambda r: f"{100 * r['recall']:.0f}%"
both = lambda r: f"{100 * r['recall']:.0f}% / {r['noise_only_pieces_per_min']:.1f} ({100 * r['noise_only_sent_share']:.0f}%)"
for level in (0.05, 0.12):
    for kind in ("pink", "babble", "swell"):
        print(f"**Level {level}, {kind} noise, RouteHearHub** (recall / on noise alone: pieces a minute (share of time sent))\n")
        table(level, kind, "route", ["current", "a", "b", "c", "b-always"], both, "Floor rule")
print("**Every hub, the app's floor rule, level 0.05, pink noise** (recall)\n")
print("| Hub | " + " | ".join(f"{s} dB" for s in SNRS) + " |"); print("|---|" + "---:|" * len(SNRS))
for hub, name in [("route", "RouteHearHub (0.3 s preroll, 0.6 s end)"), ("azure", "AzureStreamHub (0.5 s, 1 s)"),
                  ("standard", "StandardHub (0.3 s, 0.4 s)"), ("route+near", "NearVoiceGate, then RouteHearHub"),
                  ("azure+near", "NearVoiceGate, then AzureStreamHub")]:
    print(f"| {name} | " + " | ".join(recall(row(0.05, "pink", s, hub, "current")) for s in SNRS) + " |")
print()
print("**Why the app's gate missed speech** (level 0.05, RouteHearHub: strong chunks missed, seconds)\n")
print("| Noise | SNR | Missed | Floor raised by speech | Other | Lockouts over 1 s | Floor when missed / noise-only floor (p50) | Lockout ended by a chunk at (x level, p50) |")
print("|---|---:|---:|---:|---:|---:|---:|---:|")
for kind in ("pink", "babble"):
    for s in SNRS:
        r = row(0.05, kind, s, "route", "current"); m = r["missed_by"]
        print(f"| {kind} | {s} dB | {r['strong_missed_s']} | {m['floor_raised_by_speech']} | {m['under_bar_at_noise_floor'] + m['floor_left_by_burst']:.1f} | "
              f"{r['lockouts']} | {r['floor_over_noise_only_floor_when_missed_p50_p90'][0]} | {r['lockout_reopened_at_level_x']} |")
print()
print("**By language** (level 0.05, pink, RouteHearHub, app's rule: recall)\n")
langs = list(row(0.05, "pink", 40, "route", "current")["recall_by_language"])
print("| SNR | " + " | ".join(langs) + " |"); print("|---|" + "---:|" * len(langs))
for s in SNRS:
    r = row(0.05, "pink", s, "route", "current")["recall_by_language"]
    print(f"| {s} dB | " + " | ".join(f"{100 * r[k]:.0f}%" for k in langs) + " |")
print()
print("**The earlier clips** (pieces_clips.py, level 0.05, the app's gate): chunks over 0.02 RMS no piece carried\n")
print("| Language | Lost, s | Floor when lost (p50) | " + " | ".join(d["artifact"]["km"]["by_recording_snr"]) + " |")
print("|---|---:|---:|" + "---:|" * 4)
for code, a in d["artifact"].items():
    cells = [f"{v['lost_s_per_min']} s/min ({v['sentences']})" if v["sentences"] else "none" for v in a["by_recording_snr"].values()]
    print(f"| {code} | {a['lost_over_0.02_s']} | {a['floor_when_lost_p50']} | " + " | ".join(cells) + " |")
print()
print("Recording SNR (dB), all 100 FLEURS sentences: " + "; ".join(f"{k} p10 {v['p10']}, p50 {v['p50']}, {v['at_least_35']} at 35+" for k, v in d["recording_snr"].items()))
