# The stack's two translators, one sentence per call, no context, through server/engines as the stack runs them:
#   gemma  Gemma 4 31B 4-bit under vLLM (scripts/start-llmmt.sh), engines/llmmt.py's prompt and request
#   hymt   Hy-MT2 7B NF4 (/workspace/mt/hymt2-7b-nf4), engines/hymt.py's prompt and decoding
#   STACK=/workspace/tos python3 -I mt_stack.py ITEMS.json OUT_DIR gemma|hymt
# Appends OUT_DIR/calls/<sys>.jsonl: {"translator", "key": "lang|x-en|id" or "lang|en-x|id", "text", "s"} (resumable).
import concurrent.futures as cf, json, os, sys, time
ITEMS, OUT, SYS = sys.argv[1], sys.argv[2], sys.argv[3]
STACK = os.environ["STACK"]
sys.path.insert(0, os.path.join(STACK, "server"))
import stack_config  # noqa: E402
from engines.base import Context  # noqa: E402
GEMMA = "chat http://127.0.0.1:8101/v1 google/gemma-4-31B-it-qat-w4a16-ct"

data = json.load(open(ITEMS))
langs = sorted(data["langs"])
table, _ = stack_config.load()
for l in langs:
    table.setdefault(l, {})["llmmt"] = GEMMA
ctx = Context(device="cuda", models=stack_config.load_models()[0], table=table, tables=stack_config.tables(table),
              langs=["en", *langs], srcs=["en", *langs], options={"hymt": "/workspace/mt/hymt2-7b-nf4"})
if SYS == "hymt":
    from engines.hymt import HyMT as E
else:
    from engines.llmmt import LlmMT as E
e = E(ctx)
e.load()

os.makedirs(os.path.join(OUT, "calls"), exist_ok=True)
path = os.path.join(OUT, "calls", f"{SYS}.jsonl")
done = {json.loads(l)["key"] for l in open(path)} if os.path.exists(path) else set()
jobs = []
for it in data["items"]:
    jobs.append((f"{it['lang']}|x-en|{it['id']}", it["ref_x"], it["lang"], "en"))
    jobs.append((f"{it['lang']}|en-x|{it['id']}", it["ref_en"], "en", it["lang"]))
jobs = [j for j in jobs if j[0] not in done]
print(SYS, len(jobs), "to do", flush=True)

def one(job):
    key, text, src, tgt = job
    t = time.time()
    try:
        if SYS == "gemma":
            out = e.call(e.server_for(src, tgt), text, src, tgt)
        else:
            out = e.translate([text], src, [tgt]).get(tgt, "")
    except Exception as ex:
        print("ERR", key, ex, flush=True)
        out = ""
    return {"translator": SYS, "key": key, "text": out, "s": round(time.time() - t, 3)}

with open(path, "a") as f, cf.ThreadPoolExecutor(16 if SYS == "gemma" else 1) as ex:
    for n, r in enumerate(ex.map(one, jobs), 1):
        f.write(json.dumps(r, ensure_ascii=False) + "\n"); f.flush()
        if n % 100 == 0:
            print(n, flush=True)
print("done", SYS)
