#!/bin/zsh
# replay.ts from the work folder, 3 streams at a time ("CUTS TARGET OUT" lines on stdin). Keys in this subshell only,
# never printed: Bedrock (the lithos-evals profile) and the Foundry eval deployment (Lithos-foundry). SERVER_SRC: a
# lithos-server checkout's src (branch feat/talk-room-cutting). tsx installed in the work folder.
C=${0:A:h}
eval "$(aws configure export-credentials --profile lithos-evals --format env)"
export FOUNDRY_KEY=$(az cognitiveservices account keys list -n Lithos-foundry -g lithos-winaudio-rg --query key1 -o tsv 2>/dev/null)
export FOUNDRY_ENDPOINT=https://lithos-foundry.cognitiveservices.azure.com
export FOUNDRY_DEPLOYMENT=gpt-6-sol-us
export FOUNDRY_MAX=1
export SERVER_SRC=${SERVER_SRC:-$HOME/dev/lithos-server/src}
xargs -P 3 -L 1 ./node_modules/.bin/tsx $C/replay.ts 2>&1 | grep -v "^\s*at "
