# Checks each verdict file against batch-key.json: every item, letters A-C, adequacy/fluency 1-5, major bool.
#   python3 -I check_verdicts.py DATA   -> prints ok / missing / bad per batch
import json, os, sys
D = sys.argv[1]
bk = json.load(open(os.path.join(D, "batch-key.json")))
for f in sorted(os.listdir(os.path.join(D, "verdicts"))):
    b = f[:-5].split("_")[0]
    try:
        v = json.load(open(os.path.join(D, "verdicts", f)))["items"]
        want = set(bk[b]["items"])
        got = {str(x["item"]) for x in v}
        ok = got == want and len(v) == len(want) and all(
            set(x["scores"]) == set("ABC") and all(s["adequacy"] in range(1, 6) and s["fluency"] in range(1, 6) and isinstance(s["major"], bool) for s in x["scores"].values()) for x in v)
        print(f, "ok" if ok else f"BAD got {len(got)} want {len(want)}")
    except Exception as e:
        print(f, "BAD", e)
print("missing:", [b for b in bk if not os.path.exists(os.path.join(D, "verdicts", b + ".json"))])
