#!/bin/bash
# The four translators one after another, three single-flight shards each (so at most 3 calls in flight per provider):
# Gemma (Bedrock, OpenRouter fallback), sol (Foundry, OpenRouter fallback), then terra and gpt-6.2-sol on OpenRouter
# through or_guard.py (reads the balance before each batch; pauses under $8). Keys are read into this process's
# environment only, never printed. Run from the data directory:  bash CODE/run_all.sh CODE
set -e
CODE=$1
export OPENROUTER_KEY=$(grep -o 'sk-or-v1-[A-Za-z0-9]*' "$HOME/Library/Mobile Documents/com~apple~CloudDocs/Lithos/LithosData.txt.txt" | head -1)
export FOUNDRY_KEY=$(az cognitiveservices account keys list -n Lithos-foundry -g lithos-winaudio-rg --query key1 -o tsv)
mkdir -p keys logs
python3 -I -c "import json;json.dump([r['key'] for r in json.load(open('requests.json'))],open('keys/all.json','w'))"
for t in gemma sol; do echo "== $t"; bash work/lane.sh $t keys/all.json; done
python3 -I "$CODE/or_guard.py" . terra keys/all.json 0.002 600 8
python3 -I "$CODE/or_guard.py" . sol62 keys/all.json 0.004 600 8
echo ALL DONE
