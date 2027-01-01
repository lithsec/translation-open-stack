#!/usr/bin/env bash
# The start for a pod whose volume other pods write too: STACK_UNTRUSTED_VOLUME=1. runpod/runpod-start.sh and
# docker-entrypoint.sh hand over to it before they touch the volume. The volume (STACK_HOME, /workspace) is then
# data and nothing else:
#
#   programs    all from the image (vLLM's environment and Silero's code included). None is installed or built here.
#   models      only the files models.lock names, each copied to this container's own disk ($STACK_LOCAL,
#               /var/lib/stack) and checked as it is copied; the stack loads the copies (server/model_lock.py).
#               Another file in the place of one of them, or one missing: this pod refuses. /health then answers
#               503 with the reason, and on RunPod the pod stops after STACK_REFUSED_MIN (5) minutes.
#   written     caches, compiled kernels, logs and locks go to $STACK_LOCAL. Nothing is written to the volume.
#   keys        STACK_SIGNING_KEY, STACK_TOKEN and STACK_REPORT_URL from the environment only. .stack-signing-key,
#               .stack-token and .stack-report-url on the volume are not read, and no token is made.
#
# STACK_DOWNLOAD=1: the same start, and no volume is needed. What a volume does not have right is downloaded to this
# container's disk and checked there: from $STACK_MODELS_URL/<sha256> with STACK_MODELS_TOKEN when that is set, else
# from each file's own address in models.lock and voices.lock. The token is for that step and that host only: it is
# taken out of the environment here, before anything else starts.
#
# A server that stops while it starts is started once more, then this refuses as above. One that stops after it was
# ready is started again. Each time everything the last one had started (VoxCPM2, krama, Fatiman) is stopped first.
# Gemma 4 is looked after by start-llmmt.sh, which says how it is in $STACK_LLMMT_STATE (GET /status on the server).
#
# Needs the stack's own image, a volume filled by scripts/fill-volume.sh, and room on the container's disk for the
# models: about 45 GB, and 23 GB more with Gemma 4 in 4-bit (33 GB in 8-bit). docs/user-guide.md, "A volume you
# share with pods you do not trust".
set -euo pipefail
MODELS_TOKEN="${STACK_MODELS_TOKEN:-}"; unset STACK_MODELS_TOKEN
DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$DIR/.." && pwd)"
cd "$ROOT"                                      # never a directory on the volume: Python imports from it
VOLUME="${STACK_HOME:-/workspace}"
LOCAL="${STACK_LOCAL:-/var/lib/stack}"
PORT=8790
umask 077
mkdir -p "$LOCAL"
export STACK_REFUSED_FILE="$LOCAL/refused" STACK_LLMMT_STATE="$LOCAL/llmmt-state"
rm -f "$STACK_REFUSED_FILE" "$LOCAL/refused-llmmt" "$STACK_LLMMT_STATE"
# The start command sends this output to a file on the volume. On RunPod, go on in our own file; the few lines
# of say() also go to the container's own output, which RunPod shows in its console.
if [ -n "${RUNPOD_POD_ID:-}" ]; then exec > "$LOCAL/stack.log" 2>&1; fi
say() {
  echo "== $(date -u +%T) $*"
  [ -z "${RUNPOD_POD_ID:-}" ] || { echo "== $(date -u +%T) $*" > "${STACK_CONSOLE:-/proc/1/fd/1}"; } 2>/dev/null || true
}
# shellcheck source=report.sh
. "$DIR/report.sh"
# shellcheck source=group.sh
. "$DIR/group.sh"
refuse() {      # [reason]: without one, what model_lock.py wrote
  [ -z "${1:-}" ] || echo "$1" > "$STACK_REFUSED_FILE"
  [ -s "$STACK_REFUSED_FILE" ] || echo "the models could not be checked" > "$STACK_REFUSED_FILE"
  say "REFUSED to start: $(cat "$STACK_REFUSED_FILE")"
  report false "${2:-The stack refused to start: its model files did not pass their check.}"
  exec python3 "$ROOT/server/refuse.py" "$PORT" "$STACK_REFUSED_FILE"
}

under() { case "$(realpath -m "$1" 2>/dev/null || echo "$1")/" in "$(realpath -m "$VOLUME" 2>/dev/null || echo "$VOLUME")"/*) return 0 ;; esac; return 1; }
if under "$ROOT"; then refuse "this copy of the stack is itself on the volume: use the stack's image"; fi
if under "$LOCAL"; then refuse "STACK_LOCAL ($LOCAL) is on the volume"; fi
for v in VLLM_VENV VOXCPM_VENV FATIMAN_VENV KRAMA_VENV SILERO_HUB_DIR KRAMA_CODE; do
  if [ -n "${!v:-}" ] && under "${!v}"; then refuse "$v (${!v}) is on the volume"; fi
done
# shellcheck source=profile-env.sh
. "$DIR/profile-env.sh"
if [ -z "${STACK_SIGNING_KEY:-}" ] && [ -z "${STACK_TOKEN:-}" ]; then
  refuse "no STACK_SIGNING_KEY or STACK_TOKEN in the environment (the volume's are not read)"
fi

# From here on "the volume" of every script is $LOCAL.
export STACK_UNTRUSTED_VOLUME=1
export STACK_HOME="$LOCAL" HF_HOME="$LOCAL/hf-cache" TORCH_HOME="$LOCAL/torch-cache" VOICES_DIR="$LOCAL/voices"
export FAIRSEQ2_CACHE_DIR="$LOCAL/fairseq2-cache" VLLM_CACHE_ROOT="$LOCAL/vllm-cache"
export VOXCPM_REF_DIR="$ROOT/voices/voxcpm"     # the reference voices: the image's
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
unset HF_HUB_CACHE HUGGINGFACE_HUB_CACHE HF_MODULES_CACHE MT_DIR MADLAD3_DIR FATIMAN_DIR KRAMA_PT_DIR FCLAO_DIR \
  LLMMT_LOG VOXCPM_LOG FATIMAN_LOG KRAMA_LOG FCLAO_LOG HF_TOKEN
export LANGS="${LANGS:-en,es,fr,pt,de,ru,uk,zh,ja,km,lo,ht,ar,hi,vi,ko,tl,fa,id,tr,bn,ur,it,sw,ro}"
export SRCS="${SRCS:-en,es,fr,pt,de,ru,uk,it,zh,ja,ko,sw,km,lo,ht,ar,hi,vi,tl,fa,id,tr,bn,ur,ro}"
# shellcheck source=volume.sh
. "$DIR/volume.sh"                              # LOG_DIR, under $LOCAL

# First, so that a pod that gets no further does not run (and bill) on.
if [ -n "${RUNPOD_POD_ID:-}" ] && ! pgrep -f "idle-stop[.]sh" >/dev/null; then
  LOG_DIR="$LOG_DIR" nohup bash "$DIR/idle-stop.sh" > "$LOG_DIR/idle-stop.log" 2>&1 &
fi

# Whether Hy-MT2 is fetched and loaded: not when Gemma at 8 bits takes its languages (start-llmmt.sh, HYMT).
HYMT="$(bash "$DIR/start-llmmt.sh" hymt)" || refuse "HYMT must be auto, 1 or 0"
export HYMT
if [ "$HYMT" = 0 ]; then say "without Hy-MT2: Gemma translates its languages, and MADLAD until Gemma answers"; fi

T0=$SECONDS
from=(--volume "$VOLUME")
if [ "${STACK_DOWNLOAD:-0}" = 1 ]; then
  from+=(--download)
  say "downloading the models to $LOCAL and checking them"
else
  say "checking the models and copying them from $VOLUME to $LOCAL"
fi
STACK_MODELS_TOKEN="$MODELS_TOKEN" python3 "$ROOT/server/model_lock.py" stage "${from[@]}" --to "$LOCAL" || refuse
say "models checked after $((SECONDS - T0)) s; starting the stack (edition ${EDITION:-nonprofit})"
# Gemma's weights are checked the same way in the background, while the stack already loads and serves without it.
STACK_MODELS_TOKEN="$MODELS_TOKEN" STACK_VOLUME="$VOLUME" bash "$DIR/start-llmmt.sh" || say "llmmt: start failed; its directions use Hy-MT2 or MADLAD"

T1=$SECONDS told=0 failed=0 SERVER=""
trap 'trap - TERM INT; [ -z "$SERVER" ] || end_group "$SERVER"; exit 143' TERM INT
while :; do
  "${OWN_GROUP[@]}" bash "$DIR/run.sh" "$LANGS" "$SRCS" &
  SERVER=$! up=""
  while kill -0 "$SERVER" 2>/dev/null; do
    if [ -s "$STACK_REFUSED_FILE" ]; then
      # Found while it served (Gemma's weights): stop everything, as a start would have.
      end_group "$SERVER"
      wait "$SERVER" 2>/dev/null || true
      refuse
    fi
    if [ -z "$up" ] && curl -sf -m 5 "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then
      up=$SECONDS
      say "ready after $((SECONDS - T0)) s"
      [ "$told" = 1 ] || { report true ""; told=1; }
    elif [ "$told" = 0 ] && [ $((SECONDS - T1)) -gt 1800 ]; then
      say "not ready after 30 minutes"; report false "The stack didn't load within 30 minutes."; told=1
    fi
    sleep "${STACK_POLL_S:-2}"
  done
  code=0; wait "$SERVER" || code=$?
  say "the server stopped (exit $code)"
  end_group "$SERVER"
  # Twice in a row without five minutes of service: it will not get better. Nobody should pay for that, or wait.
  if [ -n "$up" ] && [ $((SECONDS - up)) -ge 300 ]; then failed=0; else failed=$((failed + 1)); fi
  if [ "$failed" -ge 2 ]; then
    refuse "the server stopped twice while it started (exit $code): its log is $LOCAL/stack.log in the container" \
           "The stack stopped while starting."
  fi
  say "starting the server again"
done
