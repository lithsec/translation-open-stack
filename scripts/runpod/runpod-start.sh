#!/usr/bin/env bash
# Bring the whole stack up on a RunPod pod, unattended, from the network volume.
# Use it as the pod's start command so a fresh or restarted pod serves by itself:
#
#   bash -c 'bash /workspace/translation-open-stack/scripts/runpod/runpod-start.sh > /workspace/stack.log 2>&1 & exec /start.sh'
#
# Pod: 48 GB GPU (32 GB with MADLAD=3b or fewer languages; 80 GB+ for Gemma 4, see start-llmmt.sh), 80 GB container
# disk, network volume at /workspace, ports 22/tcp and 8790/http. Clients connect
# through RunPod's HTTPS proxy, with the token in an Authorization header:
#
#   wss://<pod-id>-8790.proxy.runpod.net      Authorization: Bearer <token>
#
# Setup, step by step: docs/user-guide.md, "Run on your own RunPod pod". The
# volume folder is /workspace/translation-open-stack by convention (a clone of this repository);
# the Lithos launcher's pods use that path.
#
# The stack has no accounts, so a credential is what keeps strangers off a public
# URL: STACK_SIGNING_KEY (the Lithos server issues short-lived tokens signed with
# it; server/stack_auth.py) and/or a static STACK_TOKEN — pod environment variables, else
# /workspace/.stack-signing-key and /workspace/.stack-token. Without either this
# script refuses to start. The container disk is wiped on every stop, so on the
# stock PyTorch image the Python packages are reinstalled each boot (~3 min);
# the stack's own image (Dockerfile) has them baked in and skips that. Models
# stay on the volume either way.
#
# Several pods may run from one volume at once (docs/user-guide.md, "Several pods on one volume"): each
# logs to /workspace/logs/<pod id>/ (this script's output too: /workspace/stack.log, which the start command
# above names, then only says where), and what is built or downloaded once is built by one pod while the
# others wait (scripts/volume.sh).
#
# STACK_UNTRUSTED_VOLUME=1: untrusted-start.sh instead, for a volume pods of other people write too. STACK_FILL=1:
# fill-volume.sh instead, which puts the models there. STACK_DOWNLOAD=1: untrusted-start.sh, and no volume is needed. Then use the image's own copy of this script, /opt/stack/...
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"          # scripts/runpod
SCRIPTS="$(cd "$DIR/.." && pwd)"               # scripts
ROOT="$(cd "$DIR/../.." && pwd)"               # the repository (/workspace/translation-open-stack)
cd "$ROOT"                                     # Python imports from where it starts
# A volume to fill, or one that is only data because other pods write it too: their own scripts, before anything
# here touches the volume.
case "${STACK_FILL:-0}${STACK_UNTRUSTED_VOLUME:-0}${STACK_DOWNLOAD:-0}" in
  000) ;;
  1[01][01]) exec bash "$SCRIPTS/fill-volume.sh" ;;
  0[01][01]) exec bash "$SCRIPTS/untrusted-start.sh" ;;
  *) echo "STACK_FILL, STACK_UNTRUSTED_VOLUME and STACK_DOWNLOAD must be 0 or 1" >&2; exit 1 ;;
esac
# RunPod's PyTorch image sets HF_HUB_ENABLE_HF_TRANSFER=1 without the hf_transfer package,
# and then EVERY Hugging Face download fails ("hf_transfer ... not available"). That quietly
# disabled language ID on launcher-started pods: every source was served as English (2026-09-29).
python3 -c "import hf_transfer" 2>/dev/null || export HF_HUB_ENABLE_HF_TRANSFER=0
# shellcheck source=../profile-env.sh
. "$SCRIPTS/profile-env.sh"                    # STACK_PROFILE's [env] defaults
# shellcheck source=../volume.sh
. "$SCRIPTS/volume.sh"                         # W, LOG_DIR, vlock
# The start command sends every pod's output to the one $W/stack.log, and each pod that starts empties it.
# So leave a pointer there and go on in this pod's own file.
if [ "$LOG_DIR" != "$W" ] && python3 -c 'import os, sys; sys.exit(not os.path.samestat(os.fstat(1), os.stat(sys.argv[1])))' \
     "$W/stack.log" 2>/dev/null && { : > "$LOG_DIR/stack.log"; } 2>/dev/null; then
  echo "== $(date -u) pod $RUNPOD_POD_ID logs to $LOG_DIR/stack.log" >> "$W/stack.log"
  exec > "$LOG_DIR/stack.log" 2>&1
fi
prune_logs
STACK_SIGNING_KEY="${STACK_SIGNING_KEY:-$(cat "$W/.stack-signing-key" 2>/dev/null || true)}"
STACK_TOKEN="${STACK_TOKEN:-$(cat "$W/.stack-token" 2>/dev/null || true)}"
# No credential at all: make a random token once, keep it on the volume, and
# print it here (the pod's log, which only its owner sees). The RunPod template
# relies on this so a deploy needs no setup; the stack is never open.
if [ -z "$STACK_SIGNING_KEY" ] && [ -z "$STACK_TOKEN" ]; then
  if [ -n "${RUNPOD_POD_ID:-}" ] && [ -d "$W" ]; then
    vlock token
    STACK_TOKEN="$(cat "$W/.stack-token" 2>/dev/null || true)"     # another pod may have just made it
    if [ -z "$STACK_TOKEN" ]; then
      STACK_TOKEN=$(python3 -c "import secrets; print(secrets.token_hex(32))")
      tmp="$W/.stack-token.$VLOCK_ME.tmp"
      (umask 077; printf '%s\n' "$STACK_TOKEN" > "$tmp")
      # ln fails when the file is there, so the first token stays even if the lock did not hold. An empty file,
      # or a volume without hard links: mv.
      ln "$tmp" "$W/.stack-token" 2>/dev/null || [ -s "$W/.stack-token" ] || mv "$tmp" "$W/.stack-token"
      rm -f "$tmp"
      made="$STACK_TOKEN"
      STACK_TOKEN="$(cat "$W/.stack-token")"
      if [ "$STACK_TOKEN" = "$made" ]; then
        echo "== no STACK_TOKEN set: made one, saved in $W/.stack-token (it's reused on every start)"
        MADE_TOKEN=1
      fi
    fi
    vunlock token
  else
    echo "no STACK_SIGNING_KEY or STACK_TOKEN — refusing: the stack is reachable from the internet on RunPod" >&2
    exit 1
  fi
fi
if [ -n "${RUNPOD_POD_ID:-}" ]; then
  echo "== connect: wss://${RUNPOD_POD_ID}-8790.proxy.runpod.net"
  # Printed only the time it's made; later: cat /workspace/.stack-token in the pod's terminal.
  [ "${MADE_TOKEN:-0}" = 1 ] && echo "== access key: $STACK_TOKEN"
fi
export STACK_SIGNING_KEY STACK_TOKEN HF_HOME="$W/hf-cache"
# Caches that otherwise land on the container disk, wiped on every stop, and are
# downloaded again on every start: Omnilingual's weights (fairseq2, ~3 GB) and
# Silero VAD (torch hub). On the volume, as the Docker entrypoint keeps them.
export TORCH_HOME="${TORCH_HOME:-$W/torch-cache}"
export FAIRSEQ2_CACHE_DIR="${FAIRSEQ2_CACHE_DIR:-$W/fairseq2-cache}"
LANGS="${LANGS:-en,es,fr,pt,de,ru,uk,zh,ja,km,lo,ht,ar,hi,vi,ko,tl,fa,id,tr,bn,ur,it,sw,ro}"
SRCS="${SRCS:-en,es,fr,pt,de,ru,uk,it,zh,ja,ko,sw,km,lo,ht,ar,hi,vi,tl,fa,id,tr,bn,ur,ro}"
# Gemma 4 (and MiLMMT) in vLLM for the llmmt directions, when the GPU has room: in the background and first,
# so its install, download and compile (~20-30 min the first time) overlap the stack's own first start; the stack
# serves on Hy-MT2 / MADLAD until vLLM answers, then moves those directions over (LLMMT=0: none).
# With Gemma at 8 bits Hy-MT2 is not built or loaded (HYMT=auto, start-llmmt.sh): then MADLAD serves until it answers.
HYMT="$(LANGS="$LANGS" SRCS="$SRCS" bash "$SCRIPTS/start-llmmt.sh" hymt)"
export HYMT STACK_LLMMT_STATE="$LOG_DIR/llmmt-state"
rm -f "$STACK_LLMMT_STATE"
bash "$SCRIPTS/start-llmmt.sh" || echo "== llmmt: start failed; its directions use Hy-MT2 or MADLAD"
echo "== $(date -u) provisioning"
python3 -c "import faster_whisper, kokoro, piper" 2>/dev/null || bash "$DIR/provision-runpod.sh" "$LANGS"
# The idle stop runs whether or not the provisioner did (a prebuilt image skips it).
if ! pgrep -f "idle-stop[.]sh" >/dev/null; then LOG_DIR="$LOG_DIR" nohup bash "$SCRIPTS/idle-stop.sh" >"$LOG_DIR/idle-stop.log" 2>&1 & fi
# Piper voices for LANGS; files already on the volume are kept.
VOICES_DIR="$W/voices" bash "$SCRIPTS/fetch-voices.sh" "$LANGS"
bash "$SCRIPTS/prepare-mt.sh"
bash "$SCRIPTS/prepare-voices.sh"
# What hears Khmer and Lao live, and Haitian Creole's first voice, as docker-entrypoint.sh prepares them: once.
# Without one of them its language keeps the recogniser or voice it had.
if { [ "${LIVE_STT:-1}" = 1 ] && [[ ",$LANGS,$SRCS," == *,km,* || ",$LANGS,$SRCS," == *,lo,* ]]; } || [ "${NEMOTRON:-0}" = 1 ]; then
  LANGS="$LANGS,$SRCS" bash "$SCRIPTS/prepare-live-stt.sh" || echo "note: live recognisers not prepared: km and lo keep Omnilingual's turns"
fi
if [ "${FATIMAN:-1}" = 1 ] && [[ ",$LANGS," == *,ht,* ]]; then
  bash "$SCRIPTS/prepare-fatiman.sh" || echo "note: Fatiman not prepared: Haitian Creole keeps Coqui OpenBible / MMS"
fi
# Report to the Lithos server once the models are loaded (or that the stack died
# first), so whoever asked for it gets a push. Only when STACK_REPORT_URL names
# where (the Lithos launcher sets it on the pods it creates; a pod created before
# that can use /workspace/.stack-report-url); unset or empty: no report, and
# nothing leaves the pod. Signed with the stack's own key, audience "report", so
# the stack itself refuses the token as a connection credential.
STACK_REPORT_URL="${STACK_REPORT_URL-$(cat "$W/.stack-report-url" 2>/dev/null || true)}"
# shellcheck source=../report.sh
. "$SCRIPTS/report.sh"
# The server's own first start downloads what the steps above did not (the recognisers, language ID, Silero)
# into caches every pod uses, and not every library locks its downloads. So one pod at a time, until it
# serves, and only until this set of models has started once.
SEEN="$W/.locks/started-$(cat "$ROOT/languages.toml" "${STACK_CONFIG:-/dev/null}" 2>/dev/null \
  | { cat; echo "${EDITION:-} ${STACK_PROFILE:-} ${OMNI_LARGE:-} ${MADLAD:-} $LANGS $SRCS"; } | cksum | tr ' ' -)"
if [ ! -e "$SEEN" ]; then vlock first-start; fi
(
  for _ in $(seq 1 180); do   # up to 30 minutes
    sleep 10
    if curl -sf -m 5 http://127.0.0.1:8790/health >/dev/null; then
      touch "$SEEN" 2>/dev/null || true
      vunlock first-start; report true ""; exit 0
    fi
    if ! pgrep -f "$SCRIPTS/run[.]sh|$ROOT/server/server[.]py" >/dev/null; then vunlock first-start; report false "The stack stopped while starting."; exit 0; fi
  done
  vunlock first-start
  report false "The stack didn't load within 30 minutes."
) &

echo "== $(date -u) starting stack (edition ${EDITION:-nonprofit})"
exec bash "$SCRIPTS/run.sh" "$LANGS" "$SRCS"
