# Answer-key check: FLEURS/FLORES sentences whose English key says something else, December 2026

Some sentences in the translator evals have an English answer key that does not say what the original-language text
says (an added event, a reversed claim, a different number or name). Every translator is then marked wrong on them. This
check finds those sentences, drops them, and rescores
[`../2026-12-talk-translators-100`](../2026-12-talk-translators-100/README.md) (PR #113, FLEURS) and
[`../2026-12-talk-translators-extra`](../2026-12-talk-translators-extra/README.md) (PR #110, FLORES-200) from their
existing judgments. Nothing was translated or graded again.

**Files:** [`dropped.json`](dropped.json) (language → dropped ids, for other runs to apply),
[`rescored.json`](rescored.json) (direction → chosen translator, adequacy, major-error rate, n, tier, after the drops),
[`checks.json`](checks.json) (per language: checked, flagged, dropped, and each dropped id's kind of difference),
[`results.json`](results.json) (every translator's numbers per direction, before and after),
[`results.md`](results.md) (all tables). Ids, flags, kinds and numbers only: no sentence text, no translations.

## Method

1. **Sentences:** every distinct (language, id) in both evals' `items.json`: **7,629** (6,929 FLEURS across 70
   languages, 700 FLORES-200 across 7).
2. **First pass, Flash** (`code/keycheck.py`): `gemini-flash-latest` (answered as `gemini-3.8-flash`), temperature 0,
   JSON, thinking low, ten sentences a request, three requests in flight. It saw **only** the original-language text
   (`ref_x`) and the English key (`ref_en`), never a translation or recognised text. One narrow question: does the
   English say the same thing? "Mismatch" only for differences in content (added or missing facts, names, numbers,
   negations, events, a different claim); wording, style, punctuation, transliteration of names and minor paraphrase
   do not count. **613 flagged** (8.0%).
3. **Second opinion, Fable** (`code/fable_batches.py`): the 613 flagged pairs (original text and English key only)
   went to 16 Claude Fable subagents, about 40 pairs each, same question and criteria. Each read only its batch file
   and returned the same verdict plus a kind of difference. **Fable agreed on 279** and disagreed on 334.
4. **Drop rule:** a sentence is dropped only if **both** say mismatch: **279 sentences** (3.7% of those checked). A
   dropped sentence leaves both directions (into and out of English), since it is the key pair that is wrong.
5. **Rescore** (`code/rescore.py`, then `code/tables.py`): the scoring and the rule of `analyze100.py` and
   `analyze_extra.py` (adequacy 1-5 rescaled to 0-100, 2,000-sample bootstrap 95% intervals with the same seeds, paired
   intervals against sol, major-error rate, $/h), run on the same judgments without the dropped ids. With nothing
   dropped it reproduces both published `results.json` files exactly: every score, interval, major rate and rule pick
   (checked in the script).
   - **The rule:** Gemma if it scores at least sol, or is within 5 points and at least 80. Otherwise, where the route
     ends on sol, the cheapest of terra and gpt-6.2-sol (measured $/h) that passes the same test against sol answers
     in front of sol. In the FLORES eval only terra is tried in front of sol, as published there. **Khmer:**
     gpt-6.2-sol both ways (owner, 2026-12-02), whatever the rule picks.
   - **Tier** by the chosen translator's major-error rate: Excellent ≤2%, Great ≤5%, Good ≤10%, Fair ≤20%,
     Basic >20%. "Before" is the published judgments with this tier rule (the published READMEs tier by adequacy;
     `results.json` keeps that as `adequacy_tier`).

## Dropped

**279 of 7,629** sentences in 75 of 77 languages (none in German or Russian). The most: Lao 12, Kinyarwanda 10,
Armenian 8, then 7 each in Javanese, Khmer, Kannada, Korean, Punjabi and Urdu. Every id per language with its kind of
difference is in [`results.md`](results.md#dropped-sentences-per-language) and [`checks.json`](checks.json).

Kinds (Fable's label): a different claim 153, an added or missing fact 59, a different number or date 24, a different
name 16, a different event 16, a negation 11.

The same FLEURS id is often dropped in several languages: 60 of the 175 dropped ids appear in two or more (1703 in 9
languages, 1952 and 1996 in 8, 1759 in 5).

Italian: 4 dropped (1740, 1952, 1977, 1996). **it|1947, one of the two examples cited when this check was ordered, was
not flagged by Flash**, so under the two-judge rule it stays in. Fable did not see it. Flash missed at least this one,
so some wrong keys remain; this check removes only those both judges flag.

## Results

### Pick flips

| direction | rule's pick before (score, major) | after (score, major) | used after |
|---|---|---|---|
| km→en | 6.2-sol (80.0, 23.0%) | terra (80.4, 22.6%) | 6.2-sol (owner's Khmer decision) |
| ko→en | Gemma (86.2, 11.0%) | terra (93.0, 3.2%) | terra |
| mn→en | 6.2-sol (83.2, 14.0%) | terra (81.4, 13.8%) | terra |

- **ko→en:** Gemma was 4.8 points below sol (passed); after the drops it is 5.4 below (87.6 vs 93.0), so it fails.
  terra ties sol (93.0, terra − sol +0.0 [−2.4, 2.2]) and is cheaper than gpt-6.2-sol. Tier Fair → Great.
- **mn→en:** terra was 79.2, under 80 (failed); now 81.4, 1.8 below sol (passes), and it is cheaper than gpt-6.2-sol
  (0.33 vs 0.37 $/h). gpt-6.2-sol still scores higher (85.6, major 10.6%) than terra (81.4, 13.8%). Both are Fair.
- **km→en:** the same as mn→en for terra (78.0 → 80.4), but the owner's decision keeps gpt-6.2-sol. No change in use.

### Tier changes

29 of 154 directions change tier: **21 up, 8 down**. All 8 down are boundary cases: the same number of major errors
over fewer sentences crosses a threshold (2/100 = 2.0% to 2/94 = 2.1%, 5/100 to 5/99, 10/100 to 10/99): cs→en,
en→fil, kk→en, en→mr, en→mn, en→zu, en→ak, en→pt-PT. No translator in any direction has more major errors after the drops.

| direction | before: translator, majors/n, tier | after | note |
|---|---|---|---|
| am→en | terra, 12/100, Fair | terra, 9/94, Good | |
| cs→en | Gemma, 5/100, Great | Gemma, 5/99, Good | boundary |
| nl→en | terra, 3/100, Great | terra, 1/95, Excellent | |
| et→en | terra, 3/100, Great | terra, 2/99, Excellent | |
| fil→en | terra, 6/100, Good | terra, 4/94, Great | |
| en→fil | Gemma, 2/100, Excellent | Gemma, 2/94, Great | boundary |
| fi→en | terra, 3/100, Great | terra, 2/98, Excellent | |
| fr→en | Gemma, 3/100, Great | Gemma, 2/99, Excellent | |
| el→en | terra, 6/100, Good | terra, 4/98, Great | |
| gu→en | terra, 13/100, Fair | terra, 9/96, Good | |
| ha→en | 6.2-sol, 20/95, Basic | 6.2-sol, 18/92, Fair | |
| hu→en | terra, 6/100, Good | terra, 4/97, Great | |
| kn→en | terra, 7/100, Good | terra, 4/93, Great | |
| kk→en | terra, 10/100, Good | terra, 10/99, Fair | boundary |
| ko→en | Gemma, 11/100, Fair | terra, 3/93, Great | translator changed |
| lo→en | 6.2-sol, 23/99, Basic | 6.2-sol, 15/87, Fair | |
| en→mr | Gemma, 2/100, Excellent | Gemma, 2/96, Great | boundary |
| en→mn | terra, 2/100, Excellent | terra, 2/94, Great | boundary |
| ro→en | terra, 6/100, Good | terra, 4/98, Great | |
| sw→en | terra, 19/94, Basic | terra, 17/91, Fair | |
| th→en | terra, 11/100, Fair | terra, 7/96, Good | |
| en→ur | Gemma, 3/100, Great | Gemma, 1/93, Excellent | |
| en→zu | terra, 2/100, Excellent | terra, 2/97, Great | boundary |
| ak→en | sol, 21/100, Basic | sol, 18/94, Fair | |
| en→ak | terra, 2/100, Excellent | terra, 2/94, Great | boundary |
| rw→en | terra, 15/100, Fair | terra, 7/90, Good | |
| pt-PT→en | Gemma, 7/100, Good | Gemma, 3/94, Great | |
| en→pt-PT | Gemma, 2/100, Excellent | Gemma, 2/94, Great | boundary |
| su→en | terra, 11/100, Fair | terra, 7/95, Good | |

Tiers across all 154 directions, before → after: Excellent 75 → 74, Great 25 → 32, Good 27 → 26, Fair 19 → 18,
Basic 8 → 4.

### Overall

| eval | direction | mean chosen adequacy before → after | mean chosen major rate before → after |
|---|---|---|---|
| FLEURS, 100 | into English (70) | 88.8 → 89.8 | 9.9% → 8.4% |
| FLEURS, 100 | out of English (70) | 96.3 → 96.4 | 0.9% → 0.7% |
| FLORES-200 | into English (7) | 88.2 → 90.1 | 9.7% → 6.8% |
| FLORES-200 | out of English (7) | 95.2 → 95.5 | 1.3% → 0.9% |

Wrong keys hurt into-English scores most: there the English key is the reference. Out of English the reference is the
original text, and the translator reads the (possibly different) English, so a wrong key costs less there.

Every direction's before and after (chosen translator, adequacy with 95% CI, major rate with 95% CI, tier, chosen − sol)
is in [`results.md`](results.md#every-direction-before--after).

## Cost

Flash: 763 requests, **$1.23** ($0.75 / $3.75 per million tokens in / out, thinking billed as output, as
`grade100.py`). Fable: 16 subagents on the Claude Code plan, no API spend. No other paid API.

## Reproduce

Data (texts, verdicts with free-text reasons) stays off-repo in `eval-data/answer-key-check-2026-12/`.

```
GEMINI_KEY=... python3 -I code/keycheck.py OUT ITEMS_100 PICKS_100 ITEMS_EXTRA PICKS_EXTRA   # OUT/flash.jsonl
python3 -I code/fable_batches.py OUT ITEMS_100 PICKS_100 ITEMS_EXTRA PICKS_EXTRA            # OUT/fable/batch-NN.json
# second opinion per batch -> OUT/fable/verdict-NN.json
python3 -I code/merge.py OUT .                                                              # dropped.json, checks.json
python3 -I code/rescore.py DATA_100 ../2026-12-talk-translators-100 DATA_EXTRA dropped.json results.json
python3 -I code/tables.py . > results.md                                                    # also rescored.json
```
