#!/bin/zsh
# capture.py from the work folder (audio/ in it). Keys in this subshell only, never printed: Azure standard streaming
# (Lithos-Speech, eastus) and MAI (Lithos-Speech-eus2, eastus2). PYTHON: a Python with azure-cognitiveservices-speech,
# numpy and soundfile.
C=${0:A:h}
export AZURE_KEY=$(az cognitiveservices account keys list -n Lithos-Speech -g lithos-winaudio-rg --query key1 -o tsv)
export AZURE_MAI_KEY=$(az cognitiveservices account keys list -n Lithos-Speech-eus2 -g lithos-winaudio-rg --query key1 -o tsv)
exec ${PYTHON:-python3} -I $C/capture.py audio rec "$@"
