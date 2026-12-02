# Answer-key check, text only: does the English key (ref_en) say the same thing as the original-language text (ref_x)?
# The judge sees ONLY those two texts per sentence: never a translation, never recognised text.
# Every distinct (lang, id) in both evals' items.json. Ten sentences a request, three requests in flight.
#   GEMINI_KEY=... python3 -I keycheck.py OUT_DIR ITEMS_100 PICKS_100 ITEMS_EXTRA PICKS_EXTRA
# Writes OUT_DIR/flash.jsonl (resumable): one line per request, {"job", "verdicts": {"lang|id": {mismatch, what}}, ...}.
import concurrent.futures as cf, json, os, sys, threading, time, urllib.error, urllib.request

OUT, I100, P100, IEX, PEX = sys.argv[1:6]
JUDGE = os.environ.get("JUDGE", "gemini-flash-latest")
KEY = os.environ["GEMINI_KEY"]
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{JUDGE}:generateContent"
PER_CALL = 10
PRICE_IN, PRICE_OUT = 0.75, 3.75  # $/1M, as grade100.py (thinking billed as output)

names = {l: p["name"] for l, p in json.load(open(P100)).items()}
names.update({l: p["name"] for l, p in json.load(open(PEX)).items()})
sents = {}
for it in json.load(open(I100)) + json.load(open(IEX)):
    sents.setdefault((it["lang"], it["id"]), it)

RUBRIC = """You check a translation dataset's answer key. For each item you get an ORIGINAL sentence (in the named
language) and the ENGLISH sentence the dataset gives as its meaning. Decide only: does the ENGLISH say the same thing
as the ORIGINAL?

mismatch = true only for a difference in content: a fact, name, number, date, quantity, negation, event or claim that
one has and the other lacks, or that the two state differently (including a different or opposite claim).
mismatch = false for differences in wording, style, word order, punctuation, capitalisation, spelling or
transliteration of names, units written differently, and minor paraphrase that keeps the meaning. Also false when the
ORIGINAL is a faithful spoken transcript with small disfluencies or casing/punctuation removed.

"what": when mismatch is true, a short reason (at most 15 words) in your own words, naming the kind of difference
(e.g. "English adds an event the original lacks", "negation reversed", "different year"). Do NOT quote either
sentence. When mismatch is false, "what" is "".

Answer JSON only: {"items": [{"item": <n>, "mismatch": bool, "what": string}, ...]} with one entry per item."""

keys = sorted(sents)
jobs = []
for k in range(0, len(keys), PER_CALL):
    chunk = keys[k:k + PER_CALL]
    blocks = [f"ITEM {n} (language: {names[l]})\nORIGINAL: {sents[(l, i)]['ref_x']}\nENGLISH: {sents[(l, i)]['ref_en']}"
              for n, (l, i) in enumerate(chunk, 1)]
    jobs.append({"id": str(k // PER_CALL), "keys": [f"{l}|{i}" for l, i in chunk], "text": "\n\n".join(blocks)})

out_path = os.path.join(OUT, "flash.jsonl")
done = set()
if os.path.exists(out_path):
    done = {json.loads(l)["job"] for l in open(out_path)}
lock, spent = threading.Lock(), [0.0]

def call(job):
    body = {"systemInstruction": {"parts": [{"text": RUBRIC}]}, "contents": [{"role": "user", "parts": [{"text": job["text"]}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json", "thinkingConfig": {"thinkingLevel": "low"}}}
    for attempt in range(6):
        req = urllib.request.Request(URL, json.dumps(body).encode(), {"x-goog-api-key": KEY, "content-type": "application/json"})
        try:
            j = json.load(urllib.request.urlopen(req, timeout=120))
            txt = "".join(p.get("text", "") for p in j["candidates"][0]["content"]["parts"] if not p.get("thought"))
            res = json.loads(txt)["items"]
            u = j.get("usageMetadata", {})
            cost = (u.get("promptTokenCount", 0) * PRICE_IN + (u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0)) * PRICE_OUT) / 1e6
            v = {job["keys"][int(r["item"]) - 1]: {"mismatch": bool(r["mismatch"]), "what": r.get("what", "")} for r in res}
            if set(v) != set(job["keys"]):
                raise ValueError("incomplete")
            return {"job": job["id"], "verdicts": v, "model": j.get("modelVersion"), "costUsd": cost}
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 503, 504):
                raise
        except (ValueError, KeyError, IndexError, TypeError, json.JSONDecodeError, TimeoutError, urllib.error.URLError):
            pass
        time.sleep(2 * 2 ** attempt)
    return {"job": job["id"], "error": True}

todo = [j for j in jobs if j["id"] not in done]
print(len(keys), "sentences,", len(jobs), "requests,", len(todo), "to do", flush=True)
with cf.ThreadPoolExecutor(3) as ex, open(out_path, "a") as f:
    for n, r in enumerate(ex.map(call, todo), 1):
        if r.get("error"):
            print("FAILED", r["job"], flush=True); continue
        with lock:
            f.write(json.dumps(r) + "\n"); f.flush(); spent[0] += r["costUsd"]
        if n % 50 == 0:
            print(n, "done, ~$%.2f" % spent[0], flush=True)
print("spent ~$%.2f" % spent[0])
