# Blind re-grading batches for the Flash-vs-Fable judge check (out of English).
# For each language: #117's en->x items (judge-key-multi.json), answer-key drops removed, the same three candidates Flash
# saw in one request (the translator Talk answers with first today, given the clean FLEURS English (#113's calls),
# Azure's English (#115's calls) and MAI's English (#117's calls)), reshuffled under letters with a new seed.
# SOURCE = FLEURS English text, REFERENCE = FLEURS text in the target language, as in grade_multi.py.
#   python3 -I make_batches.py D113 D115 D117 DROPPED LANGS_JSON OUT_DIR
# Writes OUT/batches/bNN.txt (texts: local only) and OUT/batch-key.json (batch item -> item key + letter map).
import glob, hashlib, json, os, random, sys

D113, D115, D117, DROP, LANGS, OUT = sys.argv[1:7]
LANG_SET = "uz sd am ka kk hy mn ne pa jv es fr de ja ru".split()
PER_BATCH = 3  # batches per language (about 33 items each)
CANDS = ["clean", "azure", "mai"]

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


def load_calls(d):  # grade100.py's loader
    calls = {}
    for line in (l for f in sorted(glob.glob(os.path.join(d, "calls", "*.jsonl"))) for l in open(f)):
        r = json.loads(line)
        if r["text"] or (r["translator"], r["key"]) not in calls:
            calls[(r["translator"], r["key"])] = r
    return calls


CALLS = {"clean": load_calls(D113), "azure": load_calls(D115), "mai": load_calls(os.path.join(D117, "mai"))}
names = {l["code"]: l["name"] for l in json.load(open(LANGS))["languages"]}
items = {f"{it['lang']}|en-x|{it['id']}": it for it in json.load(open(os.path.join(D115, "items.json")))}
fkey = json.load(open(os.path.join(D117, "judge-key-multi.json")))
dropped = {(l, int(i)) for l, ids in json.load(open(DROP)).items() if not l.startswith("_") for i in ids}

os.makedirs(os.path.join(OUT, "batches"), exist_ok=True)
bkey, b = {}, 0
for lang in LANG_SET:
    keys = [k for k in fkey if k.split("|")[0] == lang and (lang, int(k.split("|")[2])) not in dropped]
    keys.sort(key=lambda k: int(k.split("|")[2]))
    n = len(keys)
    for part in range(PER_BATCH):
        chunk = keys[part * n // PER_BATCH:(part + 1) * n // PER_BATCH]
        b += 1
        bid = f"b{b:02d}"
        blocks, bk = [], {}
        for m, ik in enumerate(chunk, 1):
            it, t = items[ik], fkey[ik]["translator"]
            order = CANDS[:]
            random.Random(hashlib.sha256(f"fable|{ik}".encode()).hexdigest()).shuffle(order)
            bk[str(m)] = {"key": ik, "letters": dict(zip("ABC", order)), "translator": t}
            cands = "\n".join(f"{L}: {(CALLS[c].get((t, ik)) or {}).get('text') or '(no translation)'}" for L, c in zip("ABC", order))
            blocks.append(f"ITEM {m} (target language: {names[lang]})\nSOURCE: {it['ref_en']}\nREFERENCE: {it['ref_x']}\n{cands}")
        bkey[bid] = {"lang": lang, "items": bk}
        with open(os.path.join(OUT, "batches", bid + ".txt"), "w") as f:
            f.write("RUBRIC\n" + RUBRIC + f"\n\nThis batch has {len(chunk)} items, each with candidates A, B and C.\n\n" + "\n\n".join(blocks) + "\n")
        print(bid, lang, len(chunk))
json.dump(bkey, open(os.path.join(OUT, "batch-key.json"), "w"), indent=0)
