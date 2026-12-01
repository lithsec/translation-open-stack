# The tables: per direction and arm, the judge's accuracy and critical errors, the time from a turn's first word to
# its first translated words, the word lag, pieces per turn, and the share of cuts made mid-clause.
#   python -I analyze.py WORK JUDGE.json[,JUDGE2.json] OUT_DIR
# A cut is mid-clause when, in the recogniser's final (punctuated) text, the word it ends on carries no clause
# punctuation (, ; : . ? !) and the next word doesn't start a clause (Talk's clause words for en/es/fr/de; punctuation
# alone for ko/vi/ar). Positions are by word count against the final, which may respell a word or two.
import json, os, re, statistics as st, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from turns import load, by_turn

WORK, JUDGE, OUT = sys.argv[1:4]
# One or more grading rounds (comma-separated files): a turn's grade is the rounds' mean.
rounds = [json.load(open(p))["turns"] for p in JUDGE.split(",")]
judge = {}
for k in rounds[0]:
    gs = [r[k]["grades"] for r in rounds if k in r]
    arms = set.intersection(*[set(g) for g in gs])
    judge[k] = {"grades": {a: {"accuracy": st.mean(g[a]["accuracy"] for g in gs), "critical": st.mean(g[a]["critical"] for g in gs)}
                           for a in arms if all(isinstance(g[a], dict) for g in gs)}}
CLAUSE = {
    "en": set("and but because which who that while when although so or where if since".split()),
    "es": set("y pero porque que cuando mientras aunque donde si o pues".split()),
    "fr": set("et mais parce que qui quand pendant bien où si ou car lorsque".split()),
    "de": set("und aber weil dass daß denn wenn als ob obwohl während damit sondern oder bevor nachdem sodass wo welche welcher welches falls seitdem".split()),
}
PUNCT = re.compile(r"[,;:.!?،؛؟。、，]['\"»”’)]*$")
key = lambda w: re.sub(r"[^\w]", "", w.lower())
PLAN = {"es-en": "breath", "fr-en": "breath", "en-es": "clause", "en-fr": "clause", "en-de": "room", "en-ko": "room",
        "en-vi": "room", "en-ar": "room", "vi-en": "room", "ar-en": "room", "de-en": "sentence", "ko-en": "sentence"}
TODAY = {"es-en": "boundary", "fr-en": "boundary"}


def pct(xs, q):
    if not xs:
        return None
    s = sorted(xs)
    return round(s[min(len(s) - 1, int(q * (len(s) - 1) + 0.5))] / 1000, 2)


def mid_clause(rep, src):
    """(cuts, mid-clause cuts) over the stream's cut sentences."""
    cuts = mid = 0
    chains = {}
    for u in rep["units"]:
        chains.setdefault(u["chain"], []).append(u)
    finals = {s["chain"]: s["text"] for s in rep["sentences"]}
    for ch, us in chains.items():
        if len(us) < 2 or ch not in finals:
            continue
        fw = finals[ch].split()
        n = 0
        for u in us[:-1]:
            n += len(u["source"].split())
            if n < 1 or n >= len(fw):
                continue
            cuts += 1
            here, nxt = fw[n - 1], fw[n]
            if not PUNCT.search(here) and key(nxt) not in CLAUSE.get(src, set()):
                mid += 1
    return cuts, mid


rows = {}
for conv, src, tgt, turns, arms in load(WORK):
    d = f"{src}-{tgt}"
    for arm, rep in arms.items():
        r = rows.setdefault((d, arm), {"acc": [], "crit": 0, "first": [], "words": [], "pieces": [], "cuts": 0, "mid": 0, "turns": 0, "failed": 0,
                                       "tokens": {"bedrock": [0, 0], "foundry": [0, 0]}})
        groups = by_turn(turns, rep["units"])
        for i, t in enumerate(turns):
            g = judge.get(f"{conv}|{src}|{t['turn']}", {}).get("grades", {}).get(arm)
            if isinstance(g, dict):
                r["acc"].append(g["accuracy"])
                r.setdefault("byTurn", {})[f"{conv}|{t['turn']}"] = g["accuracy"]
                r["crit"] += g["critical"]
            us = [u for u in groups[i] if (u.get("text") or "").strip()]
            r["turns"] += 1
            r["pieces"].append(len([u for u in groups[i] if u["source"].strip()]))
            if us:
                r["first"].append(min(u["textAt"] for u in us) - t["sentences"][0]["start"] * 1000)
        for u in rep["units"]:
            r["failed"] += 1 if u.get("error") else 0
            if (u.get("text") or "").strip():
                r["words"] += [u["textAt"] - e for e in u["ends"]]
        c, m = mid_clause(rep, src)
        r["cuts"] += c
        r["mid"] += m
        for h in ("bedrock", "foundry"):
            r["tokens"][h][0] += rep["usage"][h]["in"]
            r["tokens"][h][1] += rep["usage"][h]["out"]

table = {}
for (d, arm), r in sorted(rows.items()):
    table.setdefault(d, {})[arm] = {
        "turns": r["turns"], "graded": len(r["acc"]),
        "accuracy": round(st.mean(r["acc"]), 1) if r["acc"] else None,
        "critical": round(r["crit"], 1),
        "firstWordsP50S": pct(r["first"], 0.5), "firstWordsP90S": pct(r["first"], 0.9),
        "wordLagP50S": pct(r["words"], 0.5), "wordLagP90S": pct(r["words"], 0.9),
        "piecesPerTurn": round(st.mean(r["pieces"]), 2) if r["pieces"] else None,
        "cuts": r["cuts"], "midClauseShare": round(r["mid"] / r["cuts"], 3) if r["cuts"] else None,
        "failedUnits": r["failed"], "tokens": r["tokens"],
    }
import random


def paired(d, a, b):
    """Accuracy of arm a minus arm b over the turns both have, with a 95% paired bootstrap interval."""
    ra, rb = rows.get((d, a), {}).get("byTurn", {}), rows.get((d, b), {}).get("byTurn", {})
    ks = sorted(set(ra) & set(rb))
    if not ks:
        return None
    diffs = [ra[k] - rb[k] for k in ks]
    rng = random.Random(f"{d}{a}{b}")
    boots = sorted(st.mean(rng.choice(diffs) for _ in diffs) for _ in range(2000))
    return {"diff": round(st.mean(diffs), 1), "lo": round(boots[49], 1), "hi": round(boots[1949], 1), "turns": len(ks)}


for d in table:
    today = TODAY.get(d, "sentence")
    table[d]["vs"] = {arm: paired(d, arm, today) for arm in table[d] if arm not in ("vs", today)}
os.makedirs(OUT, exist_ok=True)
json.dump({"plan": PLAN, "today": TODAY, "directions": table}, open(os.path.join(OUT, "results.json"), "w"), indent=1)

NAME = {"sentence": "whole sentences", "boundary": "today's cutter (6 s)", "breath": "breath groups", "clause": "pieces (2 s)", "room": "room rule (6 s, dry 2 s)"}
lines = ["| direction | arm | accuracy | vs today (95% CI) | critical | first words p50 / p90 s | word lag p50 / p90 s | pieces / turn | mid-clause cuts |", "|---|---|---|---|---|---|---|---|---|"]
for d in sorted(table, key=lambda k: (k.split("-")[0] != "en", k)):
    for arm in ["sentence", "boundary", "breath", "clause", "room"]:
        if arm not in table[d] or arm == "vs":
            continue
        x = table[d][arm]
        tag = (" **plan**" if PLAN.get(d) == arm and arm != "sentence" else "") + (" (today)" if TODAY.get(d, "sentence") == arm else "")
        mc = "-" if x["midClauseShare"] is None else f"{100 * x['midClauseShare']:.0f}% of {x['cuts']}"
        v = table[d]["vs"].get(arm)
        vs = "" if not v else f"{v['diff']:+.1f} ({v['lo']:+.1f} to {v['hi']:+.1f})"
        lines.append(f"| {d} | {NAME[arm]}{tag} | {x['accuracy']} | {vs} | {x['critical']} | {x['firstWordsP50S']} / {x['firstWordsP90S']} | {x['wordLagP50S']} / {x['wordLagP90S']} | {x['piecesPerTurn']} | {mc} |")
open(os.path.join(OUT, "results.md"), "w").write("\n".join(lines) + "\n")
print("\n".join(lines))
