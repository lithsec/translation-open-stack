# Major errors split: names only vs meaning changed (December 2026)

The translator evals count a sentence as a **major error** when the judge flags it (#108's rubric: the meaning
changed, a wrong fact, number, name or negation, or a substantive omission). The FLEURS sentences are
encyclopedia-style and full of rare proper names, so some of those flags are only a name spelled or heard
differently, with everything else right. This eval splits every major flag of the translator Talk uses into:

- **name only**: ONLY a proper name (person, place, organisation, product, work, event...) is wrong: misspelled,
  misheard, transliterated or rendered differently; everything else in the sentence's meaning is intact.
- **meaning changed**: everything else: a wrong fact, number, date, negation, event or claim; an omission or addition;
  the wrong language; untranslated or refused text; and any name error that comes **with** another error.

It reports, per direction, the major-error rate as published and the **meaning rate** (names-only removed): how much
of the error rate a listener in a real conversation would actually suffer. Owner-approved, 2026-12-02.

## Scope

- **Translator:** the one Talk answers with first today, read from lithos-server main 766c1d1 (read only;
  `code/routing_now.ts`, output [`routing-now.json`](routing-now.json)): `autoPlan` at Standard, mode `talk`, and
  `frontFor` in front of sol. That includes the 2026-12-02 changes (ko→en and mn→en terra, Khmer both ways
  gpt-6.2-sol). Soniox on or off gives the same translator in all 154 directions. Into English: terra 57, Gemma 12,
  gpt-6.2-sol 6, sol 2 (my, ak). Out of English: terra 43, Gemma 33, gpt-6.2-sol 1 (km).
- **Sets:**
  - **into English**: #113's 70 languages (what the best recogniser heard, PR #113) and #110's seven (FLORES text,
    PR #110); 77 directions.
  - **out of English, clean**: the FLEURS / FLORES English, the same 77 languages.
  - **out of English, heard**: #115's English heard by Azure (PR #115, its side-by-side `judgments-pair.jsonl`,
    candidate `heard`); 70 directions.
- **Grades:** the evals' own judgments, read as their analyses read them (#113: `judgments-*.jsonl` in name order,
  later grades of an item replacing earlier ones).
- **Drops:** sentences in PR #114's `dropped.json` (copied here as
  [`answer-key-dropped.json`](answer-key-dropped.json)) are left out of both directions. The major-error rates before
  the split match PR #114's `rescored.json` exactly in all 154 directions (same n, same rate).

## Method

1. `code/collect.py` gathers every major-flagged translation of the chosen translator (off-repo: it holds texts).
2. `code/classify.py`: a second, text-only judgment by `gemini-flash-latest` (answered as `gemini-3.8-flash`),
   temperature 0, thinking low, JSON, 10 items a request grouped by direction, three requests at a time. Per item it
   sees SOURCE (what the translator received), REFERENCE (the correct meaning), the original English where the source
   was heard English, and the CANDIDATE, and answers `name_only` or `meaning` with a reason from a fixed label list
   (no quoted text). "When unsure, answer meaning."
3. `code/fable_batches.py`: every `name_only` verdict goes to Claude Fable for a second opinion: 4 batches of 37-38
   items, files holding only the item texts (no first verdict, no translator, no direction), one Claude Code subagent
   (model fable) per batch with the same definitions ([brief](code/fable_batches.py)), each writing a JSON verdict
   file.
4. `code/combine.py`: an item is **name only only when both judges say so**; otherwise it is a meaning error. Tiers by
   both rates with the languages page's thresholds (lithos-server `scripts/gen-languages-page.py`): excellent ≤2%,
   great ≤5%, good ≤10%, fair ≤20%, basic above.

**Check of the other side:** a Fable agent re-judged a random 40 of Gemini's 953 `meaning` verdicts (seeded sample,
all three sets). It called 39 meaning and 1 name only (gu→en). That one is counted as meaning here, as the method
says; at that rate (about 2.5%) some 20-25 more name-only items may be hidden among the meaning errors, which would
not move the rates by more than about 0.1-0.2 points pooled (1 in 40 is a small sample: the true miss rate could
be several times that) ([`audit-meaning-sample.json`](audit-meaning-sample.json)).

## Results

| set | directions | sentences | major | names only (Gemini → both) | meaning | major rate | meaning rate | mean of directions |
|---|---|---|---|---|---|---|---|---|
| into English | 77 | 7,350 | 604 | 50 → **36** | 568 | 8.22% | **7.73%** | 8.30% → 7.82% |
| out of English, clean | 77 | 7,350 | 56 | 4 → **4** | 52 | 0.76% | **0.71%** | 0.76% → 0.70% |
| out of English, heard | 70 | 6,686 | 442 | 95 → **85** | 357 | 6.61% | **5.34%** | 6.57% → 5.30% |

- **Names are a small part of the errors.** Into English only 6% of major errors are names only; the rest really
  change the meaning (the most common labels: a wrong fact or claim 327, a wrong number or date 57, a name plus
  another error 50, a wrong event or action 34). Out of English (clean) 4 of 56.
- **Heard English is where names matter:** 19% of the heard set's major errors are names only, nearly all names
  Azure misheard (61 `name_misheard`) and passed on faithfully. Removing them takes the heard set from 6.6% to 5.3%,
  still well above clean text's 0.8%.
- **Refusals:** 27 of the flags are gpt-6.1-terra (and gpt-6.2-sol for Khmer) answering with a refusal instead of a
  translation: 24 on one FLEURS sentence (id 1910) out of English into 12 languages, clean and heard alike, and 3
  into English (be 1957, th 1972, yue 1910). That is 12 of the clean out-of-English set's 56 major errors. They count
  as meaning errors.

### Tiers

| set | by major rate (excellent / great / good / fair / basic) | by meaning rate |
|---|---|---|
| into English | 3 / 26 / 26 / 18 / 4 | 8 / 21 / 27 / 17 / 4 |
| out of English, clean | 64 / 13 / 0 / 0 / 0 | 66 / 11 / 0 / 0 / 0 |
| out of English, heard | 1 / 22 / 40 / 7 / 0 | 2 / 26 / 40 / 2 / 0 |

Directions whose tier changes (majors, of which names only, n):

- **Into English (6):** es great → excellent (4, 3, 96); fi great → excellent (2, 1, 98); ru great → excellent (3, 1,
  100); sk great → excellent (3, 2, 98); uk great → excellent (3, 2, 97); gl fair → good (10, 1, 96).
- **Out of English, clean (2):** pt-PT great → excellent (2, 1, 94); yue great → excellent (2, 1, 98).
- **Out of English, heard (11):** de, fa, fil, fr, tr fair → good (11/3/100, 10/2/94, 11/2/94, 12/3/99, 10/2/98);
  ar, es, et, ta, zu good → great (6/2/98, 7/3/96, 5/1/99, 5/1/93, 5/2/97); is great → excellent (1/1/42).

Most changes are boundary cases: one to three names in about 100 sentences. Every direction, with its translator,
counts, both rates and both tiers: [`results.md`](results.md).

## Files

- [`rates-split.json`](rates-split.json): set (`into_english`, `out_of_english`, `out_of_english_heard`) → direction
  (`<lang>|x-en` / `<lang>|en-x`) → `{n, major, name_only, meaning, major_rate, meaning_rate, tier_major,
  tier_meaning}`, for lithos-server `scripts/gen-languages-page.py`.
- [`summary.json`](summary.json): totals, judge agreement, tiers, tier changes, reason labels, Gemini cost.
- [`labels.json`](labels.json): every flagged item by id (`set|lang|dir|id|candidate`): Gemini's and Fable's class and
  reason label, the final class, the translator. Ids and labels only.
- [`results.md`](results.md), [`routing-now.json`](routing-now.json), [`answer-key-dropped.json`](answer-key-dropped.json),
  [`audit-meaning-sample.json`](audit-meaning-sample.json).

## Reproduce

Off-repo data: `DATA_113` = #113's data (`items.json`, `calls/`, `judgments-*.jsonl`), `DATA_110` = #110's, `DATA_115`
= #115's (`items.json`, `calls/`, `judgments-pair.jsonl`), `W` = a working directory.

```
# routing-now.json: code/routing_now.ts (header: esbuild with a cloudflare:workers stub, then node)
python3 -I code/collect.py clean routing-now.json answer-key-dropped.json W/flagged-clean.json DATA_113 DATA_110
python3 -I code/collect.py heard routing-now.json answer-key-dropped.json W/flagged-heard.json \
  DATA_115/judgments-pair.jsonl heard=DATA_115
GEMINI_KEY=... python3 -I code/classify.py W/flagged-clean.json W/verdicts-gemini-clean.jsonl
GEMINI_KEY=... python3 -I code/classify.py W/flagged-heard.json W/verdicts-gemini-heard.jsonl
# Fable: one batch set over both (this run: W/flagged-all.json = both lists, W/verdicts-gemini-all.jsonl = both files)
python3 -I code/fable_batches.py W/flagged-all.json W/verdicts-gemini-all.jsonl W/fable
zsh code/fable_cli.sh W/fable          # or one Claude Code subagent (model fable) per batch, as this run did
python3 -I code/combine.py W . \
  into_english=W/flagged-clean.json:W/flagged-clean-counts.json:into \
  out_of_english=W/flagged-clean.json:W/flagged-clean-counts.json:out \
  out_of_english_heard=W/flagged-heard.json:W/flagged-heard-counts.json:heard:heard
python3 -I code/tables.py .
```

(`combine.py` reads every `verdicts-gemini-*.jsonl` in W; keep the combined `-all` file out of W or it is read twice:
this run kept it, and the verdicts are keyed by item, so duplicates collapse.)

### Rerunning on new heard-English judgments (eval/english-recognisers-2026-12)

`code/run_heard.sh` does the whole split for any heard-English eval in #115's side-by-side format (judgments keyed
`<lang>|en-x|<id>` → candidate → grade), one set per candidate, in one command: collect, Gemini, Fable through
`claude -p --model fable` (`code/fable_cli.sh`, checked on a two-item batch), combine.

```
W=~/dev/eval-data/english-recognisers-2026-12; D115=~/dev/eval-data/talk-translators-english-heard-2026-12
zsh code/run_heard.sh ~/dev/eval-data/major-error-split-recognisers recognisers $W/judgments-multi.jsonl \
  azure=$D115 mai=$W/mai sonioxhint=$W/sonioxhint
```

Each `CAND=DIR` is a candidate in the judgments with its `items.json` (`heard_en`, `ref_en`, `ref_x`) and `calls/`;
don't pass `clean` (that is this eval's clean set). Use the candidate names that eval's grader used (its `CANDS`).
It writes `recognisers/rates-split.json` with sets `out_of_english_heard_<cand>`. It reads `routing-now.json` and
`answer-key-dropped.json` from this directory; regenerate the routing first if Talk's routing changed. The Gemini
key is read from `~/.config/lithos/gemini.key` into the environment of that one step.

## Cost

Gemini Flash: 212 requests, $0.32 (clean $0.19, heard $0.13). Fable: 5 Claude Code subagents (4 confirmation
batches, 1 check sample) and one two-item `claude -p` test of `fable_cli.sh`; no API billing. No translator calls.

## Limits

- One judge flagged the errors (Gemini Flash, in the source evals); this eval only sorts the flags, it does not
  re-decide whether a sentence has a major error.
- Names-only needs both judges; Fable turned back 24 of Gemini's 149 name-only verdicts (14 into English, 10 heard),
  so the split leans towards "meaning changed".
- #110's seven languages into English are text (FLORES), not heard speech; #113's are heard.
