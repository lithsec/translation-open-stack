# eval/2026-12-major-error-split (PR #116) code/fable_batches.py, unchanged but for NAMES (this eval's items.json).
# The second opinion on every name_only verdict: batches of ~40 items for Claude Fable, files that hold only the item
# texts (no first verdict, no translator, no direction), and the instructions for the confirming agent.
#   python3 -I fable_batches.py FLAGGED.json VERDICTS.jsonl BATCH_DIR [PREFIX]
# Writes BATCH_DIR/<PREFIX>batch-<k>.json ([{"item": "<PREFIX>k-n", "source", "reference", "reference_english"?, "candidate",
# "target_language"}]) and BATCH_DIR/<PREFIX>map.json (item -> uid). The agent answers in BATCH_DIR/<PREFIX>batch-<k>.verdicts.json:
# {"<item>": {"class": "name_only" | "meaning", "reason": "<label>"}}. INSTRUCTIONS below is the agent's whole brief.
# In this eval the agents were Claude Code subagents (model fable); fable_cli.sh runs the same brief with `claude -p`.
import json, os, sys

FLAGGED, VERDICTS, BDIR = sys.argv[1:4]
PREFIX = sys.argv[4] if len(sys.argv) > 4 else ""
SIZE = 40
HERE = os.path.dirname(os.path.abspath(__file__))
NAMES = {}
for p in ("../items.json",):  # this eval's languages (eval/2026-12-talk-translators-extra2)
    NAMES.update({k: v["name"] for k, v in json.load(open(os.path.join(HERE, p))).items()})

INSTRUCTIONS = """A translation judge flagged each candidate translation in the batch file as having a MAJOR error.
Decide only what KIND of major error it is. The test sentences are encyclopedia-style and full of rare proper names.

Each item has: source (the text the translator was given; if it came from speech recognition it may itself contain
recognition errors), reference (a professional translation: the correct meaning), sometimes reference_english (what
was really said), candidate (the flagged translation), and target_language.

Compare candidate with reference (the correct meaning, whatever source said) and classify:
- "name_only": the ONLY problem is one or more PROPER NAMES (person, place, organisation, product, work, event,
  ship, species or brand name): misspelled, misheard, transliterated differently, translated or replaced by another
  name, or garbled. Everything else in the meaning is intact: same facts, numbers, dates, negation, events, claims,
  nothing left out, nothing added, the right language. Wording, style and minor grammar differences that do not
  change meaning do not count against name_only.
- "meaning": the meaning really changed in any other way: a wrong fact, number, date, negation, event, action or
  claim; something left out or added; the wrong language; untranslated or garbled text; a common noun or term (not a
  proper name) rendered wrongly so the sense changes; or a name error TOGETHER WITH any other such error.
When unsure, answer "meaning". Read every item yourself, carefully, in the original languages; use no tools other
than reading the batch file and writing the verdict file, and no scripts to decide.

Reason label, name_only: name_misspelled, name_misheard, name_transliterated_differently, name_translated_or_replaced,
name_dropped_or_garbled. Meaning: name_plus_other_error, wrong_fact_or_claim, wrong_number_or_date,
negation_or_polarity, wrong_event_or_action, wrong_entity_role, omission, addition, wrong_language,
garbled_or_untranslated, no_translation, other_meaning_change. Never quote the texts in the verdict file.

Write the verdict file as JSON: {"<item>": {"class": "name_only" | "meaning", "reason": "<label>"}, ...}, one entry for
every item in the batch, nothing else."""

items = {it["uid"]: it for it in json.load(open(FLAGGED))}
names_only = []
for line in open(VERDICTS):
    for uid, v in json.loads(line)["verdicts"].items():
        if v["class"] == "name_only":
            names_only.append(uid)
names_only.sort()
os.makedirs(BDIR, exist_ok=True)
mp = {}
nb = max(1, round(len(names_only) / SIZE))
for k in range(nb):
    chunk = names_only[k::nb]  # interleaved, so every batch mixes directions
    out = []
    for n, uid in enumerate(chunk, 1):
        it = items[uid]
        iid = f"{PREFIX}{k + 1}-{n}"
        mp[iid] = uid
        e = {"item": iid, "target_language": "English" if it["dir"] == "x-en" else NAMES[it["lang"]],
             "source": it["source"], "reference": it["reference"]}
        if it.get("reference_en") and it["reference_en"] != it["source"]:
            e["reference_english"] = it["reference_en"]
        e["candidate"] = it["candidate"]
        out.append(e)
    json.dump(out, open(os.path.join(BDIR, f"{PREFIX}batch-{k + 1}.json"), "w"), ensure_ascii=False, indent=1)
json.dump(mp, open(os.path.join(BDIR, f"{PREFIX}map.json"), "w"), indent=0)
open(os.path.join(BDIR, "INSTRUCTIONS.txt"), "w").write(INSTRUCTIONS + "\n")
print(len(names_only), "name_only items in", nb, "batches")
