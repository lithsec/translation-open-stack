# eval/2026-12-major-error-split (PR #116) code/classify.py, unchanged but for NAMES (this eval's items.json).
# Second, text-only judgment of every major-flagged translation (collect.py's FLAGGED.json): was the major error ONLY a
# proper name (name_only), or did the meaning really change (meaning)? gemini-flash-latest, temperature 0, thinking low,
# JSON, ITEMS_PER_CALL items a request (grouped by direction), three requests at a time, resumable.
#   GEMINI_KEY=... python3 -I classify.py FLAGGED.json VERDICTS.jsonl
# VERDICTS.jsonl: one line a request, {"job", "verdicts": {uid: {"class", "reason"}}, "model", "costUsd"}. Reasons are
# labels from a fixed list (REASONS), never sentence text.
import concurrent.futures as cf, hashlib, json, os, sys, time, urllib.error, urllib.request

FLAGGED, OUT = sys.argv[1:3]
JUDGE = os.environ.get("JUDGE", "gemini-flash-latest")
KEY = os.environ["GEMINI_KEY"]
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{JUDGE}:generateContent"
PER_CALL = int(os.environ.get("ITEMS_PER_CALL", "10"))
PRICE_IN, PRICE_OUT = 0.75, 3.75  # $/1M, the Flash standard tier (thinking billed as output), as #113's grader
HERE = os.path.dirname(os.path.abspath(__file__))
NAMES = {}
for p in ("../items.json",):  # this eval's languages (eval/2026-12-talk-translators-extra2)
    NAMES.update({k: v["name"] for k, v in json.load(open(os.path.join(HERE, p))).items()})

NAME_REASONS = ["name_misspelled", "name_misheard", "name_transliterated_differently", "name_translated_or_replaced",
                "name_dropped_or_garbled"]
MEANING_REASONS = ["name_plus_other_error", "wrong_fact_or_claim", "wrong_number_or_date", "negation_or_polarity",
                   "wrong_event_or_action", "wrong_entity_role", "omission", "addition", "wrong_language",
                   "garbled_or_untranslated", "no_translation", "other_meaning_change"]
REASONS = NAME_REASONS + MEANING_REASONS

RUBRIC = f"""A translation judge flagged each candidate translation below as having a MAJOR error. Your job is only
to say what KIND of major error it is, for a report on how much of the error rate a listener in a real conversation
would actually suffer. The test sentences are encyclopedia-style and full of rare proper names.

Per item you get: SOURCE (the text the translator was given; when it came from speech recognition it may itself
contain recognition errors), REFERENCE (a professional translation: the correct meaning), sometimes REFERENCE ENGLISH
(what was really said), and CANDIDATE (the flagged translation).

Compare CANDIDATE with REFERENCE (the correct meaning, whatever SOURCE said) and classify:
- "name_only": the ONLY problem is one or more PROPER NAMES (a person, place, organisation, product, work, event,
  ship, species or brand name): misspelled, misheard, transliterated differently, translated or replaced by another
  name, or garbled. Everything else in the sentence's meaning is intact: same facts, numbers, dates, negation,
  events, claims, nothing left out, nothing added, the right language. Wording, style and minor grammar differences
  that do not change meaning do not count against name_only.
- "meaning": the meaning really changed in any other way: a wrong fact, number, date, negation, event, action or
  claim; something left out or added; the wrong language; untranslated or garbled text; a common noun or term (not a
  proper name) rendered wrongly so the sense changes; or a name error TOGETHER WITH any other such error.
When unsure, answer "meaning".

Give a reason label. For name_only one of: {", ".join(NAME_REASONS)}. For meaning one of: {", ".join(MEANING_REASONS)}
(name_plus_other_error when a name is wrong and something else too). Never quote the texts.
Answer JSON only: {{"items": [{{"item": <n>, "class": "name_only" | "meaning", "reason": "<label>"}}, ...]}}"""

items = json.load(open(FLAGGED))
by_dir = {}
for it in items:
    by_dir.setdefault((it["set"], it["lang"], it["dir"]), []).append(it)
jobs = []
for (set_, lang, d), its in sorted(by_dir.items()):
    for k in range(0, len(its), PER_CALL):
        chunk = its[k:k + PER_CALL]
        tgt = "English" if d == "x-en" else NAMES[lang]
        blocks = []
        for n, it in enumerate(chunk, 1):
            b = f"ITEM {n} (target language: {tgt})\nSOURCE: {it['source']}\nREFERENCE: {it['reference']}\n"
            if it.get("reference_en") and it["reference_en"] != it["source"]:
                b += f"REFERENCE ENGLISH: {it['reference_en']}\n"
            blocks.append(b + f"CANDIDATE: {it['candidate']}")
        uids = [it["uid"] for it in chunk]
        jobs.append({"id": hashlib.sha256("\n".join(uids).encode()).hexdigest()[:16], "uids": uids, "text": "\n\n".join(blocks)})

done = set()
if os.path.exists(OUT):
    for line in open(OUT):
        done.add(json.loads(line)["job"])

def call(job):
    body = {"systemInstruction": {"parts": [{"text": RUBRIC}]}, "contents": [{"role": "user", "parts": [{"text": job["text"]}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json", "thinkingConfig": {"thinkingLevel": "low"}}}
    cost = 0.0
    for attempt in range(6):
        req = urllib.request.Request(URL, json.dumps(body).encode(), {"x-goog-api-key": KEY, "content-type": "application/json"})
        try:
            j = json.load(urllib.request.urlopen(req, timeout=120))
            u = j.get("usageMetadata", {})
            cost += (u.get("promptTokenCount", 0) * PRICE_IN + (u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0)) * PRICE_OUT) / 1e6
            txt = "".join(p.get("text", "") for p in j["candidates"][0]["content"]["parts"] if not p.get("thought"))
            v = {}
            for r in json.loads(txt)["items"]:
                cls, why = r["class"], r.get("reason")
                if cls not in ("name_only", "meaning"):
                    raise ValueError("class")
                if why not in (NAME_REASONS if cls == "name_only" else MEANING_REASONS):
                    why = "unlabelled"
                v[job["uids"][int(r["item"]) - 1]] = {"class": cls, "reason": why}
            if set(v) != set(job["uids"]):
                raise ValueError("incomplete")
            return {"job": job["id"], "verdicts": v, "model": j.get("modelVersion"), "costUsd": cost}
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 503, 504):
                raise
        except (ValueError, KeyError, IndexError, json.JSONDecodeError, TimeoutError, urllib.error.URLError):
            pass
        time.sleep(2 * 2 ** attempt)
    return {"job": job["id"], "error": True, "costUsd": cost}

todo = [j for j in jobs if j["id"] not in done]
print(len(items), "items,", len(jobs), "requests,", len(todo), "to do", flush=True)
spent = 0.0
with cf.ThreadPoolExecutor(3) as ex, open(OUT, "a") as f:
    for r in ex.map(call, todo):
        spent += r["costUsd"]
        if r.get("error"):
            print("FAILED", r["job"], flush=True); continue
        f.write(json.dumps(r) + "\n"); f.flush()
print("spent ~$%.4f" % spent)
