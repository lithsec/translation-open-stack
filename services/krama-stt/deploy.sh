#!/usr/bin/env bash
# Build krama-stt and deploy it to Cloud Run on one NVIDIA L4, scaled to zero.
# TEST ONLY (server.py, README.md): Live Translation's "krama live" developer option. GPU only since 2026-12-14
# (krama_batch.py: every live stream's re-decodes batched); the CPU INT8 engine is retired.
#
#   export PROJECT=my-project
#   ./deploy.sh build       # Cloud Build -> Artifact Registry (a private repository: refuses a public registry)
#   ./deploy.sh deploy      # gcloud run deploy: its own service on one L4, min 0 / max MAX_INSTANCES, 60 min requests
#   ./deploy.sh gpu-tag     # or: a tagged revision with NO traffic on an existing L4 service (see below)
#   ./deploy.sh teardown    # delete the service (the image stays in the registry)
#
# Credentials: omni-stt's own secrets (its deploy.sh), so the token Live Translation already holds for
# the Omnilingual service opens this one too: SECRET (omni-stt-token) as STT_TOKEN, SIGNING_SECRET
# (STT_SIGNING_KEY) and NONPROFIT_SECRET (STT_TOKEN_NONPROFIT) when set. RUN_SA (omni-stt-run@PROJECT)
# is the service account that may read them.
#
# Sizing (README "Sizing"): one L4, 4 vCPU, 16 GiB. STREAMS (24) live streams an instance takes
# (STT_MAX_CONNECTIONS; --concurrency is 8 more, so a 25th gets the service's own 4429, not Cloud Run's 429),
# KRAMA_GPU_MEM_GB (6) caps krama's CUDA memory, MAX_INSTANCES (1). A GPU needs instance-based billing
# (--no-cpu-throttling): ~$1.05 an hour while an instance is up, nothing once it has scaled to zero.
#
# SERVICE defaults to krama-gpu. It refuses krama-stt, the retired CPU service's name, unless REPLACE_CPU=1: the CPU
# service stays as it is until the GPU has carried a real Sunday.
#
# gpu-tag (how Lithos runs it, beside other engines on one L4): deploys the image as a tagged revision with no
# traffic on an existing GPU service (GPU_SERVICE, default omni-stt-7b; GPU_TAG, default krama-gpu), min 0 / max 1.
# That revision becomes the service's template (gcloud run deploy always does that): put the template back
# afterwards (README).
#
# Optional: REGION (us-east4, beside omni-stt), REPO (omni-stt), REPO_REGION (REGION), TAG (default: the git
# commit), DEPLOY_FLAGS, DRY_RUN=1 (print, run nothing).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"

run() {
  if [ "${DRY_RUN:-0}" = 1 ]; then printf '+'; printf ' %q' "$@"; printf '\n'; else "$@"; fi
}

: "${PROJECT:?set PROJECT to the Google Cloud project id}"
REGION="${REGION:-us-east4}"
REPO="${REPO:-omni-stt}"
REPO_REGION="${REPO_REGION:-$REGION}"
SERVICE="${SERVICE:-krama-gpu}"
TAG="${TAG:-$(git -C "$ROOT" rev-parse --short=12 HEAD 2>/dev/null || echo dev)}"
SECRET="${SECRET:-omni-stt-token}"
SIGNING_SECRET="${SIGNING_SECRET:-}"
NONPROFIT_SECRET="${NONPROFIT_SECRET:-}"
RUN_SA="${RUN_SA:-omni-stt-run@$PROJECT.iam.gserviceaccount.com}"
STREAMS="${STREAMS:-24}"
MAX_INSTANCES="${MAX_INSTANCES:-1}"
KRAMA_GPU_MEM_GB="${KRAMA_GPU_MEM_GB:-6}"
GPU_SERVICE="${GPU_SERVICE:-omni-stt-7b}"
GPU_TAG="${GPU_TAG:-krama-gpu}"
IMAGE="$REPO_REGION-docker.pkg.dev/$PROJECT/$REPO/krama-stt:$TAG"

for v in STREAMS MAX_INSTANCES; do
  [[ "${!v}" =~ ^[0-9]+$ ]] || { echo "refusing: $v must be a number" >&2; exit 3; }
done
[[ "$KRAMA_GPU_MEM_GB" =~ ^[0-9]+(\.[0-9]+)?$ ]] || { echo "refusing: KRAMA_GPU_MEM_GB must be a number" >&2; exit 3; }
[[ "$GPU_TAG" =~ ^[a-z][a-z0-9-]{0,40}$ ]] || { echo "refusing: GPU_TAG must be a plain tag name" >&2; exit 3; }
# The retired CPU engine's old variables: refused, so an old command line can't look as if it still sized anything.
for v in CPU MEMORY MAX_STREAMS INTRA_THREADS DECODE_THREADS KRAMA_GPU; do
  [ -n "${!v:-}" ] && { echo "refusing: $v was the retired CPU engine's setting (krama runs on a GPU only; README)" >&2; exit 3; }
done
# krama is cleared for testing only: its image stays in a private Artifact Registry repository.
case "$IMAGE" in
  *ghcr.io*|*docker.io*|*quay.io*|*public.ecr.aws*) echo "refusing: $IMAGE names a public registry" >&2; exit 3 ;;
esac
[[ "$IMAGE" =~ ^[a-z0-9-]+-docker\.pkg\.dev/[a-z0-9-]+/[a-z0-9._-]+/krama-stt:[A-Za-z0-9._-]+$ ]] \
  || { echo "refusing: $IMAGE is not an Artifact Registry image" >&2; exit 3; }

SECRETS="STT_TOKEN=$SECRET:latest"
for pair in "STT_SIGNING_KEY=$SIGNING_SECRET" "STT_TOKEN_NONPROFIT=$NONPROFIT_SECRET"; do
  name="${pair#*=}"
  [ -z "$name" ] && continue
  [[ "$name" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "refusing: ${pair%%=*}'s secret name must be a plain Secret Manager name" >&2; exit 3; }
  SECRETS="$SECRETS,${pair%%=*}=$name:latest"
done

# The build context: this service and the stack's token check, nothing else (no .git, no audio).
stage() {
  local dir
  dir="$(mktemp -d)"
  cp "$HERE/server.py" "$HERE/krama_live.py" "$HERE/krama_batch.py" "$HERE/requirements.txt" "$HERE/Dockerfile" "$dir/"
  cp "$ROOT/server/stack_auth.py" "$dir/"
  printf '%s' "$dir"
}

case "${1:-}" in
  build)
    ctx="$(stage)"
    # CUDA torch is a large install: a bigger build machine and a longer timeout (a config file: --tag takes neither).
    printf 'steps:\n- name: gcr.io/cloud-builders/docker\n  args: [build, -t, "%s", .]\nimages: ["%s"]\noptions:\n  machineType: E2_HIGHCPU_8\ntimeout: 2400s\n' "$IMAGE" "$IMAGE" > "$ctx/cloudbuild.yaml"
    run gcloud builds submit "$ctx" --config "$ctx/cloudbuild.yaml" --project "$PROJECT" --region "$REPO_REGION"
    rm -rf "$ctx"
    echo "built $IMAGE (deploy with TAG=$TAG ./deploy.sh deploy)"
    ;;
  deploy)
    [ "$SERVICE" = krama-stt ] && [ "${REPLACE_CPU:-0}" != 1 ] && {
      echo "refusing: krama-stt is the retired CPU service; deploy the GPU as its own service (SERVICE, default krama-gpu) or set REPLACE_CPU=1" >&2; exit 3; }
    # --no-cpu-throttling: required with a GPU. --no-gpu-zonal-redundancy: cheaper and the smaller quota (as
    # omni-stt). --timeout 3600: Cloud Run's ceiling; the client opens a new socket before it (krama.ts rotates).
    # --no-invoker-iam-check: the service checks omni-stt's token itself (a WebSocket client cannot attach a Google
    # identity token). The startup probe allows 3 minutes: a cold start loads the model and captures its CUDA graphs
    # (~28-35 s measured).
    run gcloud run deploy "$SERVICE" --project "$PROJECT" --region "$REGION" --image "$IMAGE" \
      --service-account "$RUN_SA" \
      --gpu 1 --gpu-type nvidia-l4 --no-gpu-zonal-redundancy \
      --cpu 4 --memory 16Gi --no-cpu-throttling --cpu-boost \
      --min-instances 0 --max-instances "$MAX_INSTANCES" \
      --concurrency $(( STREAMS + 8 )) --timeout 3600 --port 8080 \
      --startup-probe "tcpSocket.port=8080,initialDelaySeconds=0,periodSeconds=2,timeoutSeconds=2,failureThreshold=90" \
      --set-env-vars "STT_MAX_CONNECTIONS=$STREAMS,KRAMA_GPU_MEM_GB=$KRAMA_GPU_MEM_GB" \
      --set-secrets "$SECRETS" \
      --labels "managed-by=krama-stt-deploy,testing-only=true" \
      --no-invoker-iam-check --quiet ${DEPLOY_FLAGS:-}
    ;;
  gpu-tag)
    # A tagged revision with no traffic on an existing L4 service: the service's live traffic stays where it is.
    # --update-env-vars on top of the service's template; the template's other variables are other engines' and
    # this server ignores them (KRAMA_ENGINE=batch overrides any older value).
    run gcloud run deploy "$GPU_SERVICE" --project "$PROJECT" --region "$REGION" --image "$IMAGE" \
      --no-traffic --tag "$GPU_TAG" --cpu 4 --memory 16Gi --gpu 1 --gpu-type nvidia-l4 \
      --min-instances 0 --max-instances 1 --concurrency $(( STREAMS + 8 )) --timeout 3600 \
      --update-env-vars "KRAMA_ENGINE=batch,STT_MAX_CONNECTIONS=$STREAMS,KRAMA_GPU_MEM_GB=$KRAMA_GPU_MEM_GB" \
      --quiet ${DEPLOY_FLAGS:-}
    echo "NOTE: $GPU_SERVICE's template is now this revision; put it back (README \"Deploy\")." >&2
    ;;
  teardown)
    [ "$SERVICE" = krama-stt ] && [ "${REPLACE_CPU:-0}" != 1 ] && {
      echo "refusing: krama-stt is the retired CPU service, left as it is; set REPLACE_CPU=1 to delete it" >&2; exit 3; }
    run gcloud run services delete "$SERVICE" --project "$PROJECT" --region "$REGION" --quiet
    ;;
  *)
    sed -n '2,/^set -euo/p' "$0" | sed '$d'
    exit 2
    ;;
esac
