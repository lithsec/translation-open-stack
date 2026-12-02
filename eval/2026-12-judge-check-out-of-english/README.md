# Does the Flash judge flatter translations into less common languages? (out of English, 2026-12)

Owner-approved check, 2026-12-02. Every out-of-English rating so far (#113, #115, #117) was graded by
`gemini-flash-latest`. The worry: in a language Flash reads less well, it may miss errors and rate the language too
high. Into English is not affected, because the judge reads English there. This check re-grades the same items blind
with Claude Fable (`fable`) and compares.

**Headline.** No sign that Flash is more lenient for less common languages. Fable flags a few more major errors than
Flash in both groups, by about the same amount. On the MAI-heard candidate (what Talk would deliver today), Fable's
major-error rate minus Flash's is **+1.1 points** for the 10 less common languages (95% CI +0.2 to +2.2) and
**+1.7 points** for the 5 common ones (95% CI +0.2 to +3.3). The difference, less common minus common, is
**−0.5 points (95% CI −2.4 to +1.2)**. The CI includes 0, and the point estimate goes the other way from the worry.
Flash and Fable agree on 97.6% of major flags in the less common group (Cohen's kappa 0.74) and 97.2% in the common
group (kappa 0.83).

Five of the 15 languages would drop one tier under Fable: **sd** (excellent → great), **ka** (great → good),
**ne** (good → fair), **es** (good → fair) and **de** (good → fair). Three are less common and two common. Each is 1 to 4
extra flags in about 95 sentences, near a tier line (de is 10.0% under Flash, right on the good/fair line). None moves
more than one tier.

## Method

- **Items.** #117's en→x items (`judge-key-multi.json`, 100 per language) for uz, sd, am, ka, kk, hy, mn, ne, pa, jv
  (less common) and es, fr, de, ja, ru (common). Sentences in `eval/2026-12-answer-key-check/dropped.json` (174be47,
  PR #114) are left out: 1,446 items in all (954 and 492).
- **Candidates.** The same three Flash saw in each #117 request, from the translator Talk answers with first today
  (#117's `routing-now.json`, `sonioxOff.first`): the clean FLEURS English (#113's calls), Azure's English (#115's
  calls) and MAI's English (#117's calls). The comparison headline uses the MAI-heard candidate, which is what Talk
  delivers today. The other two are reported in `results.json`.
- **Fable grading.** `code/make_batches.py` writes 45 batch files, 3 per language with 30 to 34 items each. Each item
  has SOURCE (the FLEURS English text), REFERENCE (FLEURS text in the target language) and candidates A to C, shuffled
  with a new seed. The batch carries #117's rubric verbatim (`grade_multi.py`, itself #108's): adequacy 1 to 5,
  fluency 1 to 5, major true/false. Each batch went to its own Claude Code subagent on model `fable`, which saw only that
  file and wrote a JSON verdict. It was not shown which candidate was which, Flash's grades, or the language group.
  `code/check_verdicts.py` checked every verdict for completeness (all items, all letters, valid ranges). No paid API
  was called. Flash's grades come from #117's `judgments-multi.jsonl` unchanged. Recomputed here, they reproduce #117's
  per-language MAI major rates and adequacy exactly.
- **Statistics** (`code/analyze.py`). Major-error rate per candidate, agreement and Cohen's kappa on major flags.
  "Fable-only" counts flags Flash missed and "Flash-only" the reverse. Adequacy is on #117's points scale
  ((a − 1) / 4 × 100). Leniency is Fable rate − Flash rate. Group leniency is the mean over languages, with each
  language weighted equally. The bootstrap resamples items within each language, 10,000 times. The pooled-items version
  gives the same answer (−0.5 points, CI −2.3 to +1.3). Tiers use the major-error rate: excellent ≤2%, great ≤5%,
  good ≤10%, fair ≤20%, basic above.
- **Self-consistency.** Three batches were graded a second time by a fresh Fable agent: hy (b16, chosen in advance),
  then jv (b29) and de (b38). The last two were added because b16 had only one major flag, too few for a kappa.

## Results: MAI-heard candidate

| language | group | n | Flash major | Fable major | Fable − Flash (pts) | agree | kappa | Fable-only | Flash-only | adequacy Flash / Fable | tier Flash → Fable |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| uz | less common | 97 | 2.1% | 3.1% | +1.0 | 99% | 0.795 | 1 | 0 | 96.4 / 95.9 | great |
| sd | less common | 97 | 1.0% | 3.1% | +2.1 | 98% | 0.492 | 2 | 0 | 96.9 / 96.4 | **excellent → great** |
| am | less common | 94 | 2.1% | 3.2% | +1.1 | 99% | 0.795 | 1 | 0 | 93.6 / 92.6 | great |
| ka | less common | 97 | 4.1% | 6.2% | +2.1 | 96% | 0.579 | 3 | 1 | 92.3 / 93.6 | **great → good** |
| kk | less common | 99 | 3.0% | 3.0% | +0.0 | 98% | 0.656 | 1 | 1 | 96.7 / 95.7 | great |
| hy | less common | 92 | 3.3% | 2.2% | -1.1 | 99% | 0.795 | 0 | 1 | 94.0 / 95.1 | great |
| mn | less common | 94 | 5.3% | 5.3% | +0.0 | 100% | 1.0 | 0 | 0 | 91.5 / 93.1 | good |
| ne | less common | 98 | 6.1% | 10.2% | +4.1 | 96% | 0.729 | 4 | 0 | 91.6 / 87.8 | **good → fair** |
| pa | less common | 93 | 7.5% | 8.6% | +1.1 | 95% | 0.638 | 3 | 2 | 91.7 / 90.1 | good |
| jv | less common | 93 | 8.6% | 9.7% | +1.1 | 97% | 0.806 | 2 | 1 | 89.5 / 89.0 | good |
| es | common | 96 | 8.3% | 12.5% | +4.2 | 94% | 0.667 | 5 | 1 | 92.2 / 88.8 | **good → fair** |
| fr | common | 99 | 10.1% | 11.1% | +1.0 | 97% | 0.84 | 2 | 1 | 92.4 / 92.4 | fair |
| de | common | 100 | 10.0% | 11.0% | +1.0 | 97% | 0.84 | 2 | 1 | 92.5 / 91.2 | **good → fair** |
| ja | common | 97 | 7.2% | 9.3% | +2.1 | 98% | 0.864 | 2 | 0 | 93.3 / 91.0 | good |
| ru | common | 100 | 5.0% | 5.0% | +0.0 | 100% | 1.0 | 0 | 0 | 95.8 / 94.8 | great |

Pooled over the 954 less common items: Flash 4.3%, Fable 5.5%, 17 Fable-only and 6 Flash-only flags. Adequacy is
93.4 under Flash and 92.9 under Fable. Pooled over the 492 common items: Flash 8.1%, Fable 9.8%, 11 Fable-only and 3
Flash-only flags. Adequacy is 93.2 under Flash and 91.7 under Fable. Fable's adequacy is a little lower in both groups,
more so in the common one.

Tier counts (MAI-heard):

| judge | excellent | great | good | fair | basic |
|---|---:|---:|---:|---:|---:|
| Flash | 1 | 6 | 7 | 1 | 0 |
| Fable | 0 | 6 | 5 | 4 | 0 |

The other candidates agree. **Clean text:** the judges give the same rates (group leniency −0.1 points, CI −0.5 to +0.3).
**Azure-heard:** Fable is stricter by +1.2 points (less common) and +2.5 points (common). The difference is −1.3 points
(CI −3.3 to +0.6). In neither does Flash favour the less common group.

## Self-consistency

| batch | grades | majors run 1 / run 2 | agree | kappa | adequacy exact |
|---|---:|---|---:|---:|---:|
| hy b16 | 90 | 1 / 0 | 98.9% | 0.0 (too few flags) | 93.3% |
| jv b29 | 93 | 13 / 9 | 95.7% | 0.80 | 93.5% |
| de b38 | 99 | 15 / 15 | 100% | 1.00 | 96.0% |
| pooled | 282 | 29 / 24 | 98.2% | **0.90** | |

On the same 282 grades, Flash against Fable's first run gives kappa 0.76. So Fable agrees with itself more than with
Flash, and the Flash/Fable gaps are larger than Fable's own run-to-run noise. Fable's run-to-run noise still matters:
on jv, one run flagged 13 and the other 9, which on 31 items is about one tier step.

## What this does and does not show

- Fable is a second LLM judge, not ground truth. Nobody checked the Fable-only flags against a human reading. The
  check shows that Flash is not *differentially* lenient for these less common languages. It does not show which
  judge is right on any one sentence.
- The 10 less common languages here are ones both models read reasonably well. Rarer languages (for example
  ht, km, lo) were not tested and could behave differently.
- About 95 sentences per language cannot separate single-language differences of a few points. The group comparison is
  the one to use.

## Recommendation

Keep Flash for out-of-English ratings. Switching to Fable for less common languages is not needed for this concern. It
would make those languages look slightly worse than common ones only because of the judge change, since Fable is
stricter everywhere. For tiers shown to users, a language within about one flag of a tier line (here sd, ka, ne, es, de)
could get a second judge's grade before its tier is published. The same applies to all languages, not just less common
ones. If rarer languages (ht, km, lo and similar) are rated out of English, repeat this check for them first.

## Files

- `results.json`: per-language, per-candidate rates, kappa, Fable-only/Flash-only counts, adequacy, tiers; group
  leniency with CIs for each candidate; pooled figures; tier changes; self-consistency.
- `per-item.json`: item keys with both judges' adequacy, fluency and major flag for each candidate (ids and scores
  only, no text).
- `code/make_batches.py`, `code/check_verdicts.py`, `code/analyze.py`.

Data stays off-repo in `~/dev/eval-data/judge-check-out-of-english-2026-12`: batch files, which contain the sentences
and translations, `batch-key.json` and the Fable verdicts. Reproduce:

```
E=~/dev/eval-data
python3 -I code/make_batches.py $E/talk-translators-100-2026-12 $E/talk-translators-english-heard-2026-12 \
  $E/english-recognisers-2026-12 DROPPED_JSON ../2026-12-hearing-all-languages/code/languages.json $E/judge-check-out-of-english-2026-12
# one Fable subagent per batches/bNN.txt -> verdicts/bNN.json (repeats: verdicts/bNN_r2.json)
python3 -I code/check_verdicts.py $E/judge-check-out-of-english-2026-12
python3 -I code/analyze.py $E/english-recognisers-2026-12 $E/judge-check-out-of-english-2026-12 .
```

`DROPPED_JSON` is `eval/2026-12-answer-key-check/dropped.json` at 174be47 (branch eval/answer-key-check-2026-12, PR #114),
identical to #117's `answer-key-dropped.json`. `languages.json` is #107's (on main), the file #117 used.
