# One translator over every item, one sentence per call, no earlier context, 16 calls in flight (as a room's many
# sentences would be). Prompts are the stack's own (server/engines/llmmt.py request() / answer(); engines/hymt.py).
#   python3 -I mt.py ITEMS.json OUT_DIR NAME STYLE URL MODEL     a vLLM server: STYLE chat (Gemma) or milmmt
#   python3 -I mt.py ITEMS.json OUT_DIR hymt                      Hy-MT2 7B NF4 through engines/hymt.py
# Appends OUT_DIR/calls/NAME.jsonl: {"translator", "key": "lang|dir|id", "text", "s"} (resumable).
import concurrent.futures as cf, json, os, sys, time, urllib.request
ITEMS, OUT, NAME = sys.argv[1:4]
STACK = os.environ.get("STACK", "/workspace/tos")
sys.path.insert(0, os.path.join(STACK, "server"))
from engines import llmmt  # noqa: E402

data = json.load(open(ITEMS))
os.makedirs(os.path.join(OUT, "calls"), exist_ok=True)
path = os.path.join(OUT, "calls", f"{NAME}.jsonl")
done = {json.loads(l)["key"] for l in open(path)} if os.path.exists(path) else set()
jobs = []
for it in data["items"]:
    src, tgt = (it["lang"], "en") if it["dir"] == "x-en" else ("en", it["lang"])
    if NAME == "milmmt" and it["lang"] != "lo":
        continue   # the stack sends only Lao to MiLMMT
    if NAME == "hymt" and it["lang"] == "lo":
        continue   # Hy-MT2 has no Lao
    key = f"{it['lang']}|{it['dir']}|{it['id']}"
    if key not in done:
        jobs.append((key, it["src"], src, tgt))
print(NAME, len(jobs), "to do", flush=True)

if NAME == "hymt":
    import stack_config  # noqa: E402
    from engines.base import Context  # noqa: E402
    from engines.hymt import HyMT  # noqa: E402
    table, _ = stack_config.load()
    ctx = Context(device="cuda", models=stack_config.load_models()[0], table=table, tables=stack_config.tables(table),
                  langs=["en", "lo", "km"], srcs=["en", "lo", "km"], options={"hymt": "/workspace/mt/hymt2-7b-nf4"})
    eng = HyMT(ctx); eng.load()
else:
    STYLE, URL, MODEL = sys.argv[4:7]

def one(job):
    key, text, src, tgt = job
    t = time.time()
    try:
        if NAME == "hymt":
            out = eng.translate([text], src, [tgt]).get(tgt, "")
        else:
            p, body = llmmt.request(STYLE, MODEL, text, src, tgt)
            body["max_tokens"] = 1200   # conference paragraphs run longer than a spoken sentence
            req = urllib.request.Request(URL.rstrip("/") + p, data=json.dumps(body).encode(),
                                         headers={"content-type": "application/json"})
            with urllib.request.urlopen(req, timeout=300) as r:
                out = llmmt.answer(STYLE, json.loads(r.read()))
    except Exception as ex:
        print("ERR", key, ex, flush=True)
        out = ""
    return {"translator": NAME, "key": key, "text": out, "s": round(time.time() - t, 3)}

with open(path, "a") as f, cf.ThreadPoolExecutor(1 if NAME == "hymt" else 16) as ex:
    for r in ex.map(one, jobs):
        f.write(json.dumps(r, ensure_ascii=False) + "\n"); f.flush()
print("done", NAME, flush=True)
