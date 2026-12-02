# Drop rule: a sentence is dropped only if Flash (OUT/flash.jsonl) AND Fable (OUT/fable-merged.json, the verdict-NN.json
# files merged) both say mismatch. Writes EVAL/dropped.json and EVAL/checks.json (ids, counts and kinds only).
#   python3 -I merge.py OUT EVAL
import collections, glob, json, os, sys
OUT, EVAL = sys.argv[1:3]
fl = {}
for l in open(os.path.join(OUT, "flash.jsonl")):
    fl.update(json.loads(l)["verdicts"])
fb = {}
for b in sorted(glob.glob(os.path.join(OUT, "fable", "batch-*.json"))):
    keys = [p["key"] for p in json.load(open(b))["pairs"]]
    v = json.load(open(b.replace("batch-", "verdict-")))["verdicts"]
    assert set(v) == set(keys), b
    fb.update(v)
json.dump(fb, open(os.path.join(OUT, "fable-merged.json"), "w"), indent=0)
key = lambda k: (k.split("|")[0], int(k.split("|")[1]) if k.split("|")[1].isdigit() else k.split("|")[1])
drop, kinds, flagged, checked = collections.defaultdict(list), {}, collections.Counter(), collections.Counter()
for k in sorted(fl, key=key):
    l, i = k.split("|"); checked[l] += 1
    if fl[k]["mismatch"]:
        flagged[l] += 1
        if fb[k]["mismatch"]:
            drop[l].append(i); kinds.setdefault(l, {})[i] = fb[k]["kind"]
json.dump(dict(sorted(drop.items())), open(os.path.join(EVAL, "dropped.json"), "w"), indent=1)
json.dump({"note": "Per language: sentences checked, flagged by Flash, confirmed by Fable (dropped), and each dropped id with the kind of difference. Ids only; no sentence text.",
           "languages": {l: {"checked": checked[l], "flash_flagged": flagged[l], "dropped": len(drop.get(l, [])), "kinds": kinds.get(l, {})} for l in sorted(checked)}},
          open(os.path.join(EVAL, "checks.json"), "w"), indent=1)
print(sum(checked.values()), "checked,", sum(flagged.values()), "flagged,", sum(map(len, drop.values())), "dropped")
