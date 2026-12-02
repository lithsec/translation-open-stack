# #108's grade.py (../../2026-12-talk-translators/code/grade.py: same rubric, model, settings and five items a request)
# for a round: ROUND names it; KEYS_FILE (a JSON list of item keys) limits it; CANDS_FILE (JSON: direction "lang|dir"
# -> translators) gives each direction's candidates, shuffled per item under letters A-E (seeded by round and item).
#   GEMINI_KEY=... ROUND=stage1 KEYS_FILE=... CANDS_FILE=... python3 -I grade100.py DATA_DIR
# Writes DATA/judge-key-ROUND.json, appends DATA/judgments-ROUND.jsonl (resumable).
import concurrent.futures as cf, hashlib, json, os, random, sys, threading, time, urllib.request, urllib.error

DATA = sys.argv[1]
JUDGE = os.environ.get("JUDGE", "gemini-flash-latest")
KEY = os.environ["GEMINI_KEY"]
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{JUDGE}:generateContent"
ROUND = os.environ["ROUND"]
KEYSET = set(json.load(open(os.environ["KEYS_FILE"])))
CANDS = json.load(open(os.environ["CANDS_FILE"]))
LETTERS = "ABCDE"
PER_CALL = 5
PRICE_IN, PRICE_OUT = 0.75, 3.75  # $/1M, the Flash standard tier (thinking billed as output)

langs = {l["code"]: l["name"] for l in json.load(open(os.environ.get("LANGS", "languages.json")))["languages"]}
items = json.load(open(os.path.join(DATA, "items.json")))
calls = {}
import glob
for line in (l for f in sorted(glob.glob(os.path.join(DATA, "calls", "*.jsonl"))) for l in open(f)):
    r = json.loads(line)
    if r["text"] or (r["translator"], r["key"]) not in calls:
        calls[(r["translator"], r["key"])] = r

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

def item_key(lang, d, i):
    return f"{lang}|{d}|{i}"

jobs, key = [], {}
by_dir = {}
for it in items:
    for d in ("x-en", "en-x"):
        by_dir.setdefault((it["lang"], d), []).append(it)
for (lang, d), its in sorted(by_dir.items()):
    its = [it for it in its if item_key(lang, d, it["id"]) in KEYSET]
    TRANSLATORS = CANDS[f"{lang}|{d}"]
    for k in range(0, len(its), PER_CALL):
        chunk = its[k:k + PER_CALL]
        blocks = []
        for n, it in enumerate(chunk, 1):
            ik = item_key(lang, d, it["id"])
            order = TRANSLATORS[:]
            random.Random(hashlib.sha256(f"{ROUND}|{ik}".encode()).hexdigest()).shuffle(order)
            key[ik] = dict(zip(LETTERS, order))
            src = it["heard"] if d == "x-en" else it["ref_en"]
            ref = it["ref_en"] if d == "x-en" else it["ref_x"]
            tgt = "English" if d == "x-en" else langs[lang]
            cands = "\n".join(f"{L}: {(calls.get((t, ik)) or {}).get('text') or '(no translation)'}" for L, t in zip(LETTERS, order))
            blocks.append(f"ITEM {n} (target language: {tgt})\nSOURCE: {src}\nREFERENCE: {ref}\n{cands}")
        jobs.append({"id": f"{lang}|{d}|{k // PER_CALL}", "n": len(order), "keys": [item_key(lang, d, it["id"]) for it in chunk], "text": "\n\n".join(blocks)})
json.dump(key, open(os.path.join(DATA, f"judge-key-{ROUND}.json"), "w"), indent=0)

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
                scores[ik] = {key[ik][L]: v for L, v in r["scores"].items() if L in key[ik]}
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
