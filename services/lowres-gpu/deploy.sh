#!/usr/bin/env bash
# Build lowres-gpu (lowres.py: Omnilingual stock and church-trained, and krama, on one L4 behind one port) and
# deploy it to Cloud Run as one tagged revision, scaled to zero.
#
#   export PROJECT=my-project BASE_IMAGE=<an omni-stt image, by digest>
#   ./deploy.sh build        # Cloud Build: BASE_IMAGE + krama + this checkout's servers -> lowres-gpu:TAG
#   ./deploy.sh deploy       # one revision, tagged REVISION_TAG (shared), no traffic, min 0 / max MAX_INSTANCES
#   ./deploy.sh teardown     # delete the service (the image stays in the registry)
#
# BASE_IMAGE: the omni-stt image to layer on (omni-stt's deploy.sh build, build-ft, build-voices). With
# omni-church in ENGINES it must carry the fine-tuned card CHURCH_CARD (omniASR_LLM_300M_gc); the stock card is in
# every omni-stt image. The fine-tuned weights never leave the private registry: the build runs in Cloud Build,
# the image goes to the base's own repository, and a public registry is refused. A public or stock-only build:
# a stock base and ENGINES=omni,krama.
#
# Which Omnilingual variant hears a connection is the token's call (lowres.py: the signed "omni" claim; without
# it LOWRES_OMNI_DEFAULT, stock by default), never the URL.
#
# deploy: the revision gets NO traffic and the tag REVISION_TAG. The first deploy creates the service; Cloud Run
# sends its main URL to that first revision (a service must route somewhere). Later deploys are --no-traffic: the
# main URL stays where it is. Tags are added with --tag, never --set-tags, and traffic is never moved. gcloud run
# deploy makes the new revision the service's template; on this service that is harmless (each revision is
# complete), but note it.
#
# Credentials: omni-stt's own secrets, so the tokens the app and the managed server already hold open this
# service: SECRET (omni-stt-token) as STT_TOKEN, SIGNING_SECRET (omni-stt-signing-key) as STT_SIGNING_KEY,
# NONPROFIT_SECRET (omni-stt-token-nonprofit) as STT_TOKEN_NONPROFIT. RUN_SA (omni-stt-run@PROJECT) reads them.
#
# Sizing (README "Sizing"): one L4, CPU (6) vCPU, MEMORY (24Gi). OMNI_STREAMS (12) /listen sockets per Omnilingual
# engine, OMNI_SPEAKERS (8) /speak sockets, KRAMA_STREAMS (16) krama streams, KRAMA_GPU_MEM_GB (6). --concurrency
# is the sum plus 8, so a full engine answers with its own 4429 rather than Cloud Run's 429.
#
# Optional: SERVICE (lowres-gpu), REGION (us-east4), TAG (default: the git commit), IMAGE (default: lowres-gpu:TAG
# in BASE_IMAGE's repository), ENGINES (omni,omni-church,krama), LOWRES_OMNI_DEFAULT (stock), CHURCH_CARD
# (omniASR_LLM_300M_gc), DEPLOY_FLAGS, DRY_RUN=1 (print, run nothing).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
OMNI="$ROOT/services/omni-stt"
KRAMA="$ROOT/services/krama-stt"

run() {
  if [ "${DRY_RUN:-0}" = 1 ]; then printf '+'; printf ' %q' "$@"; printf '\n'; else "$@"; fi
}

: "${PROJECT:?set PROJECT to the Google Cloud project id}"
REGION="${REGION:-us-east4}"
SERVICE="${SERVICE:-lowres-gpu}"
TAG="${TAG:-$(git -C "$ROOT" rev-parse --short=12 HEAD 2>/dev/null || echo dev)}"
SECRET="${SECRET:-omni-stt-token}"
SIGNING_SECRET="${SIGNING_SECRET:-omni-stt-signing-key}"
NONPROFIT_SECRET="${NONPROFIT_SECRET:-omni-stt-token-nonprofit}"
RUN_SA="${RUN_SA:-omni-stt-run@$PROJECT.iam.gserviceaccount.com}"
ENGINES="${ENGINES:-omni,omni-church,krama}"
LOWRES_OMNI_DEFAULT="${LOWRES_OMNI_DEFAULT:-stock}"
REVISION_TAG="${REVISION_TAG:-shared}"
CHURCH_CARD="${CHURCH_CARD:-omniASR_LLM_300M_gc}"
CPU="${CPU:-6}"
MEMORY="${MEMORY:-24Gi}"
OMNI_STREAMS="${OMNI_STREAMS:-12}"
OMNI_SPEAKERS="${OMNI_SPEAKERS:-8}"
KRAMA_STREAMS="${KRAMA_STREAMS:-16}"
KRAMA_GPU_MEM_GB="${KRAMA_GPU_MEM_GB:-6}"
MAX_INSTANCES="${MAX_INSTANCES:-1}"

for v in OMNI_STREAMS OMNI_SPEAKERS KRAMA_STREAMS MAX_INSTANCES CPU; do
  [[ "${!v}" =~ ^[0-9]+$ ]] || { echo "refusing: $v must be a number" >&2; exit 3; }
done
[[ "$KRAMA_GPU_MEM_GB" =~ ^[0-9]+(\.[0-9]+)?$ ]] || { echo "refusing: KRAMA_GPU_MEM_GB must be a number" >&2; exit 3; }
[[ "$MEMORY" =~ ^[0-9]+Gi$ ]] || { echo "refusing: MEMORY must be like 16Gi" >&2; exit 3; }
[[ "$ENGINES" =~ ^[a-z-]+(,[a-z-]+)*$ ]] || { echo "refusing: ENGINES must be names like omni,omni-church,krama" >&2; exit 3; }
[[ "$CHURCH_CARD" =~ ^[A-Za-z0-9_]+$ ]] || { echo "refusing: CHURCH_CARD must be a card name" >&2; exit 3; }
[[ "$LOWRES_OMNI_DEFAULT" =~ ^(stock|church)$ ]] || { echo "refusing: LOWRES_OMNI_DEFAULT must be stock or church" >&2; exit 3; }
[[ "$REVISION_TAG" =~ ^[a-z][a-z0-9-]{0,40}$ ]] || { echo "refusing: REVISION_TAG must be a plain tag name" >&2; exit 3; }

private_image() {
  # An Artifact Registry image, never a public registry: the base may carry fine-tuned weights, and krama is
  # cleared for testing only.
  case "$1" in
    *ghcr.io*|*docker.io*|*quay.io*|*public.ecr.aws*) echo "refusing: $1 names a public registry" >&2; exit 3 ;;
  esac
  [[ "$1" =~ ^[a-z0-9-]+-docker\.pkg\.dev/[a-z0-9-]+/[a-z0-9._-]+/[a-z0-9._/-]+(:[A-Za-z0-9._-]+|@sha256:[0-9a-f]{64})$ ]] \
    || { echo "refusing: $1 is not an Artifact Registry image" >&2; exit 3; }
}

image_default() {
  # lowres-gpu:TAG beside BASE_IMAGE (same registry host and repository).
  : "${BASE_IMAGE:?set BASE_IMAGE to the omni-stt image to layer on (by digest)}"
  local repo="${BASE_IMAGE%%@*}"
  repo="${repo%:*}"
  printf '%s/lowres-gpu:%s' "${repo%/*}" "$TAG"
}

IMAGE="${IMAGE:-}"

secrets() {
  local out="STT_TOKEN=$SECRET:latest" pair name
  for pair in "STT_SIGNING_KEY=$SIGNING_SECRET" "STT_TOKEN_NONPROFIT=$NONPROFIT_SECRET"; do
    name="${pair#*=}"
    [ -z "$name" ] && continue
    [[ "$name" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "refusing: ${pair%%=*}'s secret name must be a plain Secret Manager name" >&2; exit 3; }
    out="$out,${pair%%=*}=$name:latest"
  done
  printf '%s' "$out"
}

# The build context: the three servers and the stack files they import, nothing else (no .git, no audio, no
# weights: those come with BASE_IMAGE or are fetched in the build).
stage() {
  local dir
  dir="$(mktemp -d)"
  mkdir -p "$dir/omni/engines" "$dir/krama"
  cp "$OMNI/server.py" "$OMNI/omni_batch.py" "$OMNI/denoise.py" "$OMNI/partials.py" "$OMNI/ctc_stream.py" "$OMNI/dips.py" \
     "$OMNI/voices.py" "$OMNI/ht_numbers.py" "$OMNI/mic.html" "$dir/omni/"
  cp "$ROOT/server/audio_in.py" "$ROOT/server/stack_auth.py" "$ROOT/server/licences.py" "$dir/omni/"
  cp "$ROOT/server/engines/"{__init__,base,common,omnilingual,mms,coqui}.py "$dir/omni/engines/"
  cp "$KRAMA/server.py" "$KRAMA/krama_live.py" "$KRAMA/krama_batch.py" "$KRAMA/requirements.txt" "$dir/krama/"
  cp "$ROOT/server/stack_auth.py" "$dir/krama/"
  cp "$HERE/lowres.py" "$HERE/Dockerfile" "$dir/"
  printf '%s' "$dir"
}

case "${1:-}" in
  build)
    : "${BASE_IMAGE:?set BASE_IMAGE to the omni-stt image to layer on (by digest)}"
    private_image "$BASE_IMAGE"
    IMAGE="${IMAGE:-$(image_default)}"
    private_image "$IMAGE"
    host="${IMAGE%%/*}"
    [ "$host" = "${BASE_IMAGE%%/*}" ] || { echo "refusing: build into BASE_IMAGE's own registry ($IMAGE vs $BASE_IMAGE)" >&2; exit 3; }
    ctx="$(stage)"
    # The base is ~15 GB: a bigger disk, a bigger machine and a longer timeout (a config file: --tag takes none).
    printf 'steps:\n- name: gcr.io/cloud-builders/docker\n  args: [build, --build-arg, "BASE_IMAGE=%s", -t, "%s", .]\nimages: ["%s"]\noptions:\n  machineType: E2_HIGHCPU_8\n  diskSizeGb: 200\ntimeout: 3600s\n' \
      "$BASE_IMAGE" "$IMAGE" "$IMAGE" > "$ctx/cloudbuild.yaml"
    run gcloud builds submit "$ctx" --config "$ctx/cloudbuild.yaml" --project "$PROJECT" --region "${host%-docker.pkg.dev}"
    rm -rf "$ctx"
    echo "built $IMAGE (deploy with IMAGE=<it, by digest> ./deploy.sh deploy)"
    ;;
  deploy)
    [ -n "$IMAGE" ] || IMAGE="$(image_default)"
    private_image "$IMAGE"
    exists=0
    if [ "${DRY_RUN:-0}" != 1 ] && gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" >/dev/null 2>&1; then
      exists=1
    fi
    traffic=(--no-traffic)
    [ "$exists" = 0 ] && [ "${DRY_RUN:-0}" != 1 ] && traffic=()
    # --no-cpu-throttling: required with a GPU. --no-gpu-zonal-redundancy: cheaper and the smaller quota (as
    # omni-stt). --timeout 3600: Cloud Run's ceiling; clients open a new socket before it. --no-invoker-iam-check:
    # the engines check omni-stt's token themselves (a WebSocket client cannot attach a Google identity token).
    # The startup probe allows 4 minutes: both engines load at once (README "Cold start").
    run gcloud run deploy "$SERVICE" --project "$PROJECT" --region "$REGION" --image "$IMAGE" \
      ${traffic[@]+"${traffic[@]}"} --tag "$REVISION_TAG" \
      --service-account "$RUN_SA" \
      --gpu 1 --gpu-type nvidia-l4 --no-gpu-zonal-redundancy \
      --cpu "$CPU" --memory "$MEMORY" --no-cpu-throttling --cpu-boost \
      --min-instances 0 --max-instances "$MAX_INSTANCES" \
      --concurrency $(( 2 * OMNI_STREAMS + OMNI_SPEAKERS + KRAMA_STREAMS + 8 )) --timeout 3600 --port 8080 \
      --startup-probe "tcpSocket.port=8080,initialDelaySeconds=0,periodSeconds=2,timeoutSeconds=2,failureThreshold=120" \
      --set-env-vars "^;^ENGINES=$ENGINES;LOWRES_OMNI_DEFAULT=$LOWRES_OMNI_DEFAULT;OMNI_MMAP=1;EDITION=both;HT_VOICE=coqui;ENDPOINT_MS=200;MAX_UTTERANCE_S=10;MIN_SPEECH_MS=1000;CUT_ENDPOINT_MS=100;STT_BATCH_MAX=8;STT_BATCH_WAIT_MS=10;OMNI__STT_MAX_CONNECTIONS=$OMNI_STREAMS;OMNI__STT_MAX_SPEAKERS=$OMNI_SPEAKERS;OMNI_CHURCH__STT_MAX_CONNECTIONS=$OMNI_STREAMS;OMNI_CHURCH__OMNI_CARD=$CHURCH_CARD;KRAMA__STT_MAX_CONNECTIONS=$KRAMA_STREAMS;KRAMA__KRAMA_GPU_MEM_GB=$KRAMA_GPU_MEM_GB" \
      --set-secrets "$(secrets)" \
      --labels "managed-by=lowres-gpu-deploy,testing-only=true" \
      --no-invoker-iam-check --quiet ${DEPLOY_FLAGS:-}
    ;;
  stage)
    stage
    ;;
  teardown)
    run gcloud run services delete "$SERVICE" --project "$PROJECT" --region "$REGION" --quiet
    ;;
  *)
    sed -n '2,/^set -euo/p' "$0" | sed '$d'
    exit 2
    ;;
esac
