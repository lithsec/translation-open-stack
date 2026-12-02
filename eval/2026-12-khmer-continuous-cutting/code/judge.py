# Blind grading of every variant's translation of each clip (gemini-flash-latest, temperature 0), the rubric of PR
# #161's replay (translation-open-stack 2026-10-es-pt-live-compare/grade.py), all variants in one prompt under
# letters shuffled per clip and round. Haitian Creole's sentences (CMU, not FLEURS) have no English reference: the
# judge reads the Haitian Creole transcript as the authority instead. Each variant's output is its units' translations joined as one passage (units
# don't align with sentences): the judge finds each source sentence's meaning in it.
#   GEMINI_API_KEY=... python3 -I judge.py WORK LANG ROUNDS VARIANT...   (WORK/translated.json -> WORK/grades_<lang>.json)
import concurrent.futures as cf, json, os, random, sys, time, urllib.error, urllib.request
import numpy as np
NAMES = {"km": "Khmer", "lo": "Lao", "ht": "Haitian Creole"}
# DATA (env): set.json per language (FLEURS transcripts) and en_by_id.json (English references by FLEURS id).
DATA = os.path.expanduser(os.environ.get("DATA", "~/dev/kmcont-eval/data"))
CFG = {"km": "km_kh", "lo": "lo_la", "ht": "ht_ht"}
work, lang, rounds = sys.argv[1], sys.argv[2], int(sys.argv[3]); VS = sys.argv[4:]

def http(url, body, headers, tries=6):
    data = json.dumps(body).encode()
    for a in range(tries):
        try: return json.load(urllib.request.urlopen(urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **headers}), timeout=600))
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or a == tries - 1: raise
        except (urllib.error.URLError, TimeoutError):
            if a == tries - 1: raise
        time.sleep(5 * (a + 1))

def gemini(text):
    j = http("https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-latest:generateContent",
             {"contents": [{"role": "user", "parts": [{"text": text}]}], "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}},
             {"x-goog-api-key": os.environ["GEMINI_API_KEY"]})
    u = j.get("usageMetadata", {})
    return json.loads("".join(p.get("text", "") for p in j["candidates"][0]["content"]["parts"] if not p.get("thought"))), u

def grade(job):
    labels = list(job["systems"]); random.Random(job["id"]).shuffle(labels); names = {chr(65 + i): m for i, m in enumerate(labels)}
    n = len(job["source"])
    blocks = [f"### System {L}\n" + job["systems"][m] for L, m in names.items()]
    ref_rule = ("The intended meaning of every sentence is given by its English reference, which is authoritative." if job["reference"]
                else f"There is no English reference: the {NAMES[job['src']]} transcript of each sentence is authoritative for its meaning.")
    ref_block = ("Reference meaning (English):\n" + json.dumps(job["reference"], ensure_ascii=False) + "\n") if job["reference"] else ""
    p = f"""You are an expert {NAMES[job['src']]}->English translation evaluator. Each system translated live speech of the {n} source sentences below, heard and translated piece by piece as the speaker paused; its output is one passage (the pieces joined in order). For each source sentence, find where its meaning is conveyed in the system's passage and grade it.
{ref_rule} Recognition errors are part of the system: grade what the listener would understand.
Score each sentence per system:
3 = meaning fully correct and natural; 2 = meaning correct but awkward or unidiomatic; 1 = partly wrong, or something important omitted or added; 0 = wrong meaning, wrong language, garbled, or missing.
Also set critical=true when a number, time, date, dose, amount, negation, or who-did-what is wrong (even if the rest is fine).
Source sentences ({NAMES[job['src']]}):
{json.dumps(job['source'], ensure_ascii=False)}
{ref_block}Translations into English:
{chr(10).join(blocks)}
Return JSON with one key per system ({", ".join(names)}), each a list of {n} items: {{"A": [{{"i": 0, "score": 3, "critical": false}}, ...], "B": [...], ...}}"""
    for _ in range(4):
        try: r, u = gemini(p)
        except (json.JSONDecodeError, KeyError, IndexError): continue
        if all(isinstance(r.get(L), list) and len(r[L]) == n for L in names):
            return job["id"], {names[L]: r[L] for L in names}, u
    return job["id"], None, {}

T = json.load(open(os.path.join(work, "translated.json")))
en = json.load(open(os.path.join(DATA, "en_by_id.json")))
st = {s["file"]: s for s in json.load(open(os.path.join(DATA, CFG[lang], "set.json")))}
meta = json.load(open(os.path.join(work, "clips", lang, "clips.json")))["clips"]
arms = {v: {c["clip"]: c for c in T[f"{lang}_{v}"]["clips"]} for v in VS}
jobs = []
for m in meta:
    sys_ = {v: " ".join(p.get("out", "") for p in arms[v][m["clip"]]["pieces"] if p.get("out")) for v in VS}
    for r in range(rounds):
        jobs.append({"id": f"{lang}/{m['clip']}/r{r}", "src": lang, "source": [st[s["file"]]["raw"] for s in m["sentences"]],
                     "reference": [en[st[s["file"]]["id"]] for s in m["sentences"]] if all(st[s["file"]]["id"] in en for s in m["sentences"]) else [],
                     "systems": sys_})
TAG = os.environ.get("TAG", "")   # a separate grading (its own prompts, A graded again beside the new variants)
out = os.path.join(work, f"grades_{lang}{TAG}.json")
G = json.load(open(out)) if os.path.exists(out) else {}
tok = [0, 0]
with cf.ThreadPoolExecutor(3) as ex:
    for i, g, u in ex.map(grade, [j for j in jobs if j["id"] not in G or set(G[j["id"]]) != set(VS)]):
        if g: G[i] = g
        tok[0] += u.get("promptTokenCount", 0); tok[1] += u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0)
        json.dump(G, open(out, "w"), indent=0)
print("judge tokens in/out", tok, "missing", [j["id"] for j in jobs if j["id"] not in G])

# Per sentence: the rounds' mean score; paired difference against A, bootstrap 95% CI over sentences.
res = {}
keys = sorted({k.rsplit("/", 1)[0] for k in G if k.startswith(lang + "/")})
def per_sentence(v):
    rows, crit = [], 0
    for k in keys:
        rs = [G[f"{k}/r{r}"] for r in range(rounds) if f"{k}/r{r}" in G]
        n = len(rs[0][v])
        for i in range(n):
            rows.append(np.mean([x[v][i]["score"] for x in rs])); crit += sum(bool(x[v][i].get("critical")) for x in rs)
    return np.array(rows), crit
base, cA = per_sentence("A")
for v in VS:
    s, c = per_sentence(v); d = s - base; rng = np.random.default_rng(0)
    bs = [d[rng.integers(0, len(d), len(d))].mean() for _ in range(5000)]
    rr = [100 * np.mean([G[f"{k}/r{r}"][v][i]["score"] for k in keys if f"{k}/r{r}" in G for i in range(len(G[f"{k}/r{r}"][v]))]) / 3 for r in range(rounds)]
    res[v] = {"n_sentences": len(s), "score_pct": round(100 * s.mean() / 3, 1), "vs_A": round(100 * d.mean() / 3, 1),
              "ci95": [round(100 * np.percentile(bs, 2.5) / 3, 1), round(100 * np.percentile(bs, 97.5) / 3, 1)],
              "critical": c, "rounds_pct": [round(x, 1) for x in rr]}
    print(f"{lang} {v:4} {res[v]['score_pct']:5.1f}  vs A {res[v]['vs_A']:+5.1f} (95% CI {res[v]['ci95'][0]:+.1f} to {res[v]['ci95'][1]:+.1f})  critical {c}  rounds {res[v]['rounds_pct']}")
json.dump(res, open(os.path.join(work, f"quality_{lang}{TAG}.json"), "w"), indent=1)
