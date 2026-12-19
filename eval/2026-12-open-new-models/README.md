# New open models against the stack's, and live hearing on a GPU (2026-12)

**Questions.** (1) Do two translation models published since the last round, **Index-Translate 9B** (IndexTeam,
Apache 2.0) and **PLaMo 3 Translate 31B** (PFN, PLaMo Community License), translate better than the stack's
**Gemma 4 31B** and **Hy-MT2 7B**? (2) Does **Nemotron 3.5 Transcribe 30B-A4B** (NVIDIA, OpenMDW-1.1) hear better than
the stack's Whisper large-v3 and Omnilingual? (3) Do the branch's new engines work on a real GPU: **krama** (Khmer)
and **FastConformer Lao** as live hearing in simultaneous rooms, and **Fatiman** (Haitian voice)? Asked by the
owner, 2026-12-19; Haitian, Khmer, Lao, Portuguese, Spanish, English and French named as the languages that matter.

## Answers

1. **No new translator beats Gemma 4 overall; keep it.** Over the 15 languages all four cover, blind adequacy (1-5)
   out of English: Gemma 4.78, PLaMo 4.73, Index 4.54, Hy-MT2 4.48; into English: Gemma 4.47, Index 4.41, PLaMo
   4.27, Hy-MT2 4.18. COMET-22 agrees (out of English Gemma 87.2, PLaMo 87.2, Index 85.8, Hy-MT2 84.3; into English
   88.4, 88.1, 87.8, 87.4). In the seven named languages every one of them is at 4.6-5.0 except as below; none is
   clearly ahead of Gemma in any of them.
   - **Index-Translate 9B** is level with Gemma in most directions and far faster (900 sentences in 16 s batched on
     one RTX PRO 6000, against Gemma's 1.2 s median a call), but **writes Cebuano when asked for Tagalog**
     (en→tl 1.44, 96% major errors) and is weaker out of English into Swahili (3.88 against 4.56) and Lao (4.08
     against 4.36). Apache 2.0, so allowed in the commercial edition. Worth keeping in view as a faster, permissive
     second line; not a replacement.
   - **PLaMo 3 Translate 31B** is the best out of English by major errors (5.3% against Gemma's 10.2%) but weak into
     English from Urdu (3.36, 40% major), Khmer (3.24, 44%), Hindi and Persian, and has **no Haitian, Lao or
     Romanian**. Its licence is non-commercial (commercial use needs registration under a revenue cap): not for the
     commercial edition. No reason to add it.
2. **One routing fix, from the same grades: English → Khmer should go to Hy-MT2 first, not Gemma.** Gemma (first in
   `[km] translator` today) scored 4.04 with **60% major errors**: it leaves English phrases untranslated ("...
   ដូចជាទ្វីបមួយដោយឡែក when it comes to wildlife។") and slips Burmese letters into Khmer words (ဓ). Hy-MT2 scored
   4.52 with 4%, Index 4.44 with 4%. **Done (owner, 2026-12-19):** `[km] translator = "hymt"` (MADLAD if it
   fails); the chain must end in a local translator, so Gemma is no longer in it.
3. **Nemotron 3.5 Transcribe does not beat the stack's recognisers on FLEURS** (see [Recognition](#recognition)).
   By default it writes numbers as words ("quince de agosto de mil novecientos cuarenta"). With the card's
   written-form prompt it is ahead of Whisper large-v3 only in Japanese (2.0% against 3.8%) and Italian (0.5
   against 0.7, noise), level in English, and behind in the other 13 languages it shares with the stack: e.g.
   Spanish 2.3 against 0.3, Korean 6.3 against 1.9, Tagalog 7.9 against 3.7. In Hindi (10.0%) and Bengali (3.8%) it is
   behind Omnilingual 7B (2.7, 2.8); the stack's 300M has 4.9 and 3.9 there (a separate finding: **the 7B hears
   Hindi much better than the 300M the stack uses**). 34B parameters for that: no change.
4. **The branch's engines work on a GPU.** Fatiman loaded on CUDA (batch engine, 16 slots) and spoke every Haitian
   piece. krama and FastConformer Lao served live rooms; recognition and lag:
   - **Khmer: krama hears about as well as the stack does today.** Offline, per sentence, Omnilingual 7B (the
     stack's Khmer recogniser) is best at 7.0% CER, krama 9.0%, the 300M 11.8%; in the live room krama heard 11.6%
     against the 7B's 12.6% (the 7B's turns had three forced cuts). It does **not**
     bring the first audio sooner on read speech: 13.8 s against 6.1 s without live hearing, because the room
     uses only krama's `final` messages (after a 0.5 s pause or its 12 s cap), while the stack's own simultaneous
     mode commits words before the sentence ends. Using krama's `committed` text is the next step.
   - **Lao: FastConformer is faster but much less accurate**: 90th-percentile input-to-audio 7.3 s against 15.0 s,
     first audio 7.3 s against 10.3 s, but heard 19.8% CER against Omnilingual 7B's 11.6% (offline 18.4% against
     12.7%). The same trade-off Live Translation measured.
   - krama sometimes sends a fragment of one letter (0.3 s, "អ"), which becomes a one-word translation ("A").
5. **One bug found and fixed on the branch:** `services/lao-stt/export_onnx.py` moved its decoder from the system temp
   directory into the model directory with `os.replace`, which fails across filesystems (a pod's container disk and
   its `/workspace` volume: `OSError: [Errno 18] Invalid cross-device link`), so `prepare-live-stt.sh` could not
   build FastConformer Lao on RunPod. Now `shutil.move`.

## Translation

450 sentences: the first 25 FLEURS test ids per language (test.tsv order) that have an English FLEURS text, in 17
languages, plus Haitian from FLORES-200 devtest lines 1-25 (FLEURS has no Haitian). Both directions, text only: into
English translates the reference text itself (no recogniser). One sentence per call, no context, greedy.

- **gemma**: Gemma 4 31B 4-bit (`google/gemma-4-31B-it-qat-w4a16-ct`) under vLLM 0.31 started by
  `scripts/start-llmmt.sh`, called through `server/engines/llmmt.py` (the stack's prompt and request).
- **hymt**: Hy-MT2 7B NF4 (`scripts/prepare-mt.sh`), through `server/engines/hymt.py`.
- **index**: `IndexTeam/Index-Translate-9B`, vLLM 0.35 offline, the card's unconstrained prompt (Chinese language
  names), thinking off.
- **plamo**: `pfnet/plamo-3-translate-31b-FP8`, vLLM 0.35 offline, the card's chat template (PFML3) with
  `source_lang` and `target_lang`. No ht, lo or ro (outside its 53 languages).

**Grading.** Blind, by Claude Fable 5.2 (the owner's choice of judge for this round), six judges of six directions
each, with the rubric of `../2026-12-talk-translators` (adequacy and fluency 1-5, major error): per item the
candidates shuffled under letters with a per-item seed, the key kept apart (`results/judge-key.json`), names never
shown. Plus COMET-22 (`Unbabel/wmt22-comet-da`) against the same references, as a check that does not depend on
the judge. Hy-MT2 does not cover Swahili, Lao, Romanian or Haitian (its 1.00s there are no translation); the stack
does not send those directions to it.

Adequacy (1-5, blind) / COMET-22; **bold** = what the stack uses today for the direction (first in the chain):

| | out of English | | | | into English | | | |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| | gemma | hymt | index | plamo | gemma | hymt | index | plamo |
| es | **4.84** / 86.0 | 4.92 / 87.1 | 4.84 / 86.4 | 4.92 / 86.2 | 4.76 / 87.3 | **4.60** / 87.0 | 4.72 / 87.3 | 4.68 / 87.1 |
| fr | **4.84** / 89.6 | 4.88 / 90.0 | 4.92 / 90.3 | 4.96 / 90.0 | 4.84 / 90.1 | **4.80** / 90.0 | 4.84 / 89.9 | 4.92 / 90.4 |
| pt | **4.88** / 89.7 | 4.84 / 90.2 | 4.96 / 90.5 | 4.96 / 89.6 | 4.76 / 90.1 | **4.68** / 89.7 | 4.64 / 89.9 | 4.68 / 89.9 |
| zh | **4.84** / 88.4 | 4.72 / 88.5 | 4.84 / 89.4 | 4.92 / 88.8 | **4.48** / 86.6 | 4.44 / 86.3 | 4.52 / 86.2 | 4.48 / 85.7 |
| ja | **4.84** / 92.5 | 4.88 / 92.6 | 4.96 / 92.8 | 4.92 / 92.5 | **4.60** / 88.8 | 4.64 / 88.3 | 4.60 / 88.6 | 4.76 / 89.6 |
| ko | **4.92** / 89.6 | 4.68 / 90.1 | 4.84 / 90.1 | 4.88 / 89.8 | **4.64** / 89.2 | 4.40 / 88.6 | 4.60 / 89.0 | 4.60 / 89.0 |
| vi | **4.84** / 89.6 | 4.48 / 89.4 | 4.76 / 90.3 | 4.76 / 89.8 | **4.48** / 88.1 | 4.36 / 87.4 | 4.52 / 88.0 | 4.52 / 87.5 |
| ar | **4.92** / 88.2 | 4.64 / 87.4 | 4.88 / 87.8 | 4.92 / 87.2 | **4.48** / 88.2 | 4.28 / 88.0 | 4.44 / 88.4 | 4.44 / 88.4 |
| fa | **4.88** / 89.5 | 4.68 / 89.1 | 4.76 / 88.8 | 4.56 / 87.7 | **4.56** / 89.0 | 4.04 / 88.2 | 4.60 / 88.9 | 4.20 / 88.8 |
| hi | **5.00** / 81.7 | 4.64 / 79.7 | 4.92 / 81.3 | 4.84 / 81.3 | **4.52** / 89.4 | 4.04 / 88.1 | 4.44 / 89.3 | 4.08 / 89.0 |
| ur | **4.88** / 84.2 | 4.68 / 83.7 | 4.84 / 82.8 | 4.48 / 83.4 | **4.12** / 88.3 | 3.92 / 87.6 | 4.16 / 87.8 | 3.36 / 85.3 |
| bn | **4.72** / 87.3 | 4.80 / 88.1 | 4.88 / 88.3 | 4.80 / 88.4 | **4.24** / 89.0 | 3.84 / 88.1 | 4.12 / 88.1 | 3.88 / 88.1 |
| sw | **4.56** / 84.1 | - | 3.88 / 84.4 | 4.48 / 85.0 | **4.24** / 86.7 | - | 3.68 / 84.8 | 4.00 / 85.8 |
| km | **4.04** / 83.1 | 4.52 / 84.6 | 4.44 / 84.0 | 4.00 / 82.8 | 3.88 / 88.2 | **3.80** / 87.9 | 3.92 / 87.8 | 3.24 / 85.8 |
| lo | **4.36** / 86.7 | - | 4.08 / 87.1 | - | **4.32** / 89.4 | - | 3.96 / 88.2 | - |
| ro | 4.72 / 90.5 | - | 4.84 / 92.4 | - | 4.84 / 88.9 | - | 4.80 / 89.2 | - |
| tl | **4.64** / 84.2 | 4.80 / 87.0 | 1.44 / 60.5 | 4.48 / 85.3 | **4.40** / 87.5 | 4.36 / 87.4 | 4.36 / 87.9 | 4.16 / 87.0 |
| ht | **4.88** / 68.7 | - | 4.76 / 66.6 | - | **4.52** / 83.0 | - | 4.16 / 82.6 | - |

Romanian goes to MADLAD in the stack today (not measured here). Major-error share, averaged over languages: out of
English Gemma 10.2%, Index 10.2%, PLaMo 5.3% (15 languages), Hy-MT2 24.4% (with its four uncovered languages);
into English Gemma 4.4%, Index 7.1%, PLaMo 13.1%, Hy-MT2 22.2%. Per direction in `results/judge_results.json`
and `results/mt_scores.json` (COMET and chrF++).

## Recognition

20 FLEURS test clips per language (`../2026-12-hearing-all-languages/code/fetch.py`), each whole clip one call. CER
after `../2026-12-hearing-all-languages/code/cer.py`'s normalisation (WER beside it where words are spaced).

CER % (bold = the stack's recogniser today):

| | whisper | omni | omni7b | krama | fclao | nemotron | nemotronw |
|---|---:|---:|---:|---:|---:|---:|---:|
| en | **2.5** |  |  |  |  | 4.4 | 2.5 |
| es | **0.3** |  |  |  |  | 3.1 | 2.3 |
| fr | **2.8** |  |  |  |  | 3.8 | 4.3 |
| pt | **1.8** |  |  |  |  | 4.5 | 3.8 |
| it | **0.7** |  |  |  |  | 3.2 | 0.5 |
| de | **0.8** |  |  |  |  | 3.4 | 4.0 |
| ru | **1.1** |  |  |  |  | 3.5 | 1.8 |
| uk | **2.4** |  |  |  |  | 4.8 | 5.4 |
| zh | **7.0** |  |  |  |  | 7.3 | 8.1 |
| ja | **3.8** |  |  |  |  | 3.3 | 2.0 |
| ko | **1.9** |  |  |  |  | 6.5 | 6.3 |
| vi | **3.3** |  |  |  |  | 5.0 | 4.1 |
| ar | **4.4** |  |  |  |  | 5.7 | 4.6 |
| id | **2.3** |  |  |  |  | 6.7 | 6.2 |
| tr | **2.0** |  |  |  |  | 2.8 | 2.6 |
| bn | 36.8 | **3.9** | 2.8 |  |  | 3.5 | 3.8 |
| hi | 10.1 | **4.9** | 2.7 |  |  | 9.8 | 10.0 |
| tl | **3.7** |  |  |  |  | 8.1 | 7.9 |
| km |  | 11.8 | **7.0** | 9.0 |  |  |  |
| lo |  | 17.5 | **12.7** |  | 18.4 |  |  |

- **whisper**: faster-whisper large-v3 at `languages.toml`'s revision, float16, through `server/engines/whisper.py`.
- **omni / omni7b**: Omnilingual 300M / 7B through `server/engines/omnilingual.py` (the stack hears bn, hi with
  the 300M, km and lo with the 7B).
- **krama, fclao**: the services as `scripts/run.sh` starts them, through `server/engines/live_stt.py`'s whole-clip
  path (`transcribe`: audio, flush, finals joined).
- **nemotron**: Transformers (from source, 5.28.0.dev0), BF16, the card's default transcription request; **nemotronw**:
  the card's "readable text" prompt plus its "Write numbers in their standard written form." Nemotron has no ht,
  km or lo. FLEURS has no Haitian, so Haitian recognition is not measured.

## Live rooms (the branch's stack)

`code/live.sh`: the branch's `scripts/run.sh` with `LANGS=SRCS=en,km,lo,ht`, `FATIMAN=1`, `OMNI_LARGE=1`; one room
per direction in simultaneous mode (`stream=1`), one clip each streamed at real time by `../tools/pace.py`: 10 FLEURS
sentences with 1.5 s gaps (km 182 s, lo 138 s, en 106 s). Run A as is (live hearing on); run B with `LIVE_STT=0`
(the stack before this branch: Omnilingual 7B's turns). Gemma's server was not running, so km→en and lo→en went to
Hy-MT2 (the chains' second line) in both runs. Lag from `../tools/lag.py --wav`; "heard" CER from the rooms' own
`input` text against the clip's FLEURS text.

| | first audio | final lag | input→audio p50 / p90 | voice backlog max | heard CER |
|---|---:|---:|---:|---:|---:|
| km→en, A (krama) | 13.8 s | 10.4 s | 1.7 / 7.6 s | 11.1 s | 11.6% |
| km→en, B (Omnilingual 7B) | 6.1 s | 8.0 s | 1.9 / 6.6 s | 11.6 s | 12.6% |
| lo→en, A (FastConformer) | 7.3 s | 7.8 s | 1.8 / 7.3 s | 13.6 s | 19.8% |
| lo→en, B (Omnilingual 7B) | 10.3 s | 7.0 s | 3.2 / 15.0 s | 17.5 s | 11.6% |
| en→ht, A (Fatiman) | | 17.3 s | 1.4 / 3.9 s | 5.2 s | |
| en→ht, B (Fatiman) | | 17.4 s | 1.5 / 4.5 s | 6.8 s | |

One clip per run: differences of a second or two are noise. B cut three Khmer turns at the 15 s limit ("forced cut");
A none (krama cuts its own utterances).

## Limits

- 25 sentences a direction and one judge per direction; differences under ~0.2 adequacy are noise. Judged by Claude
  Fable 5.2, not the Gemini judge of the earlier rounds: not comparable with their numbers. COMET-22's encoder was
  not trained on Haitian, so ht's COMET is less reliable than its adequacy.
- Text only: into English here leaves out recognition errors.
- Read speech (FLEURS, FLORES). Recognition 20 clips a language.
- The live runs are one clip each, with Hy-MT2 instead of Gemma behind km and lo.

## Setup and cost

RunPod secure cloud, one RTX PRO 6000 Blackwell Server Edition 96 GB (48 vCPUs), US-PA-1, image
`ghcr.io/lithsec/translation-open-stack:2026.11.05` with the branch's tracked files copied to `/workspace/tos`
(`code/setup.sh`). Pod `fvd9o8qku6hp4g`, $2.69/h, 19:11-20:32 UTC, about $3.64. Gemma's vLLM failed once at start when another process
took GPU memory during its profiling (an artefact of starting jobs together here); restarted with `GEMMA_GB=44`.
Judging: Claude subagents, no API spend.

## Files

- `code/items.py`: the sentence list (`ids.json` keeps the ids; the texts are rebuilt from FLEURS and FLORES).
- `code/mt_stack.py`, `code/mt_new.py`: the translators. `code/packets.py`, `code/tally.py`: blind packets and
  unblinding. `code/score_mt.py`: COMET-22 and chrF++. `code/grade.py`: the Gemini grader adapted, not used (no key).
- `code/asr_stack.py`, `code/asr_nemotron.py`, `code/asr_live.sh`: recognition; `code/score_asr.py`: CER/WER.
- `code/live.sh`, `code/mkclip.py`: the live rooms.
- `results/`: scores only (no audio, transcripts or translations).
