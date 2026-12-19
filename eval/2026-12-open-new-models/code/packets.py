# Blind judge packets for Claude Fable 5.2 subagents (the owner's choice of judge for this round, 2026-12-19), with
# grade.py's rubric and blinding: per item the translators' outputs are shuffled under letters (seeded per item key);
# the letter key is written apart (judge-key.json) and the judge never sees translator names. One packet per direction
# (25 items); PLaMo has no lo, ro or ht, so those items have three letters.
#   python3 -I packets.py ITEMS.json DATA_DIR     (DATA/calls/*.jsonl) -> DATA/packets/<lang>_<dir>.txt, DATA/judge-key.json
import glob, hashlib, json, os, random, sys
ITEMS, D = sys.argv[1], sys.argv[2]
TRANSLATORS = ["gemma", "hymt", "index", "plamo"]
LETTERS = "ABCD"
data = json.load(open(ITEMS)); langs = data["langs"]
calls = {}
for f in glob.glob(os.path.join(D, "calls", "*.jsonl")):
    for l in open(f):
        r = json.loads(l); calls[(r["translator"], r["key"])] = r["text"]
os.makedirs(os.path.join(D, "packets"), exist_ok=True)
key, by_dir = {}, {}
for it in data["items"]:
    for d in ("x-en", "en-x"):
        by_dir.setdefault((it["lang"], d), []).append(it)
for (lang, d), its in sorted(by_dir.items()):
    blocks = []
    for n, it in enumerate(its, 1):
        ik = f"{lang}|{d}|{it['id']}"
        order = [t for t in TRANSLATORS if (t, ik) in calls]
        random.Random(hashlib.sha256(ik.encode()).hexdigest()).shuffle(order)
        key[ik] = {"n": n, **dict(zip(LETTERS, order))}
        src = it["ref_x"] if d == "x-en" else it["ref_en"]
        ref = it["ref_en"] if d == "x-en" else it["ref_x"]
        cands = "\n".join(f"{L}: {calls[(t, ik)] or '(no translation)'}" for L, t in zip(LETTERS, order))
        blocks.append(f"ITEM {n}\nSOURCE: {src}\nREFERENCE: {ref}\n{cands}")
    src_name, tgt_name = (langs[lang], "English") if d == "x-en" else ("English", langs[lang])
    head = f"DIRECTION: {src_name} -> {tgt_name} (target language: {tgt_name}); {len(its)} items\n\n"
    open(os.path.join(D, "packets", f"{lang}_{d}.txt"), "w").write(head + "\n\n".join(blocks) + "\n")
json.dump(key, open(os.path.join(D, "judge-key.json"), "w"), indent=0)
print(len(by_dir), "packets,", len(key), "items")
