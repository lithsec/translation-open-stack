# Collect every major-flagged translation of the translator Talk answers with first (routing-now.json sonioxOff.first)
# into one off-repo file of item texts, for the name-only / meaning split (classify.py). Sentences in DROPPED
# ({lang: [ids]}, eval/2026-12-answer-key-check/dropped.json) are left out, both directions (the key pair is wrong).
#
#   clean: #113 (DATA_113) and #110 (DATA_110) judgments of the chosen translator, both directions.
#     python3 -I collect.py clean ROUTING DROPPED OUT.json DATA_113 DATA_110
#   heard: side-by-side judgments of heard English (en→x only), any eval in #115's format: JUDGMENTS is a jsonl of
#     {"scores": {"<lang>|en-x|<id>": {"<cand>": {"adequacy", "fluency", "major"}}}}; each CAND=DIR names a candidate
#     to collect, whose DIR has items.json (lang, id, heard_en, ref_en, ref_x) and calls/*.jsonl (the translations).
#     Candidate "clean" (the FLEURS English) is the clean set and is never given here.
#     python3 -I collect.py heard ROUTING DROPPED OUT.json JUDGMENTS heard=DATA_115            (#115)
#     python3 -I collect.py heard ROUTING DROPPED OUT.json WORK/judgments-multi.jsonl azure=DATA_115 mai=WORK/mai ...
#
# Every judgments file is read as #113's analyze100.py reads it: files in name order, later grades of an item replace
# earlier ones. Calls as grade100.py loads them: shards in name order, a non-empty text wins over an empty one.
# OUT.json: [{"uid", "set", "lang", "dir", "id", "translator", "cand", "source", "reference", "reference_en"}], with
# the candidate text in "candidate". It holds sentence texts: keep it off the repo (DATA).
import glob, json, os, sys

mode, ROUTING, DROPPED, OUT = sys.argv[1:5]
routing = json.load(open(ROUTING))
dropped = {(l, str(i)) for l, ids in json.load(open(DROPPED)).items() if not l.startswith("_") for i in ids}


def load_judgments(files):
    judg = {}
    for f in files:
        for line in open(f):
            j = json.loads(line)
            for ik, sc in j.get("scores", {}).items():
                judg.setdefault(ik, {}).update(sc)
    return judg


def load_calls(d):
    calls = {}
    for f in sorted(glob.glob(os.path.join(d, "calls", "*.jsonl"))):
        for line in open(f):
            r = json.loads(line)
            if r["text"] or (r["translator"], r["key"]) not in calls:
                calls[(r["translator"], r["key"])] = r
    return calls


out, stats = [], {}
def add(set_, lang, d, i, t, cand, source, reference, reference_en, text):
    out.append({"uid": f"{set_}|{lang}|{d}|{i}|{cand}", "set": set_, "lang": lang, "dir": d, "id": str(i), "translator": t,
                "cand": cand, "source": source, "reference": reference, "reference_en": reference_en,
                "candidate": text or "(no translation)"})

if mode == "clean":
    for tag, D in (("113", sys.argv[5]), ("110", sys.argv[6])):
        judg = load_judgments(sorted(glob.glob(os.path.join(D, "judgments*.jsonl"))))
        calls = load_calls(D)
        for it in json.load(open(os.path.join(D, "items.json"))):
            lang, i = it["lang"], str(it["id"])
            for d in ("x-en", "en-x"):
                dk = f"{lang}|{d}"
                t = routing[dk]["sonioxOff"]["first"]
                s = judg.get(f"{dk}|{i}", {}).get(t)
                st = stats.setdefault(dk, {"graded": 0, "dropped": 0, "missing": 0, "major": 0})
                if (lang, i) in dropped:
                    st["dropped"] += 1; continue
                if s is None:
                    st["missing"] += 1; continue
                st["graded"] += 1
                if not s["major"]:
                    continue
                st["major"] += 1
                text = (calls.get((t, f"{dk}|{i}")) or {}).get("text")
                if d == "x-en":  # the translator got what the recogniser heard (#113) or the FLORES text (#110)
                    add("into", lang, d, i, t, "clean", it["heard"], it["ref_en"], None, text)
                else:
                    add("out", lang, d, i, t, "clean", it["ref_en"], it["ref_x"], it["ref_en"], text)
elif mode == "heard":
    judg = load_judgments([sys.argv[5]])
    for spec in sys.argv[6:]:
        cand, D = spec.split("=", 1)
        calls = load_calls(D)
        for it in json.load(open(os.path.join(D, "items.json"))):
            lang, i = it["lang"], str(it["id"])
            dk = f"{lang}|en-x"
            t = routing[dk]["sonioxOff"]["first"]
            s = judg.get(f"{dk}|{i}", {}).get(cand)
            st = stats.setdefault(f"{cand}:{dk}", {"graded": 0, "dropped": 0, "missing": 0, "major": 0})
            if (lang, i) in dropped:
                st["dropped"] += 1; continue
            if s is None:
                st["missing"] += 1; continue
            st["graded"] += 1
            if not s["major"]:
                continue
            st["major"] += 1
            # SOURCE is what the translator was given (the heard English); the reference is the FLEURS target text,
            # with the FLEURS English (what was really said) beside it.
            add(f"heard:{cand}", lang, "en-x", i, t, cand, it["heard_en"], it["ref_x"], it["ref_en"],
                (calls.get((t, f"{dk}|{i}")) or {}).get("text"))
else:
    sys.exit("mode: clean | heard")

json.dump(out, open(OUT, "w"), ensure_ascii=False, indent=0)
json.dump(stats, open(OUT.replace(".json", "-counts.json"), "w"), indent=0)
print(len(out), "flagged;", sum(s["graded"] for s in stats.values()), "graded,", sum(s["dropped"] for s in stats.values()),
      "dropped,", sum(s["missing"] for s in stats.values()), "missing grades")
