# Blind packets: per item the candidates shuffled under letters (seeded by item key). Domain items: the three MiLMMT
# runs plus the earlier Hy-MT2 calls as an anchor; FLORES items: the three MiLMMT runs. Domain packets 14 items,
# FLORES packets 25.   python3 -I packets.py ITEMS.json DIR HYMT.jsonl
import glob, hashlib, json, os, random, sys
ITEMS, D, HY = sys.argv[1:4]
data = json.load(open(ITEMS)); langs = data["langs"]
calls = {}
for f in glob.glob(os.path.join(D, "calls", "*.jsonl")):
    for l in open(f):
        r = json.loads(l); calls[(r["translator"], r["key"])] = r["text"]
for l in open(HY):
    r = json.loads(l); calls[("hymt", r["key"])] = r["text"]
names = sorted({t for t, _ in calls})
os.makedirs(os.path.join(D, "packets"), exist_ok=True)
key, by = {}, {}
for it in data["items"]:
    by.setdefault(("flores" if it["kind"] == "flores" else "domain", it["lang"], it["dir"]), []).append(it)
n = 0
for (kind, lang, d), its in sorted(by.items()):
    size = 25 if kind == "flores" else 14
    for p in range(0, len(its), size):
        blocks = []
        for it in its[p:p + size]:
            ik = f"{lang}|{d}|{it['id']}"
            order = [t for t in names if (t, ik) in calls and (kind == "domain" or t != "hymt")]
            random.Random(hashlib.sha256(ik.encode()).hexdigest()).shuffle(order)
            key[ik] = dict(zip("ABCDEFG", order))
            cands = "\n".join(f"{L}: {calls[(t, ik)] or '(no translation)'}" for L, t in zip("ABCDEFG", order))
            blocks.append(f"### {ik}\nSOURCE: {it['src']}\nREFERENCE: {it['ref']}\n{cands}")
        tgt = "English" if d == "x-en" else langs[lang]; src = langs[lang] if d == "x-en" else "English"
        open(os.path.join(D, "packets", f"{kind}_{lang}_{d}_{p // size}.txt"), "w").write(
            f"DIRECTION: {src} -> {tgt} (TARGET: {tgt}); {len(its[p:p + size])} items\n\n" + "\n\n".join(blocks) + "\n")
        n += 1
json.dump(key, open(os.path.join(D, "judge-key.json"), "w"), indent=0)
print(n, "packets,", len(key), "items, candidates:", names)
