#!/usr/bin/env bash
# Build lao-stt and deploy it to Cloud Run on CPU only, scaled to zero.
# TEST ONLY (server.py, README.md): Live Translation's "Lao live test service" developer option.
#
#   export PROJECT=my-project
#   ./deploy.sh build       # Cloud Build -> Artifact Registry (a private repository: refuses a public registry)
#   ./deploy.sh deploy      # gcloud run deploy: CPU only, min 0 / max MAX_INSTANCES, 60 min requests
#   ./deploy.sh teardown    # delete the service (the image stays in the registry)
#
# Credentials: omni-stt's own secrets (its deploy.sh), so the token Live Translation already holds for the
# Omnilingual service opens this one too: SECRET (omni-stt-token) as STT_TOKEN, SIGNING_SECRET (STT_SIGNING_KEY)
# and NONPROFIT_SECRET (STT_TOKEN_NONPROFIT) when set. RUN_SA (omni-stt-run@PROJECT) may read them.
#
# Sizing (README "Sizing and cost"): CPU (1) vCPU, MEMORY (2Gi), MAX_STREAMS (4) connections an instance takes
# (--concurrency and STT_MAX_CONNECTIONS), MAX_INSTANCES (2). A stream used 0.10-0.15 of a core on Cloud Run; the
# memory is the model (about 1 GB). Request-based billing (CPU only while a socket is open): an idle instance
# costs nothing before it scales to zero.
#
# build needs FC_LAO_DIR: a folder with the pinned fastconformer-streaming-lao.nemo and the model card's
# streaming.py (LuoYiSULIXAY/fastconformer-streaming-lao at the revision export_onnx.py pins; the repo is gated, so
# download them once with a Hugging Face login that has accepted its terms). Both are checked by hash here and again
# in the build.
#
# Optional: REGION (us-east4, beside omni-stt and krama-stt), REPO (omni-stt), REPO_REGION (REGION), SERVICE
# (lao-stt), TAG (default: the git commit), DEPLOY_FLAGS, DRY_RUN=1 (print, run nothing).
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
SERVICE="${SERVICE:-lao-stt}"
TAG="${TAG:-$(git -C "$ROOT" rev-parse --short=12 HEAD 2>/dev/null || echo dev)}"
SECRET="${SECRET:-omni-stt-token}"
SIGNING_SECRET="${SIGNING_SECRET:-}"
NONPROFIT_SECRET="${NONPROFIT_SECRET:-}"
RUN_SA="${RUN_SA:-omni-stt-run@$PROJECT.iam.gserviceaccount.com}"
CPU="${CPU:-1}"
MEMORY="${MEMORY:-2Gi}"
MAX_STREAMS="${MAX_STREAMS:-4}"
MAX_INSTANCES="${MAX_INSTANCES:-2}"
IMAGE="$REPO_REGION-docker.pkg.dev/$PROJECT/$REPO/lao-stt:$TAG"

for v in CPU MAX_STREAMS MAX_INSTANCES; do
  [[ "${!v}" =~ ^[0-9]+$ ]] || { echo "refusing: $v must be a number" >&2; exit 3; }
done
case "$IMAGE" in
  *ghcr.io*|*docker.io*|*quay.io*|*public.ecr.aws*) echo "refusing: $IMAGE names a public registry" >&2; exit 3 ;;
esac
[[ "$IMAGE" =~ ^[a-z0-9-]+-docker\.pkg\.dev/[a-z0-9-]+/[a-z0-9._-]+/lao-stt:[A-Za-z0-9._-]+$ ]] \
  || { echo "refusing: $IMAGE is not an Artifact Registry image" >&2; exit 3; }

SECRETS="STT_TOKEN=$SECRET:latest"
for pair in "STT_SIGNING_KEY=$SIGNING_SECRET" "STT_TOKEN_NONPROFIT=$NONPROFIT_SECRET"; do
  name="${pair#*=}"
  [ -z "$name" ] && continue
  [[ "$name" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "refusing: ${pair%%=*}'s secret name must be a plain Secret Manager name" >&2; exit 3; }
  SECRETS="$SECRETS,${pair%%=*}=$name:latest"
done

pinned_sha() {   # the hash export_onnx.py pins for a file
  sed -n "s/^$1 = \"\\([0-9a-f]\\{64\\}\\)\"$/\\1/p" "$HERE/export_onnx.py"
}

sha_of() {
  if command -v sha256sum >/dev/null; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi
}

# The build context: this service, the stack's token check and the pinned model files, nothing else (no .git, no
# audio).
stage() {
  local dir
  : "${FC_LAO_DIR:?set FC_LAO_DIR to the folder with fastconformer-streaming-lao.nemo and streaming.py}"
  for pair in "fastconformer-streaming-lao.nemo:MODEL_SHA256" "streaming.py:CARD_SHA256"; do
    f="$FC_LAO_DIR/${pair%%:*}"
    [ -f "$f" ] || { echo "refusing: $f is missing" >&2; exit 3; }
    [ "$(sha_of "$f")" = "$(pinned_sha "${pair#*:}")" ] || { echo "refusing: $f is not the pinned file" >&2; exit 3; }
  done
  dir="$(mktemp -d)"
  cp "$HERE/server.py" "$HERE/fc_stream.py" "$HERE/endpointer.py" "$HERE/export_onnx.py" \
     "$HERE/requirements.txt" "$HERE/requirements-export.txt" "$HERE/Dockerfile" "$dir/"
  cp "$ROOT/server/stack_auth.py" "$dir/"
  mkdir "$dir/model"
  cp "$FC_LAO_DIR/fastconformer-streaming-lao.nemo" "$FC_LAO_DIR/streaming.py" "$dir/model/"
  printf '%s' "$dir"
}

case "${1:-}" in
  build)
    ctx="$(stage)"
    # The export stage installs NeMo and torch: a larger builder than the default, and time for it.
    run gcloud builds submit "$ctx" --tag "$IMAGE" --project "$PROJECT" --region "$REPO_REGION" \
      --machine-type e2-highcpu-8 --timeout 3600s
    rm -rf "$ctx"
    echo "built $IMAGE (deploy with TAG=$TAG ./deploy.sh deploy)"
    ;;
  deploy)
    # No --no-cpu-throttling: CPU is billed only while a socket is open, and all the work happens then.
    # --timeout 3600: Cloud Run's ceiling; the client opens a new socket before it (krama.ts rotates).
    # --no-invoker-iam-check: the service checks omni-stt's token itself (a WebSocket client cannot attach a
    # Google identity token).
    run gcloud run deploy "$SERVICE" --project "$PROJECT" --region "$REGION" --image "$IMAGE" \
      --service-account "$RUN_SA" \
      --cpu "$CPU" --memory "$MEMORY" --cpu-boost \
      --min-instances 0 --max-instances "$MAX_INSTANCES" \
      --concurrency "$MAX_STREAMS" --timeout 3600 --port 8080 \
      --startup-probe "tcpSocket.port=8080,initialDelaySeconds=0,periodSeconds=2,timeoutSeconds=2,failureThreshold=90" \
      --set-env-vars "STT_MAX_CONNECTIONS=$MAX_STREAMS,DECODE_THREADS=$CPU" \
      --set-secrets "$SECRETS" \
      --labels "managed-by=lao-stt-deploy,testing-only=true" \
      --no-invoker-iam-check --quiet ${DEPLOY_FLAGS:-}
    ;;
  teardown)
    run gcloud run services delete "$SERVICE" --project "$PROJECT" --region "$REGION" --quiet
    ;;
  *)
    sed -n '2,/^set -euo/p' "$0" | sed '$d'
    exit 2
    ;;
esac
