# The first N FLEURS test sentences (CC BY 4.0) in each language's tarball: wav 16 kHz mono + transcript. Streams the
# tarball and stops once it has N, so only a slice is downloaded. Tar order isn't sorted by speaker or text.
#   python3 -I fetch.py languages.json OUT N
import concurrent.futures as cf, csv, io, json, os, sys, tarfile, urllib.request
LANGS, OUT, N = sys.argv[1], sys.argv[2], int(sys.argv[3])
HF = "https://huggingface.co/datasets/google/fleurs/resolve/main/data"

def one(cfg):
    d = os.path.join(OUT, cfg)
    if os.path.exists(os.path.join(d, "set.json")): return cfg, "cached"
    rows = {}
    tsv = urllib.request.urlopen(f"{HF}/{cfg}/test.tsv", timeout=120).read().decode()
    for r in csv.reader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        rows[r[1]] = {"id": r[0], "raw": r[2], "norm": r[3], "gender": r[6] if len(r) > 6 else None}
    got, seen = [], set()
    with urllib.request.urlopen(f"{HF}/{cfg}/audio/test.tar.gz", timeout=900) as resp, tarfile.open(fileobj=resp, mode="r|gz") as tf:
        for m in tf:
            name = os.path.basename(m.name)
            if not m.isfile() or name not in rows: continue
            if rows[name]["id"] in seen: continue  # one recording per sentence
            seen.add(rows[name]["id"])
            os.makedirs(d, exist_ok=True)
            open(os.path.join(d, name), "wb").write(tf.extractfile(m).read())
            got.append({"file": name, **rows[name]})
            if len(got) >= N: break
    json.dump(got, open(os.path.join(d, "set.json"), "w"), ensure_ascii=False, indent=1)
    return cfg, len(got)

cfgs = [l["fleurs"] for l in json.load(open(LANGS))["languages"]]
with cf.ThreadPoolExecutor(3) as ex:
    for f in cf.as_completed([ex.submit(one, c) for c in cfgs]):
        try: print(*f.result(), flush=True)
        except Exception as e: print("ERR", e, flush=True)
