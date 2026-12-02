# Join the two verdicts (Gemini for every flagged item, Fable for every Gemini name_only) and compute, per direction,
# the major-error rate as published and the "meaning really changed" rate (major errors that are names only removed).
# An item counts as name_only only when both judges say so; otherwise it is a meaning error.
#   python3 -I combine.py DATA OUT_DIR SET=FLAGGED.json:COUNTS.json ...
# DATA holds verdicts-gemini-*.jsonl and fable/ (map.json, batch-*.verdicts.json; any PREFIX). SET names an output set
# (into_english, out_of_english, out_of_english_heard, or e.g. heard_mai); FLAGGED.json may hold several collect.py
# sets: SET=FILE:COUNTS[:FILTER] keeps the items whose "set" field (and counts keys' "<cand>:" prefix) equals FILTER.
# Writes OUT_DIR/rates-split.json (set -> direction -> {n, major, meaning, major_rate, meaning_rate, tier_major,
# tier_meaning}), OUT_DIR/labels.json (item ids and labels only) and OUT_DIR/summary.json.
import collections, glob, json, os, sys

DATA, OUT = sys.argv[1:3]
tier = lambda m: "excellent" if m <= 0.02 else "great" if m <= 0.05 else "good" if m <= 0.10 else "fair" if m <= 0.20 else "basic"
ORDER = ["excellent", "great", "good", "fair", "basic"]

gem, gcost, gmodels = {}, 0.0, collections.Counter()
for f in sorted(glob.glob(os.path.join(DATA, "verdicts-gemini-*.jsonl"))):
    for line in open(f):
        j = json.loads(line)
        gem.update(j["verdicts"]); gcost += j["costUsd"]; gmodels[j.get("model")] += 1
fab = {}
for mf in sorted(glob.glob(os.path.join(DATA, "fable", "*map.json"))):
    mp = json.load(open(mf))
    pre = os.path.basename(mf)[:-len("map.json")]
    for vf in sorted(glob.glob(os.path.join(DATA, "fable", f"{pre}batch-*.verdicts.json"))):
        for iid, v in json.load(open(vf)).items():
            if iid in mp:
                fab[mp[iid]] = v

rates, labels, summary = {}, {}, {"judges": {"gemini": {"models": dict(gmodels), "usd": round(gcost, 4)}, "fable": "Claude Fable subagents"}}
for spec in sys.argv[3:]:
    name, rest = spec.split("=", 1)
    parts = rest.split(":", 2)
    flagged, counts = json.load(open(parts[0])), json.load(open(parts[1]))
    filt = parts[2] if len(parts) > 2 else None
    if filt:
        flagged = [x for x in flagged if x["set"] == filt]
        cand = filt.split(":", 1)[1] if filt.startswith("heard:") else None
        if cand:
            counts = {k.split(":", 1)[1]: v for k, v in counts.items() if k.startswith(cand + ":")}
        else:
            counts = {k: v for k, v in counts.items() if k.endswith("|x-en" if filt == "into" else "|en-x")}
    per = collections.defaultdict(lambda: collections.Counter())
    reasons = collections.Counter()
    agree = collections.Counter()
    for it in flagged:
        uid = it["uid"]
        g = gem.get(uid)
        if g is None:
            sys.exit(f"no Gemini verdict for {uid}")
        f = fab.get(uid)
        if g["class"] == "name_only" and f is None:
            sys.exit(f"no Fable verdict for {uid}")
        final = "name_only" if g["class"] == "name_only" and f["class"] == "name_only" else "meaning"
        if g["class"] == "name_only":
            agree["both_name_only" if final == "name_only" else "fable_meaning"] += 1
        dk = f"{it['lang']}|{it['dir']}"
        per[dk][final] += 1
        reasons[(f or g)["reason"]] += 1  # the last judge's label
        labels[uid] = {"gemini": g, "fable": f, "final": final, "translator": it["translator"]}
    out = {}
    for dk, c in sorted(counts.items()):
        n = c["graded"]
        if not n:
            continue
        major = c["major"]
        meaning = per[dk]["meaning"]
        assert per[dk]["meaning"] + per[dk]["name_only"] == major, dk
        out[dk] = {"n": n, "major": major, "name_only": per[dk]["name_only"], "meaning": meaning,
                   "major_rate": round(major / n, 4), "meaning_rate": round(meaning / n, 4),
                   "tier_major": tier(major / n), "tier_meaning": tier(meaning / n)}
    rates[name] = out
    N = sum(r["n"] for r in out.values()); M = sum(r["major"] for r in out.values()); E = sum(r["meaning"] for r in out.values())
    summary[name] = {
        "directions": len(out), "sentences": N, "flagged": M, "name_only": M - E, "meaning": E,
        "gemini_name_only": sum(agree.values()), "fable_agreed": agree["both_name_only"], "fable_said_meaning": agree["fable_meaning"],
        "pooled": {"major_rate": round(M / N, 4), "meaning_rate": round(E / N, 4), "name_only_share_of_majors": round((M - E) / M, 3) if M else None},
        "mean_of_directions": {"major_rate": round(sum(r["major_rate"] for r in out.values()) / len(out), 4),
                               "meaning_rate": round(sum(r["meaning_rate"] for r in out.values()) / len(out), 4)},
        "tiers": {k: {t: sum(1 for r in out.values() if r[k] == t) for t in ORDER} for k in ("tier_major", "tier_meaning")},
        "tier_changes": {dk: f'{r["tier_major"]} -> {r["tier_meaning"]}' for dk, r in out.items() if r["tier_major"] != r["tier_meaning"]},
        "reasons": dict(reasons.most_common()),
    }

os.makedirs(OUT, exist_ok=True)
json.dump(rates, open(os.path.join(OUT, "rates-split.json"), "w"), indent=1)
json.dump(dict(sorted(labels.items())), open(os.path.join(OUT, "labels.json"), "w"), indent=0)
json.dump(summary, open(os.path.join(OUT, "summary.json"), "w"), indent=1)
for k, v in summary.items():
    if k != "judges":
        print(k, v["directions"], "dirs", v["flagged"], "flagged", v["name_only"], "name_only", v["pooled"], len(v["tier_changes"]), "tier changes")
