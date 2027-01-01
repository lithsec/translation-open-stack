#!/usr/bin/env bash
# Fill a volume with every model file this configuration loads, and check each against models.lock. For a volume
# that pods with STACK_UNTRUSTED_VOLUME=1 start from; any other start can use it too. Run it again after an update
# of the image, or to repair a volume: what is already right is kept, what is not is replaced.
#
#   STACK_FILL=1                     on a pod (or container) of the stack's image: fills, then stops the pod
#   bash scripts/fill-volume.sh      in a shell
#
# Which models: as a start with the same LANGS, EDITION, OMNI_LARGE, ... would load, and Gemma 4 for GEMMA_QUANT
# (w4; fp8; auto: both; LLMMT=0: none). No GPU is needed. Two models are made here from their pinned releases,
# because nobody publishes them in the form the stack runs:
#   MADLAD 7B   33 GB of download to the container's disk (MT_SCRATCH), then CTranslate2 int8 (18 GB of memory)
#   Lao         FastConformer, exported to ONNX. Its repository is gated: accept its terms on Hugging Face and give
#               HF_TOKEN, here only. Without it Lao keeps Omnilingual's turns. The token is never written down.
# FILL_STOP=0 leaves the pod running when done. Exit status 0: everything is there and right.
set -uo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$DIR/.." && pwd)"
cd "$ROOT" || exit 1
export STACK_HOME="${STACK_HOME:-/workspace}"
# RunPod's PyTorch image sets HF_HUB_ENABLE_HF_TRANSFER=1 without the hf_transfer package, and then every download
# of the two builds below fails. Here, not only in the start scripts: they hand over before they get to it.
python3 -c "import hf_transfer" 2>/dev/null || export HF_HUB_ENABLE_HF_TRANSFER=0
# shellcheck source=profile-env.sh
. "$DIR/profile-env.sh"
# shellcheck source=volume.sh
. "$DIR/volume.sh"
say() {
  echo "== $(date -u +%T) fill: $*"
  [ -z "${RUNPOD_POD_ID:-}" ] || { echo "== $(date -u +%T) fill: $*" > "${STACK_CONSOLE:-/proc/1/fd/1}"; } 2>/dev/null || true
}
export LANGS="${LANGS:-en,es,fr,pt,de,ru,uk,zh,ja,km,lo,ht,ar,hi,vi,ko,tl,fa,id,tr,bn,ur,it,sw,ro}"
export SRCS="${SRCS:-en,es,fr,pt,de,ru,uk,it,zh,ja,ko,sw,km,lo,ht,ar,hi,vi,tl,fa,id,tr,bn,ur,ro}"
TMP="$(mktemp -d)"           # on the container's disk: no program runs from the volume, here either
trap 'rm -rf "$TMP"; vunlock_all' EXIT
lock() { HF_TOKEN='' python3 "$ROOT/server/model_lock.py" "$@"; }

# What is there and not the locked build: out of the way, not deleted (it may be one of your own).
aside() {
  [ -e "$1" ] || [ -L "$1" ] || return 0
  rm -rf "$1.replaced"; mv "$1" "$1.replaced"
  say "what was in $1 is now in $1.replaced: delete it if you do not need it"
}

made() {        # section directory command...: keep what is right, else make it, and never leave a wrong one
  local name="$1" d="$W/$2"; shift 2
  if lock verify --volume "$W" --sections "$name" > "$TMP/verify" 2>&1; then say "$name is right"; return 0; fi
  say "making $name"
  aside "$d"
  "$@" || { say "$name: could not be made"; return 1; }
  [ -d "$d" ] || { say "$name: not made"; return 1; }
  if lock verify --volume "$W" --sections "$name"; then say "$name is right"; return 0; fi
  rm -rf "$d.unchecked"; mv "$d" "$d.unchecked"
  say "$name: this build is not the one in models.lock, so no start may use it. It is in $d.unchecked; if you" \
      "trust this machine, record it with: python3 scripts/lock-models.py --built $name=$d.unchecked"
  return 1
}

fill() {
  local bad=0 want gemma=""
  vlock fill
  want=" $(lock list | awk '{print $1}' | tr '\n' ' ') "
  [ "$want" != "  " ] || { lock list; return 1; }
  if [ "${LLMMT:-auto}" != 0 ]; then
    case "${GEMMA_QUANT:-w4}" in w4) gemma="gemma-w4" ;; fp8) gemma="gemma-fp8" ;;
      auto) gemma="gemma-w4,gemma-fp8" ;;
      *) say "GEMMA_QUANT must be w4, fp8 or auto"; return 1 ;; esac
    case "${LLMMT:-auto}" in *milmmt*) gemma="$gemma,milmmt" ;; esac
  fi
  if [[ "$want" == *" madlad "* ]]; then
    made madlad mt/madlad7b-ct2 env -u HF_TOKEN MT_ONLY=madlad MADLAD=7b bash "$DIR/prepare-mt.sh" || bad=1
  fi
  if [[ "$want" == *" fclao "* ]]; then
    if [ -n "${HF_TOKEN:-}" ] || lock verify --volume "$W" --sections fclao >/dev/null 2>&1; then
      made fclao models/fc-lao env LIVE_STT=fclao FCLAO_TMP="$TMP" HF_HOME="$TMP/hf" bash "$DIR/prepare-live-stt.sh" || bad=1
    else
      say "no HF_TOKEN: Lao's live recogniser is left out (Lao keeps Omnilingual's turns)"
      aside "$W/models/fc-lao"
    fi
  fi
  lock fill --volume "$W" || bad=1
  [ -z "$gemma" ] || lock fill --volume "$W" --sections "$gemma" || bad=1
  return "$bad"
}
code=0; fill || code=1
if [ "$code" = 0 ]; then say "done: every model file on $W is the one in models.lock"
else say "NOT done: see the log above. Run it again; what is right is kept."; fi
if [ "${STACK_FILL:-0}" = 1 ] && [ "${FILL_STOP:-1}" = 1 ] && [ -n "${RUNPOD_POD_ID:-}" ]; then
  say "stopping the pod"
  runpodctl stop pod "$RUNPOD_POD_ID" || say "could not stop the pod: stop it yourself, it bills"
fi
exit "$code"
