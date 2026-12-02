# Write every Flash-flagged sentence pair (original-language text and English key only; no translation, no recognised
# text) into batch files of about 40 for the second opinion, off-repo.
#   python3 -I fable_batches.py OUT_DIR ITEMS_100 PICKS_100 ITEMS_EXTRA PICKS_EXTRA
import json, os, sys
OUT, I100, P100, IEX, PEX = sys.argv[1:6]
names = {l: p["name"] for l, p in json.load(open(P100)).items()}
names.update({l: p["name"] for l, p in json.load(open(PEX)).items()})
sents = {}
for it in json.load(open(I100)) + json.load(open(IEX)):
    sents.setdefault(f"{it['lang']}|{it['id']}", it)
flags = []
for line in open(os.path.join(OUT, "flash.jsonl")):
    for k, v in json.loads(line)["verdicts"].items():
        if v["mismatch"]:
            flags.append(k)
flags.sort()
os.makedirs(os.path.join(OUT, "fable"), exist_ok=True)
N = 40
batches = [flags[i:i + N] for i in range(0, len(flags), N)]
for b, keys in enumerate(batches):
    pairs = [{"key": k, "language": names[k.split("|")[0]], "original": sents[k]["ref_x"], "english": sents[k]["ref_en"]} for k in keys]
    json.dump({"pairs": pairs}, open(os.path.join(OUT, "fable", f"batch-{b:02d}.json"), "w"), ensure_ascii=False, indent=1)
print(len(flags), "flagged,", len(batches), "batches")
