#!/bin/zsh
# One command for a new heard-English eval in #115's side-by-side format (e.g. eval/english-recognisers-2026-12's
# WORK/judgments-multi.jsonl): collect its major-flagged translations per candidate, Gemini's split, Fable's
# confirmation of every name_only (fable_cli.sh, `claude -p --model fable`), and the rates per candidate.
#   zsh run_heard.sh DATA OUT_DIR JUDGMENTS CAND=DIR [CAND=DIR ...]
# DATA: an off-repo working directory of its own (item texts go there). OUT_DIR: where rates-split.json, labels.json
# and summary.json go, one set "out_of_english_heard_<CAND>" per candidate. CAND=DIR as collect.py heard. Sentences in
# ../answer-key-dropped.json are left out. Uses routing-now.json (re-run code/routing_now.ts first if routing changed).
# Example (english-recognisers):
#   W=~/dev/eval-data/english-recognisers-2026-12; D115=~/dev/eval-data/talk-translators-english-heard-2026-12
#   zsh code/run_heard.sh ~/dev/eval-data/major-error-split-recognisers recognisers $W/judgments-multi.jsonl \
#     azure=$D115 mai=$W/mai sonioxhint=$W/sonioxhint
set -e
E=${0:A:h:h}; DATA=${1:A}; OUT=$2; J=${3:A}; shift 3
mkdir -p $DATA
python3 -I $E/code/collect.py heard $E/routing-now.json $E/answer-key-dropped.json $DATA/flagged-heard.json $J "$@"
( export GEMINI_KEY="$(cat ~/.config/lithos/gemini.key)"; python3 -I $E/code/classify.py $DATA/flagged-heard.json $DATA/verdicts-gemini-heard.jsonl )
python3 -I $E/code/fable_batches.py $DATA/flagged-heard.json $DATA/verdicts-gemini-heard.jsonl $DATA/fable
zsh $E/code/fable_cli.sh $DATA/fable
sets=()
for s in "$@"; do c=${s%%=*}; sets+=("out_of_english_heard_$c=$DATA/flagged-heard.json:$DATA/flagged-heard-counts.json:heard:$c"); done
python3 -I $E/code/combine.py $DATA $OUT $sets
