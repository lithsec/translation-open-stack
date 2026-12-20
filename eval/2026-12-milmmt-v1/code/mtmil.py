# The stack's own MiLMMT request (server/engines/llmmt.py, style "milmmt") for every item. 16 in flight.
#   python3 -I mtmil.py ITEMS.json OUT_DIR NAME URL MODEL
import concurrent.futures as cf, json, os, sys, time, urllib.request
ITEMS, OUT, NAME, URL, MODEL = sys.argv[1:6]
sys.path.insert(0, "/workspace/tos/server")
from engines import llmmt  # noqa: E402
data = json.load(open(ITEMS))
os.makedirs(os.path.join(OUT, "calls"), exist_ok=True)
path = os.path.join(OUT, "calls", f"{NAME}.jsonl")
done = {json.loads(l)["key"] for l in open(path)} if os.path.exists(path) else set()
jobs = []
for it in data["items"]:
    src, tgt = (it["lang"], "en") if it["dir"] == "x-en" else ("en", it["lang"])
    key = f"{it['lang']}|{it['dir']}|{it['id']}"
    if key not in done:
        jobs.append((key, it["src"], src, tgt))
print(NAME, len(jobs), "to do", flush=True)
shown = False

def one(job):
    global shown
    key, text, src, tgt = job
    t = time.time()
    try:
        p, body = llmmt.request("milmmt", MODEL, text, src, tgt)
        if not shown:
            shown = True
            print("first request", repr(body["prompt"][:160]), flush=True)
        req = urllib.request.Request(URL.rstrip("/") + p, data=json.dumps(body).encode(), headers={"content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            out = llmmt.answer("milmmt", json.loads(r.read()))
    except Exception as ex:
        print("ERR", key, ex, flush=True)
        out = ""
    return {"translator": NAME, "key": key, "text": out, "s": round(time.time() - t, 3)}

with open(path, "a") as f, cf.ThreadPoolExecutor(16) as ex:
    for r in ex.map(one, jobs):
        f.write(json.dumps(r, ensure_ascii=False) + "\n"); f.flush()
print("done", NAME, flush=True)
