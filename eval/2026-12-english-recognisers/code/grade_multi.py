# Several hearings of the same English, side by side, for each en→x item: #115's grade_heard.py (PR #115, itself #113's
# grade100.py: #108's rubric verbatim, gemini-flash-latest, temperature 0, thinking low, JSON, five items a request,
# three requests at a time) with more than two candidates. Per item the judge sees SOURCE = the FLEURS English text (what
# was really said), REFERENCE = the FLEURS text in the target language, and one candidate per CANDS under letters
# shuffled per item (seeded by round and item): the translator Talk answers with first today (routing-now.json
# sonioxOff.first) translating the clean FLEURS English (#113's calls, DATA_113), what Azure heard (#115's calls,
# DATA_115) and what each other recogniser heard (this eval's calls, WORK/<recogniser>). All are scored in the same
# request, so the paired differences are not judge drift between runs.
#   GEMINI_KEY=... ROUTING=routing-now.json LANGS=languages.json CANDS=clean,azure,mai,sonioxhint \
#     python3 -I grade_multi.py DATA_113 DATA_115 WORK
# Writes WORK/judge-key-multi.json, appends WORK/judgments-multi.jsonl (resumable).
import concurrent.futures as cf, glob, hashlib, json, os, random, sys, threading, time, urllib.request, urllib.error

D113, D115, WORK = sys.argv[1:4]
DATA = WORK
JUDGE = os.environ.get("JUDGE", "gemini-flash-latest")
KEY = os.environ["GEMINI_KEY"]
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{JUDGE}:generateContent"
ROUND = "multi"
CANDS = os.environ["CANDS"].split(",")
ROUTING = json.load(open(os.environ["ROUTING"]))
LETTERS = "ABCDEFGH"[:len(CANDS)]
PER_CALL = 5
PRICE_IN, PRICE_OUT = 0.75, 3.75  # $/1M, the Flash standard tier (thinking billed as output)

langs = {l["code"]: l["name"] for l in json.load(open(os.environ["LANGS"]))["languages"]}
items = json.load(open(os.path.join(D115, "items.json")))

def load_calls(d):  # grade100.py's loader: shards in name order, a non-empty text wins over an empty one
    calls = {}
    for line in (l for f in sorted(glob.glob(os.path.join(d, "calls", "*.jsonl"))) for l in open(f)):
        r = json.loads(line)
        if r["text"] or (r["translator"], r["key"]) not in calls:
            calls[(r["translator"], r["key"])] = r
    return calls
CALLS = {c: load_calls(D113 if c == "clean" else D115 if c == "azure" else os.path.join(WORK, c)) for c in CANDS}

RUBRIC = """You are grading translations against a human reference translation. For each item you get the text the
translator was given (SOURCE; when it was speech recognition it may contain recognition errors), the REFERENCE
(what was really meant, a professional translation into the target language) and several candidate translations
under letters. Judge each candidate on its own against the REFERENCE's meaning; the candidates' order means nothing.

- adequacy (1-5): how much of the REFERENCE's meaning the candidate carries. 5 = all of it (wording may differ);
  4 = a small nuance lost or slightly off; 3 = a secondary part lost or wrong, the main point kept; 2 = a main part
  lost or wrong; 1 = little or nothing of the meaning, empty, or not in the target language.
- fluency (1-5): how natural and grammatical the candidate is in the target language, whatever its meaning.
- major (true/false): a major error: meaning changed (a wrong fact, number, name or negation), a substantive omission,
  added content the reference does not have (hallucination), the wrong language or script, or no translation.

Do not reward a candidate for matching the SOURCE's recognition errors: the REFERENCE is the truth. Answer JSON only:
{"items": [{"item": <n>, "scores": {"A": {"adequacy": n, "fluency": n, "major": bool}, ...}}, ...]}"""

jobs, key, by_dir = [], {}, {}
for it in items:
    by_dir.setdefault(it["lang"], []).append(it)
for lang, its in sorted(by_dir.items()):
    t = ROUTING[lang]["sonioxOff"]["first"]
    for k in range(0, len(its), PER_CALL):
        chunk = its[k:k + PER_CALL]
        blocks = []
        for n, it in enumerate(chunk, 1):
            ik = f"{lang}|en-x|{it['id']}"
            order = list(CANDS)
            random.Random(hashlib.sha256(f"{ROUND}|{ik}".encode()).hexdigest()).shuffle(order)
            key[ik] = dict(zip(LETTERS, order))
            key[ik]["translator"] = t
            cands = "\n".join(f"{L}: {(CALLS[c].get((t, ik)) or {}).get('text') or '(no translation)'}" for L, c in zip(LETTERS, order))
            blocks.append(f"ITEM {n} (target language: {langs[lang]})\nSOURCE: {it['ref_en']}\nREFERENCE: {it['ref_x']}\n{cands}")
        jobs.append({"id": f"{lang}|en-x|{k // PER_CALL}", "n": len(CANDS), "keys": [f"{lang}|en-x|{it['id']}" for it in chunk], "text": "\n\n".join(blocks)})
json.dump(key, open(os.path.join(DATA, f"judge-key-{ROUND}.json"), "w"), indent=0)
if os.environ.get("DRY"):
    print(len(jobs), "jobs"); print(jobs[0]["text"][:0]); sys.exit()

out_path = os.path.join(DATA, f"judgments-{ROUND}.jsonl")
done = set()
if os.path.exists(out_path):
    for line in open(out_path):
        done.add(json.loads(line)["job"])
lock = threading.Lock()
spent = [0.0]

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
            scores = {}
            for r in res:
                ik = job["keys"][int(r["item"]) - 1]
                scores[ik] = {key[ik][L]: v for L, v in r["scores"].items() if L in LETTERS and L in key[ik]}
            if set(scores) != set(job["keys"]) or any(len(v) != job["n"] for v in scores.values()):
                raise ValueError("incomplete")
            return {"job": job["id"], "scores": scores, "model": j.get("modelVersion"), "costUsd": cost}
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 503, 504):
                raise
        except (ValueError, KeyError, IndexError, json.JSONDecodeError, TimeoutError, urllib.error.URLError):
            pass
        time.sleep(2 * 2 ** attempt)
    return {"job": job["id"], "error": True}

todo = [j for j in jobs if j["id"] not in done]
print(len(jobs), "jobs,", len(todo), "to do", flush=True)
with cf.ThreadPoolExecutor(3) as ex, open(out_path, "a") as f:
    for n, r in enumerate(ex.map(call, todo), 1):
        if r.get("error"):
            print("FAILED", r["job"], flush=True)
            continue
        with lock:
            f.write(json.dumps(r) + "\n"); f.flush()
            spent[0] += r["costUsd"]
        if n % 50 == 0:
            print(n, "graded, ~$%.2f" % spent[0], flush=True)
print("judge spent ~$%.2f" % spent[0])
