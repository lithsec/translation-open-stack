# Blind judge packets for Claude Fable 5.2 subagents (the owner's judge for these rounds). Per item every candidate's
# output is shuffled under letters (seeded by the item key); the letter key goes to judge-key.json, which judges never
# see. Two packets per direction (14 items each), so a judge reads at most 14 x 7 translations.
# Candidates: this run's calls (gemma-w4, gemma-fp8, gemma-bf16, milmmt, hymt) and, as anchors, Live Translation's own
# calls on the same items (lt-gemma: Bedrock google.gemma-4-31b; lt-terra: gpt-6.1-terra), from
# Live Translation's own run on the same items. Those used the app's prompt (with its gathering line), not the stack's.
#   python3 -I packets.py ITEMS.json DATA_DIR LT_CALLS_DIR -> DATA/packets/*.txt, DATA/judge-key.json
import glob, hashlib, json, os, random, sys
ITEMS, D, LT = sys.argv[1:4]
LETTERS = "ABCDEFG"
data = json.load(open(ITEMS)); langs = data["langs"]
calls = {}
for f in glob.glob(os.path.join(D, "calls", "*.jsonl")):
    for l in open(f):
        r = json.loads(l); calls[(r["translator"], r["key"])] = r["text"]
for t in ("gemma", "terra"):
    for l in open(os.path.join(LT, f"{t}.jsonl")):
        r = json.loads(l)
        if r["key"].split("|")[0] in langs:
            calls[("lt-" + t, r["key"])] = r["text"]
names = sorted({t for t, _ in calls})
os.makedirs(os.path.join(D, "packets"), exist_ok=True)
key, by = {}, {}
for it in data["items"]:
    by.setdefault((it["lang"], it["dir"]), []).append(it)
n_packets = 0
for (lang, d), its in sorted(by.items()):
    for half in (0, 1):
        part = its[half * 14:(half + 1) * 14]
        blocks = []
        for it in part:
            ik = f"{lang}|{d}|{it['id']}"
            order = [t for t in names if (t, ik) in calls]
            random.Random(hashlib.sha256(ik.encode()).hexdigest()).shuffle(order)
            key[ik] = dict(zip(LETTERS, order))
            cands = "\n".join(f"{L}: {calls[(t, ik)] or '(no translation)'}" for L, t in zip(LETTERS, order))
            blocks.append(f"### {ik}\nSOURCE: {it['src']}\nREFERENCE: {it['ref']}\n{cands}")
        tgt = "English" if d == "x-en" else langs[lang]
        src = langs[lang] if d == "x-en" else "English"
        head = f"DIRECTION: {src} -> {tgt} (TARGET: {tgt}); {len(part)} items\n\n"
        open(os.path.join(D, "packets", f"{lang}_{d}_{half}.txt"), "w").write(head + "\n\n".join(blocks) + "\n")
        n_packets += 1
json.dump(key, open(os.path.join(D, "judge-key.json"), "w"), indent=0)
print(n_packets, "packets,", len(key), "items, candidates:", names)
