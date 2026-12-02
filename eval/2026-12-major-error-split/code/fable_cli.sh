#!/bin/zsh
# fable_cli.sh BATCH_DIR [PREFIX]: the Fable confirmation without an interactive session. For every
# BATCH_DIR/<PREFIX>batch-<k>.json that has no .verdicts.json yet, one `claude -p` run on model fable with
# fable_batches.py's brief (BATCH_DIR/INSTRUCTIONS.txt), allowed only to read the batch and write its verdict file.
# In this eval the same brief ran as Claude Code subagents (Agent tool, model fable); this script is for reruns.
set -e
B=${1:A}; P=${2:-}
for f in $B/${P}batch-<->.json(N); do
  v=${f%.json}.verdicts.json
  [[ -s $v ]] && continue
  ( cd $B && claude -p --model fable --permission-mode acceptEdits --allowedTools "Read Write" -- \
      "Read $B/INSTRUCTIONS.txt and follow it exactly for the batch file $f. Write your verdicts to $v. Do not read or write any other files. Reply with only the counts of name_only and meaning." ) &
done
wait
for f in $B/${P}batch-<->.json(N); do [[ -s ${f%.json}.verdicts.json ]] || { echo "missing verdicts for $f"; exit 1; }; done
