# Live Translation's per-direction cutting on two-person conversations (Lithos Talk), December 2026

Live Translation cuts each direction its own way for a listener on a phone: breath-group phrases, the boundary
cutter's pieces, the room's "cut at a breath when long" rule, or whole sentences (its `shared/room-cutting.ts`
`directionCutting`, a Faster room's phones). Those tables were tuned on long single-speaker recordings. Lithos Talk
translates conversations. **Question:** in Talk's streamed directions (a speaker heard by Azure or MAI with partial
words), does Live Translation's per-direction cutting beat what Talk does today (whole sentences; MAI's own boundary
cutter for Spanish and French into English), on conversation-style audio?

**Answer: not as a whole.** The cutting brings a turn's first translated words 1.3-2.9 s sooner out of English (p50
6.6-7.8 s → 4.9-6.0 s) and 3.6-6.2 s sooner into English from Vietnamese and Arabic, but the judge marks every cut
direction down. Out of English into Spanish, French and Arabic the loss is 3-5 points with intervals that include no
loss; into German, Vietnamese and Korean it is 5.5-11.5 points; into English 11-19 points (Spanish and French into
English, which MAI's own cutter already cuts today: breath groups 10-11 points below it, and no sooner). By the
evidence: switch on **en→es, en→fr, en→ar** (`TALK_ROOM_CUTTING=en-es,en-fr,en-ar`), keep the rest as today.

Server: lithsec/lithos-server branch `feat/talk-room-cutting` (`src/talkcutting.ts`, the plan's `cutting`, behind
`TALK_ROOM_CUTTING`). App: lithsec/lithos-translate-personal branch `feat/talk-room-cutting` (`RoutePlan.Cutting`,
`FastPhrases.BreathCutter`, `CutOptions`, `StandardTranslateSession.planCut`). Every number is in
[`results.json`](results.json) (per turn and grading round too); the full table is [`results.md`](results.md).

## The mapping (what the plan says per direction)

Talk's directions are Live Translation's phones in a Faster room (a person listening on a phone or headset, where the
first words matter and a piece said can't be taken back), in its order:

| Live Translation's phones | Talk runs | Directions here |
|---|---|---|
| complete thoughts (THOUGHT_DIRECTIONS) | Live Translation's own fallback without Gemma on Bedrock (the row below that applies) | en→de, en→ko (de→en: whole sentences, German is never cut) |
| breath-group phrases (`fastPhrasePair`) | breath groups (`BreathCutter`: Live Translation's ClauseStreamer rule and numbers) | es→en, fr→en |
| the boundary cutter's pieces on the phones' own lane (`phonePiecesPair`: CLAUSE_CUT) | "pieces": a good mark from 2 s, any by 5 s, 4 words at least | en→es, en→fr |
| the room cutter (BOUNDARY_CUT, open-clause guard; CLAUSE_CUT while the voice is about to run dry) | "room rule": 6 s / 8 s, 2 s for a sentence that starts with under 3 s left to say | en→vi, en→ar, vi→en, ar→en, (en→de, en→ko) |
| never cut (verb-final, German) | whole sentences | ko→en, de→en |

## How it was run

- **Conversations.** `code/build_conversations.py`: FLEURS test (read Wikipedia sentences, real voices, CC-BY 4.0),
  for each pair en↔es, fr, de, ko, vi, ar, two conversations. The two people alternate; each has five turns of 1-3
  sentences and one monologue turn of 4 sentences (12 turns, 26 sentences per conversation; 144 turns, 312 sentences
  in all). Each utterance is trimmed and levelled as a phone's mic would (speech RMS 0.05: FLEURS' English is ~30 dB
  quieter than the others). Pauses: 0.4-1.0 s between a turn's sentences, 0.15-0.35 s for 30% of them (a run-on
  speaker); 0.6-1.4 s between turns. Each person's stream is their own turns with silence while the other talks: what
  Talk's own hub for a direction hears (hands-free Talk, Pair). [`ids.json`](ids.json) lists every turn's FLEURS ids.
- **Hearing, as Talk hears.** `code/capture.py`: each person's stream at real time, 100 ms chunks through Talk's mic
  gate (0.5 s pre-roll, 1 s hangover), to the recogniser the server's automatic plan names: Azure standard streaming
  for en and de (Lithos-Speech), MAI-Transcribe-2-Streaming pinned to the locale for es, fr, ko, vi, ar
  (Lithos-Speech-eus2); Talk's segmentation (Time, 300 ms en/es/de/ar, 500 fr, 450 ko/vi; forced cut 20 s). Every
  partial and final with its arrival time. Soniox, which the plan picks for es/fr/vi/ar in production when its switch
  is on, was not run.
- **Cutting: the app's own code.** `code/Drive.swift`, compiled with the app branch's `FastPhrases.swift`, drives the
  cutters as `AzureStreamHub` and `StandardTranslateSession` do: the hub's energy track (breaths), its 300 ms quiet
  gate, its clock, partials with their audio window (MAI's untimed ones as `untimedSpan`), finals. Two things are
  modelled: a piece's `/v1/speak` takes 1.2 s (breath groups hold the rest until it is back), and the voice says 330 ms
  a word (the room rule's dry-voice choice).
- **Arms.** whole sentences; today (MAI's 6 s / 8 s cutter for es/fr→en, as `BOUNDARY_CUTTER` runs it on mai-gemma;
  whole sentences elsewhere); the plan's cut; and the pieces' rule (2 s) as an alternative where the plan says breath
  groups or the room rule.
- **Translation: the server's own code** (`code/replay.ts`, lithos-server branch `feat/talk-room-cutting`): whole
  sentences by the plan's sentence translator (Gemma 4 31B on Bedrock; gpt-6-sol on Foundry for vi→en); pieces through
  `phraseTranslate` with the app's `{soFar, spoken}` and 3-sentence context, by the plan's piece translator
  (`talkPieceTranslator`: sol on Foundry for es/fr→en, Gemma elsewhere; today's cutter by its route's own rule),
  strictly in order as the app's pipeline does. A unit's text is there at max(its cut, the previous unit's text) + its
  calls' own duration.
- **Judge.** `gemini-flash-latest`, blind (each turn's arms shuffled, identical outputs graded once), temperature 0,
  the turn's FLEURS transcript as source; accuracy 0-100 as a listener hears it (the pieces joined) and critical
  errors. Two rounds under different shuffles; the tables give their mean (rounds within about a point of each other).
  "vs today" is the paired difference over the direction's 12 turns, with a 95% bootstrap interval.
- **Metrics.** First words: a turn's first word (FLEURS timing) to its first translated text (the voice adds its own
  start, the same for every arm). Word lag: a word's end to its unit's text. Pieces per turn. Mid-clause cuts: a cut
  whose last word carries no clause punctuation in the recogniser's final and isn't followed by a clause word
  (Talk's lists for en/es/fr/de; punctuation alone for ko/vi/ar, so those read high).

## Results (mean of two rounds)

Out of English:

| direction | arm | accuracy | vs today (95% CI) | first words p50 / p90 s | pieces / turn |
|---|---|---|---|---|---|
| en→es | whole sentences (today) | 74.8 | | 7.81 / 9.63 | 3.92 |
| en→es | **pieces (plan)** | 71.6 | −3.2 (−9.8 to +3.5) | 5.49 / 6.32 | 7.0 |
| en→fr | whole sentences (today) | 85.4 | | 7.77 / 9.33 | 4.25 |
| en→fr | **pieces (plan)** | 80.5 | −5.0 (−14.0 to +2.8) | 4.89 / 5.64 | 6.75 |
| en→ar | whole sentences (today) | 73.6 | | 7.83 / 10.0 | 5.42 |
| en→ar | **room rule (plan)** | 70.5 | −3.1 (−6.8 to +0.8) | 5.40 / 6.81 | 7.75 |
| en→ar | pieces | 71.0 | −2.5 (−7.0 to +2.7) | 5.26 / 6.77 | 7.83 |
| en→vi | whole sentences (today) | 73.3 | | 6.58 / 10.11 | 5.83 |
| en→vi | **room rule (plan)** | 67.8 | −5.5 (−9.9 to −1.6) | 5.30 / 5.65 | 7.83 |
| en→de | whole sentences (today) | 79.1 | | 7.77 / 9.26 | 3.5 |
| en→de | **room rule (plan; LT: complete thoughts)** | 71.9 | −7.2 (−12.5 to −2.0) | 6.03 / 6.51 | 5.83 |
| en→ko | whole sentences (today) | 88.7 | | 7.71 / 9.80 | 2.5 |
| en→ko | **room rule (plan; LT: complete thoughts)** | 77.2 | −11.5 (−19.9 to −2.0) | 5.89 / 6.67 | 4.5 |
| en→ko | pieces | 74.1 | −14.6 (−24.8 to −2.3) | 5.87 / 6.76 | 5.25 |

Into English:

| direction | arm | accuracy | vs today (95% CI) | first words p50 / p90 s | pieces / turn |
|---|---|---|---|---|---|
| es→en | whole sentences | 89.0 | +7.1 (+3.2 to +11.1) | 9.44 / 12.78 | 3.75 |
| es→en | today's cutter (MAI, 6 s) | 81.9 | | 3.88 / 6.35 | 6.67 |
| es→en | **breath groups (plan)** | 71.8 | −10.2 (−17.7 to −3.1) | 5.06 / 5.57 | 11.17 |
| es→en | pieces | 75.7 | −6.2 (−13.0 to −0.9) | 4.00 / 5.75 | 9.17 |
| fr→en | whole sentences | 92.0 | +8.2 (+2.8 to +14.9) | 9.48 / 14.37 | 2.25 |
| fr→en | today's cutter (MAI, 6 s) | 83.8 | | 2.50 / 7.48 | 5.08 |
| fr→en | **breath groups (plan)** | 72.5 | −11.2 (−19.5 to −1.5) | 3.62 / 5.19 | 9.5 |
| fr→en | pieces | 81.2 | −2.6 (−11.3 to +6.3) | 3.46 / 4.69 | 7.17 |
| vi→en | whole sentences (today) | 76.7 | | 7.40 / 13.41 | 5.92 |
| vi→en | **room rule (plan)** | 65.3 | −11.4 (−18.8 to −5.7) | 3.79 / 4.95 | 9.42 |
| ar→en | whole sentences (today) | 91.1 | | 9.41 / 15.15 | 2.58 |
| ar→en | **room rule (plan)** | 71.9 | −19.2 (−30.9 to −6.2) | 3.26 / 5.86 | 8.17 |
| ko→en | whole sentences (today, plan) | 95.1 | | 10.74 / 13.26 | 2.17 |
| de→en | whole sentences (today, plan; LT: complete thoughts) | 78.6 | | 11.74 / 14.99 | 5.67 |

Word lag, critical errors and mid-clause cuts per arm are in [`results.md`](results.md).

## Reading

- **Out of English into Spanish, French and Arabic the cutting is close.** 3-5 points below whole sentences, intervals
  that include no loss, for a turn's first words 2.3-2.9 s sooner at the median and 3.2-3.7 s sooner at p90. That
  is the trade Live Translation's tables make, and it holds on conversation.
- **Into German, Vietnamese and Korean it is not.** 5.5-11.5 points with intervals that exclude no loss. German and
  Korean are where Live Translation runs complete thoughts; Talk's fallback (the room rule) doesn't replace them.
- **Into English every cut loses 10-19 points**: vi→en and ar→en against whole sentences, and breath groups 10-11
  against MAI's 6 s cutter that Talk runs for es/fr→en today (first words no sooner: 5.1 against 3.9 s, 3.6 against
  2.5 s). MAI ends a sentence only at a long pause or its 20 s cut, so a turn's sentences come as long
  partials, and breath groups cut them into 9-11 pieces a turn. The pieces' 2 s rule is better than breath groups
  into English here (es→en 75.7, fr→en 81.2), still below today's cutter.
- **Today's own cutter costs something too:** MAI's es/fr→en cutter is 7-8 points below whole sentences (intervals
  exclude no loss) for first words 5.6-7.0 s sooner. Not changed here; worth a look of its own.
- The room rule cut much like the pieces' rule: in conversation the voice is usually idle when a turn starts, so
  the dry-voice rule picks CLAUSE_CUT.

## Which directions to switch on

`TALK_ROOM_CUTTING=en-es,en-fr,en-ar`. Everything else stays as today (the plan says nothing, so the app does what it
did). Not measured here and not proposed: English into Portuguese, Khmer, Lao and Haitian Creole (pieces in the
tables), every other direction, and any Soniox-heard conversation.

## Complete thoughts in Talk: the next step, not done here

Live Translation runs complete thoughts (CT) for en-de, en-hi, en-tr, de-en, tr-en, en-ko, ja-en, fa-en (and en-ur,
en-ta for run-on speakers) with a Gemma decision loop on the device. In Talk the phone has no Bedrock key, so each
decision would go through the server (the retired `/v1/org/thought`, brought back for Talk). From
`../2026-10-complete-thought-endpointing`: CT (b) makes 14-17 Gemma calls a sentence, about 2.1 M input tokens an hour
of speech (~$0.60 an hour of speech at Talk's Gemma price, against $0.02 for its sentences), each check ~290 ms on
Bedrock plus the phone's round trip, two agreeing checks to commit; up to 120 Worker requests a minute per speaker.
It is feasible, but it needs the endpoint, a Swift port of the decision loop (`thought-stream.ts`) and the prompts
kept in step, and here the fallback it would replace already loses 7-12 points in its two Talk directions. Measure
CT on these conversations first (the harness takes a new arm).

## Caveats

- FLEURS sentences are read, long (9.6 s on average) and not conversational; real turns are shorter, so whole
  sentences would wait less and the cutting would gain less. The two-person structure, pauses and turn lengths are
  simulated by concatenation.
- 12 turns per direction (two conversations): the intervals are wide. One judge model, two rounds; the source
  transcript as reference, no reference translation.
- Text time only: no voice. Talk's voice pacing, catch-up and the listener hearing pieces back to back aren't graded.
- MAI, not Soniox, heard es/fr/vi/ar (the plan picks Soniox there when its switch is on). Clean studio audio.

## Cost

About $3-4 of the $15 budget: Azure streaming 32 min and MAI 23 min of audio sent; Gemma 4 on Bedrock 0.53 M in /
0.02 M out tokens; gpt-6-sol on Foundry 0.29 M / 0.02 M; Gemini Flash two rounds of 69 k / 74 k. Three streams at a
time per resource.

## Running it

Work outside the repository (audio, transcripts and translations are never committed); `code/` has every step:

```bash
python -I code/build_conversations.py FLEURS_DATA audio 2      # FLEURS test folders with set.json, 16 kHz WAV
PYTHON=... code/capture.sh                                      # rec/: partials and finals, real time
xcrun swiftc -parse-as-library -O -o drive APP/LithosSpike/FastPhrases.swift code/Drive.swift
SERVER_SRC=SERVER/src code/run_all.sh                           # cuts/ (drive) and rep/ (replay.ts)
python -I code/judge.py . judge.json && ROUND=2 python -I code/judge.py . judge2.json
python -I code/analyze.py . judge.json,judge2.json OUT
```
