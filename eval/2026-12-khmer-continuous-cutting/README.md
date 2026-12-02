# Khmer continuous speech: where a turn-by-turn hearer should end a turn (2026-12)

**Question.** Lithos Talk hears Khmer turn by turn in Listen and Walk: the app's turn gate (`TurnRules.swift`,
`longTurns` since lithos-translate PR #161) ends a turn at 0.9 s of quiet, or 0.5 s once the turn passes 8 s, and
cuts at 15 s. A news reader rarely pauses that long, so in one Listen session (Khmer news into English) turns ran
8-11 s and the English ran about 15 s behind the speaker. Which turn-ending rule cuts that lag without losing
accuracy?

**Answer.** On continuous Khmer, **B** ("after 4 s, a 0.5 s pause ends the turn", the same rule with
`longAfterChunks` 80 → 40) was the only variant whose accuracy didn't point down: 78.0 against 76.5 for A
(+1.5, 95% CI −5.0 to +8.0), fewer critical errors (13 against 20) and fewer characters wrong (18.3% against 20.5%).
It took the median age of the speech when its translation was ready from 9.9 s to 8.5 s (p90 16.2 → 14.4 s).
Variants that cut faster (C3, D8, E) saved more (p90 down to 11-12 s) but every one of them scored lower than A by
1.8-5.2 points. With 100 sentences none of the differences is significant: the CIs are about ±7 points. A follow-up
search of the gate's parameters ([below](#follow-up-searching-the-turn-rule-khmer-lao-haitian-creole)) found nothing
better for Khmer. Faster shared rules lost significantly in Lao and Haitian Creole, so those keep today's rule.

| Variant | Sentence end → translation p50 / p90 | Speech age at translation p50 / p90 | → first English audio p50 / p90 | Quality (% of 3) | vs A (95% CI) | Critical | Characters wrong | Pieces / min |
|---|---|---|---|---:|---|---:|---:|---:|
| A: build 67 `longTurns` | 6.2 / 16.0 s | 9.9 / 16.2 s | 10.2 / 16.7 s | 76.5 | | 20 | 20.5% | 5.8 |
| B: 0.5 s pause ends a turn past 4 s | 5.9 / 14.9 s | 8.5 / 14.4 s | 9.7 / 15.3 s | 78.0 | +1.5 (−5.0 to +8.0) | 13 | 18.3% | 7.3 |
| C1: 0.9 s; 0.6 s from 4 s; 0.4 s from 8 s | 5.8 / 13.9 s | 8.7 / 13.8 s | 8.9 / 14.3 s | 73.0 | −3.5 (−9.7 to +2.7) | 25 | 19.0% | 7.1 |
| C3: 0.9 s; 0.5 s from 4 s; 0.4 s from 6 s; 0.3 s from 8 s | 5.2 / 12.4 s | 7.9 / 12.2 s | 8.3 / 12.9 s | 74.7 | −1.8 (−8.7 to +5.0) | 21 | 17.6% | 8.1 |
| D8: B, and at 8 s a cut at the best pause of 6-8 s | 6.2 / 11.4 s | 7.7 / 11.1 s | 8.0 / 11.9 s | 71.3 | −5.2 (−12.5 to +2.3) | 25 | 17.7% | 9.4 |
| E: heard in 0.4 s pieces, translated at a sentence end | 5.0 / 12.5 s | 7.7 / 12.4 s | 7.2 / 13.5 s | 72.2 | −4.3 (−11.2 to +2.3) | 33 | 18.0% | 14.0 heard, 9.1 translated |
| E2: E, each group heard again whole | 6.8 / 14.0 s | 9.1 / 14.0 s | 9.2 / 15.0 s | 75.8 | −0.7 (−8.0 to +6.5) | 22 | 18.4% | 14.0 + 9.1 heard, 9.1 translated |

Lag here is on a simulated clock with every translation taking 2.9 s (sol's median in this run; its time barely
depends on the text but swung with load, 2.6-3.4 s between variants), so the variants differ only by their cutting.
With each call's measured time instead (`results/lag_km.json`) the order is the same and A's p90 is 17.2 s.
"Speech age" is how old each 100 ms of speech is when its translation is ready: the "15 s behind" of the session.

**Khan as a sentence end (E).** Chirp 3 writes `។` far more often than sentences end: 125 khans in A's text for 100
sentences; 129 of E's 277 pieces with text end in one, and only 50 of those (39%) end at a real sentence end
(within 0.5 s). Holding text until a khan therefore mostly flushes at phrase ends, so E behaves like short pieces
with a little joining; it heard nearly as well (18.0%) but translated worst (33 critical errors). Re-hearing each
group whole (E2) recovers most of that but doubles the hearing and gives back most of the lag saving.

**What to ship (owner's rule: no accuracy loss against A).** B for Khmer. It is the only rule tested that didn't
score below A, in two separate gradings (+1.5 here; +0.8 in the follow-up's grading below). Its lag saving is modest:
about 1.4 s at p50 and 1.8 s at p90 of speech age. `longTurns` is shared with Lao, Haitian Creole and Japanese, so B
would be a Khmer-only rule set (below). If the owner accepts a small loss, U (below) saves more: speech age p90
16.2 → 11.9 s, at −2.3 points (CI −9.0 to +4.3). Part of the lag in the session also came from queueing for hearing,
translation and voice (2-3 s per turn for hearing plus translation, and a voice slower than real time). No cutting
rule removes that.

## Follow-up: searching the turn rule (Khmer, Lao, Haitian Creole)

**Free search.** A general gate (`code/gate_search.py`) covers A-D. It has an end-pause schedule by turn length (up
to three steps), the minimum speech before a pause counts (with its hold), a maximum length, and an optional
best-pause window (its length, and whether it picks the longest or the deepest dip). The level rules are the app's,
unchanged. The search ran 4,000 Optuna TPE trials (multi-objective) per language on the tuning clips (the
even-numbered half). The objectives were lag p90 (sentence end → the close of the piece that holds it) and
mid-sentence cuts per sentence. Every distinct front point was then scored again on the unseen clips (the odd half).
The fronts are in `results/fronts.md` (and `results/search/`); this search made no API calls. The unseen clips are
noticeably harder than the tuning ones (A's p90: Khmer 9.3 s tuning, 12.1 s unseen). A first search that maximised
the share of cuts at sentence ends found almost nothing to trade: on news-style speech few cuts land between sentences
whatever the rule (10-30%).

**What the fronts show.** Two settings do most of the work: the cap (`maxChunks`), and a short end pause (0.4 s) once
the turn is long enough. The best-pause window helps Lao most (its front is mostly window rules). The fastest points
cut every 4-5 s.

**Accuracy along the fronts.** Each point went through the same Chirp 3 → sol → Flash path, 2 rounds, graded in one
prompt with A. Haitian Creole has no Chirp 3 locale, so Amazon Transcribe heard it (ht-HT, a stand-in for Omnilingual
7B). Its CMU sentences have no English reference, so the judge graded against the Haitian Creole transcript.

| Language | Rule | Speech age at translation p50 / p90 | Quality (% of 3) | vs A (95% CI) | Critical | Characters wrong | Pieces / min |
|---|---|---|---:|---|---:|---:|---:|
| Khmer | A | 9.9 / 16.2 s | 76.8 | | 18 | 20.5% | 5.8 |
| Khmer | B: 0.5 s from 4 s | 8.5 / 14.4 s | 77.7 | +0.8 (−6.0 to +7.5) | 15 | 18.3% | 7.3 |
| Khmer | U: 0.4 s once 3 s long, 11.5 s cap | 7.4 / 11.9 s | 74.5 | −2.3 (−9.0 to +4.3) | 28 | 17.5% | 9.3 |
| Khmer | F: U with a 5.2 s cap | 6.6 / 8.7 s | 58.3 | **−18.5 (−25.7 to −11.2)** | 47 | 18.5% | 12.0 |
| Lao | A | 8.4 / 13.1 s | 71.2 | | 11 | 13.7% | 7.3 |
| Lao | U | 6.7 / 9.7 s | 62.1 | **−9.1 (−16.5 to −1.3)** | 25 | 13.6% | 11.7 |
| Lao | W: trial 2172 (1.1 s; at 9.2 s cut at the deepest dip of the last 2.7 s) | 8.8 / 12.5 s | 68.5 | −2.7 (−8.9 to +3.7) | 28 | 11.3% | 8.1 |
| Haitian Creole | A | 6.7 / 13.4 s | 62.2 | | 43 | 22.5% | 7.0 |
| Haitian Creole | U | 5.7 / 10.8 s | 53.7 | **−8.5 (−14.8 to −2.5)** | 58 | 24.7% | 9.3 |

(Lag uses the same clock as above, with a fixed 2.9 s translation. U and F come from the Khmer front (U also sits
near the Haitian Creole front); W is a Lao front point.)

**Recommendation.** Use a rule per language, not one for all three:
- Khmer: B. Today's rule with `longAfterChunks` 40 instead of 80, as its own rule set:
  `TurnRules(endQuietChunks: 9, longAfterChunks: 40, longEndQuietChunks: 5, maxChunks: 150, minSpeechChunks: 25, shortHoldChunks: 15)`.
  If a small loss is acceptable, U:
  `TurnRules(endQuietChunks: 4, longAfterChunks: nil, longEndQuietChunks: 4, maxChunks: 115, minSpeechChunks: 30, shortHoldChunks: 12)`.
  Under U a 0.4 s pause ends a turn once the turn, less its closing quiet, is 3 s long; a shorter turn waits 1.2 s;
  the cap is 11.5 s.
- Lao and Haitian Creole: keep `longTurns`. The one shared fast rule (U) lost significantly in both. Lao's best
  alternative (W) lost 2.7 points and its median lag went up. B wasn't graded in either language; on the gate alone
  it adds a third more pieces (Lao 7.3 → 10.1 a minute, Haitian Creole 7.0 → 8.6), and in all three languages more
  pieces have meant lower scores.
- On these clips lag and accuracy traded through one quantity, pieces a minute. No window or schedule found a
  faster rule that kept accuracy, except B in Khmer.

**Live Translation's Chirp relay** (`live-translation` `src/main/providers/chirp-relay.ts`: 700 ms of quiet ends a
piece, 15 s cap, pieces with under 400 ms of speech dropped) uses its own level detector (`vad.ts`), so it was only
approximated here with the app's gate (0.7 s, 15 s cap). Gate-only, sentence end → piece closed p90: Khmer 14.3 s
(A 11.5 s), Lao 7.8 s at 9.6 pieces a minute (A 8.9 s at 7.3), Haitian Creole 10.5 s (A 12.3 s). Don't replace it
on this evidence. For Lao, the language it serves, it already cuts more often than A, and here more pieces lowered
Lao's score. If anything, Lao points toward A-like longer pieces there. Test that on the relay's own detector before
changing it.

## Method

- **Audio** (`code/clips_news.py`, `clips/clips_*.json`): the first 100 FLEURS test sentences of each language
  (as `../2026-12-hearing-all-languages`), each trimmed and levelled as that eval's `pieces_clips.py`, joined in order
  with pauses from one sentence's last loud frame to the next one's first: 0.25-0.6 s (85%) or 0.8-1.2 s (15%),
  measured p10 / p50 / p90 0.30 / 0.44 / 1.03 s. Clips of 47-121 s: Khmer 14 clips, 100 sentences, 21.5 min.
  Read speech: FLEURS readers also pause inside sentences, so 75-90% of every variant's cuts fall inside a sentence.
- **Gate** (`code/gate_sim.py`): the app's `TurnGate` and `GateFloor` (floor cap and guard on) ported to Python;
  every variant is a pure function of the 100 ms chunks' levels and the turn's length. A's pieces are identical to the
  app's own compiled gate (the replay tool of lithos-translate PR #161) on all 39 clips of the three languages.
  C and D follow omni-stt's prior art (`services/omni-stt/server.py`): C is the progressive pause cut (`_need_ms`,
  `CUT_EARLY_S`: the longer a piece runs, the shorter the pause that ends it), in steps rather than a line; D is the
  forced cut at the best pause (`pause_cut`: the longest run of low chunks, then the lowest, then the latest, cut in
  its middle; the rest starts the next turn), with the gate's 100 ms levels in place of Silero's probability (a dip is
  a chunk the gate calls quiet or under half the turn's median loud level).
- **Hearing** (`code/hear_chirp.py`): Chirp 3 (Speech-to-Text v2, `chirp_3`, `km-KH`, location us), each piece one
  request, three at a time, standing in for Omnilingual 7B as in PR #161's replay. E2 joins a group's pieces' audio.
- **Units and timing** (`code/units.py`, `code/lag.py`): a piece's text is ready at its close plus its measured Chirp
  round trip, in order; translations run in order per clip; the voice starts 0.4 s after its text and never before the
  previous unit's voice ends, at 15.6 English characters a second (the session's voice). E flushes held text at a
  khan, `៕`, `?` or `!`, at 6 s of held audio, or when the speaker pauses as long as A's turn end (0.9 s).
- **Translation** (`code/translate.ts`): sol (Foundry `gpt-6-sol-us`, reasoning low) with the server's `speechPrompt`
  and piece context (the speaker's last two pieces and the newest translation), at most two requests at a time.
- **Grading** (`code/judge.py`): Gemini Flash (`gemini-flash-latest`, temperature 0), blind, all seven variants in
  one prompt under letters shuffled per clip and round, two rounds; each variant's units joined as one passage and
  graded per source sentence 0-3 against the English FLEURS reference, with critical errors flagged. Per sentence
  the rounds' mean; differences against A paired by sentence, bootstrap 95% CI.
- **Characters wrong** (`code/score_cer.py`): each clip's text joined against its references joined, normalised as
  `../2026-12-hearing-all-languages/code/cer.py`.

## Files

`results/`: `gate_{km,lo,ht}.json` (each variant's gate alone), `pieces_km.json` (each variant's pieces: chunk range,
close, why), `cer_km.json`, `lag_km_fixed.json` (the table) and `lag_km.json` (measured translation times),
`quality_km.json`, `grades_km.json` (the judge's scores per clip and round), `khan_km.json`; the follow-up's
`fronts.md`, `search/front_*.json`, `tested_rules.json`, `quality_{km_follow,lo,ht}.json`, `grades_{km_follow,lo,ht}.json`,
`cer_{km_follow,lo,ht}.json`, `lag_{km,lo,ht}_fixed.json`. No recognised or
translated text is kept here.

Cost: the variants about $5 (Chirp 3 for 111 minutes of audio about $1.80; sol, about 1,230 calls, about $3; Flash about $0.35). The follow-up about $6.5 (Chirp 3 89 minutes about $1.40; Transcribe 286 streams, 71.5 billed minutes with its 15 s minimum, about $1.70; sol about 1,340 calls, about $3.2; Flash about $0.25).
