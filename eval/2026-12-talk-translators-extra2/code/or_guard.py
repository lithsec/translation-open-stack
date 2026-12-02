# OpenRouter batches with a balance guard (owner, 2026-12-01: production shares the account; keep $8 for it).
# Splits KEYS into batches; before each, reads the account balance (GET /api/v1/credits: total_credits - total_usage)
# and stops ("PAUSED") when balance - the batch's estimated cost would fall under FLOOR. Each batch is the usual three
# single-flight shards (work/lane.sh). Never prints the key.
#   OPENROUTER_KEY=... python3 -I or_guard.py DATA_DIR TRANSLATOR KEYS_FILE USD_PER_CALL [BATCH=600] [FLOOR=8]
import json, os, subprocess, sys, urllib.request
DATA, T, KEYS, PER = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
BATCH = int(sys.argv[5]) if len(sys.argv) > 5 else 600
FLOOR = float(sys.argv[6]) if len(sys.argv) > 6 else 8.0

def balance():
    req = urllib.request.Request("https://openrouter.ai/api/v1/credits", headers={"authorization": f"Bearer {os.environ['OPENROUTER_KEY']}"})
    d = json.load(urllib.request.urlopen(req, timeout=30))["data"]
    return d["total_credits"] - d["total_usage"]

def done():
    out = set()
    for f in os.listdir(os.path.join(DATA, "calls")):
        if f.startswith(f"{T}-"):
            for line in open(os.path.join(DATA, "calls", f)):
                r = json.loads(line)
                if r["text"]:
                    out.add(r["key"])
    return out

keys = [k for k in json.load(open(KEYS)) if k not in done()]
print(f"{T}: {len(keys)} to run", flush=True)
for i in range(0, len(keys), BATCH):
    batch = keys[i:i + BATCH]
    b = balance()
    need = len(batch) * PER
    print(f"{T}: batch {i // BATCH + 1}, {len(batch)} calls, ~${need:.2f}; balance ${b:.2f}", flush=True)
    if b - need < FLOOR:
        print(f"PAUSED {T}: balance ${b:.2f} - ~${need:.2f} would fall under ${FLOOR:.2f}; {len(keys) - i} calls left", flush=True)
        sys.exit(3)
    path = os.path.join(DATA, "keys", f"batch-{T}.json")
    json.dump(batch, open(path, "w"))
    subprocess.run(["bash", "work/lane.sh", T, path], cwd=DATA, check=True)
print(f"{T}: all batches done; balance ${balance():.2f}", flush=True)
