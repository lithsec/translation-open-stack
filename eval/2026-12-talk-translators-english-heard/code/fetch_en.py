# FLEURS English (en_us, CC BY 4.0) recordings of the sentence ids #113 used (../2026-12-talk-translators-100/items.json),
# one recording per id: the first in the tarball's order (as ../2026-12-hearing-all-languages/code/fetch.py picks).
# 350 of the 449 ids are in en_us test, 99 in train. Streams test then train and stops once every id is found.
#   python3 -I fetch_en.py ITEMS_JSON OUT_DIR
# Writes OUT_DIR/<file>.wav and OUT_DIR/set.json ([{id, file, raw, norm, split, gender}]).
import csv, io, json, os, sys, tarfile, urllib.request
ITEMS, OUT = sys.argv[1], sys.argv[2]
HF = "https://huggingface.co/datasets/google/fleurs/resolve/main/data/en_us"
need = {str(i) for v in json.load(open(ITEMS)).values() for i in v["ids"]}
os.makedirs(OUT, exist_ok=True)
got = {}
for split in ("test", "train"):
    rows = {}
    tsv = urllib.request.urlopen(f"{HF}/{split}.tsv", timeout=120).read().decode()
    for r in csv.reader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        if r[0] in need and r[0] not in got:
            rows[r[1]] = {"id": r[0], "raw": r[2], "norm": r[3], "gender": r[6] if len(r) > 6 else None, "split": split}
    want = {v["id"] for v in rows.values()}
    if not want:
        continue
    with urllib.request.urlopen(f"{HF}/audio/{split}.tar.gz", timeout=1800) as resp, tarfile.open(fileobj=resp, mode="r|gz") as tf:
        for m in tf:
            name = os.path.basename(m.name)
            if not m.isfile() or name not in rows or rows[name]["id"] in got:
                continue
            open(os.path.join(OUT, name), "wb").write(tf.extractfile(m).read())
            got[rows[name]["id"]] = {"file": name, **rows[name]}
            if want <= set(got):
                break
    print(split, len([g for g in got.values() if g["split"] == split]), "of", len(want), flush=True)
json.dump(sorted(got.values(), key=lambda g: int(g["id"])), open(os.path.join(OUT, "set.json"), "w"), ensure_ascii=False, indent=1)
print(len(got), "of", len(need), "ids; missing:", sorted(need - set(got))[:20])
