# Blind grading of each speaker turn's translation, every arm of the direction at once, shuffled: Gemini
# (gemini-flash-latest, temperature 0, JSON) with the turn's FLEURS transcript as the source. Accuracy 0-100 as a
# listener would hear it (the pieces joined), and critical errors (a wrong number, name, date or negation, reversed
# meaning, or something important missing). The eval key from ~/.config/lithos/gemini.key, read here, never printed.
#   [ROUND=2] python -I judge.py WORK OUT.json
# ROUND=2: a second grading round, the candidates shuffled under another seed (analyze.py averages the rounds).
import concurrent.futures as cf, hashlib, json, os, random, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from turns import load, by_turn, joined

WORK, OUT = sys.argv[1:3]
KEY = open(os.path.expanduser("~/.config/lithos/gemini.key")).read().strip()
MODEL = "gemini-flash-latest"
NAMES = {"en": "English", "es": "Spanish", "fr": "French", "de": "German", "ko": "Korean", "vi": "Vietnamese", "ar": "Arabic"}
PROMPT = """You grade live speech translation from {SRC} into {TGT}. A person said the SOURCE below (a turn in a conversation, transcribed exactly). Each CANDIDATE is what a listener heard: the translation, sometimes made in pieces while the person was still speaking, joined in order. Small speech-recognition slips in the candidates are part of what the listener got: grade the result against the SOURCE.

For each candidate give:
- "accuracy": 0-100. 100 = the full meaning, natural; 80 = minor wording problems; 60 = a clear meaning error or awkward breaks that make part hard to follow; 40 = several meaning errors or parts missing; 0-20 = mostly wrong or missing.
- "critical": the number of critical errors (a wrong number, name, date or negation, reversed meaning, or an important part missing).

SOURCE:
{SOURCE}

{CANDS}

Answer JSON only: {{"grades": {{"A": {{"accuracy": n, "critical": n}}, ...}}}} with every candidate letter."""


def ask(prompt):
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0, "maxOutputTokens": 4000, "responseMimeType": "application/json"}}
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    for attempt in range(6):
        try:
            req = urllib.request.Request(url, json.dumps(body).encode(), {"x-goog-api-key": KEY, "Content-Type": "application/json"})
            r = json.load(urllib.request.urlopen(req, timeout=120))
            text = r["candidates"][0]["content"]["parts"][0]["text"]
            usage = r.get("usageMetadata", {})
            grades = json.loads(text)["grades"]
            # Every letter as {"accuracy", "critical"} numbers, else asked again.
            if not all(isinstance(g, dict) and isinstance(g.get("accuracy"), (int, float)) and isinstance(g.get("critical"), (int, float)) for g in grades.values()):
                raise ValueError("malformed grades")
            return grades, usage
        except Exception as e:  # noqa: BLE001 (retried; the error text never holds the key)
            err = str(e)[:120]
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(err)


done = json.load(open(OUT)) if os.path.exists(OUT) else {"model": MODEL, "turns": {}}
jobs = []
for conv, src, tgt, turns, arms in load(WORK):
    if "sentence" not in arms:
        continue
    groups = {a: by_turn(turns, r["units"]) for a, r in arms.items()}
    for i, t in enumerate(turns):
        key = f"{conv}|{src}|{t['turn']}"
        outs = {a: joined(groups[a][i], tgt) for a in arms}
        prev = done["turns"].get(key)
        if prev and prev.get("outs") == outs and all(isinstance(g, dict) for g in prev["grades"].values()):
            continue
        jobs.append((key, src, tgt, " ".join(s["text"] for s in t["sentences"]), outs))


def grade(job):
    key, src, tgt, source, outs = job
    # Identical outputs share one grade; letters shuffled by the turn's key.
    texts = sorted(set(outs.values()))
    random.Random(hashlib.sha1((key + os.environ.get("ROUND", "")).encode()).hexdigest()).shuffle(texts)
    letters = {t: chr(65 + i) for i, t in enumerate(texts)}
    cands = "\n\n".join(f"CANDIDATE {letters[t]}:\n{t or '(nothing)'}" for t in texts)
    g, usage = ask(PROMPT.format(SRC=NAMES[src], TGT=NAMES[tgt], SOURCE=source, CANDS=cands))
    missing = [l for l in letters.values() if l not in g]
    if missing:
        raise RuntimeError(f"{key}: no grade for {missing}")
    return key, {"grades": {a: g[letters[o]] for a, o in outs.items()}, "usage": usage, "outs": outs}


with cf.ThreadPoolExecutor(3) as ex:
    for n, (key, res) in enumerate(ex.map(grade, jobs)):
        done["turns"][key] = res
        if n % 20 == 0:
            json.dump(done, open(OUT, "w"))
json.dump(done, open(OUT, "w"), indent=0)
tok = sum(v["usage"].get("promptTokenCount", 0) for v in done["turns"].values()), sum(v["usage"].get("candidatesTokenCount", 0) + v["usage"].get("thoughtsTokenCount", 0) for v in done["turns"].values())
print(f"{len(done['turns'])} turns graded ({len(jobs)} now), tokens in/out {tok}")
