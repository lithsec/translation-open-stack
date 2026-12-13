#!/usr/bin/env bash
# Build krama-stt and deploy it to Cloud Run on CPU only, scaled to zero.
# TEST ONLY (server.py, README.md): Live Translation's "krama live" developer option.
#
#   export PROJECT=my-project
#   ./deploy.sh build       # Cloud Build -> Artifact Registry (a private repository: refuses a public registry)
#   ./deploy.sh deploy      # gcloud run deploy: CPU only, min 0 / max MAX_INSTANCES, 60 min requests
#   ./deploy.sh teardown    # delete the service (the image stays in the registry)
#
# Credentials: omni-stt's own secrets (its deploy.sh), so the token Live Translation already holds for
# the Omnilingual service opens this one too: SECRET (omni-stt-token) as STT_TOKEN, SIGNING_SECRET
# (STT_SIGNING_KEY) and NONPROFIT_SECRET (STT_TOKEN_NONPROFIT) when set. RUN_SA (omni-stt-run@PROJECT)
# is the service account that may read them.
#
# Sizing (README "Sizing"): CPU (4) vCPU, MEMORY (4Gi), MAX_STREAMS (1) connections an instance takes
# (--concurrency and STT_MAX_CONNECTIONS), MAX_INSTANCES (2), INTRA_THREADS (2: onnxruntime threads per
# decode). Request-based billing (CPU only while a socket is open): an idle instance costs nothing before
# it scales to zero.
#
# Optional: REGION (us-east4, beside omni-stt), REPO (omni-stt), REPO_REGION (REGION), SERVICE
# (krama-stt), TAG (default: the git commit), DEPLOY_FLAGS, DRY_RUN=1 (print, run nothing).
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
SERVICE="${SERVICE:-krama-stt}"
TAG="${TAG:-$(git -C "$ROOT" rev-parse --short=12 HEAD 2>/dev/null || echo dev)}"
TTS="${TTS:-0}"
[[ "$TTS" =~ ^(0|1|gpu)$ ]] || { echo "refusing: TTS must be 0, 1 or gpu" >&2; exit 3; }
SECRET="${SECRET:-omni-stt-token}"
SIGNING_SECRET="${SIGNING_SECRET:-}"
NONPROFIT_SECRET="${NONPROFIT_SECRET:-}"
RUN_SA="${RUN_SA:-omni-stt-run@$PROJECT.iam.gserviceaccount.com}"
CPU="${CPU:-4}"
MEMORY="${MEMORY:-4Gi}"
MAX_STREAMS="${MAX_STREAMS:-1}"
MAX_INSTANCES="${MAX_INSTANCES:-2}"
INTRA_THREADS="${INTRA_THREADS:-2}"
IMAGE="$REPO_REGION-docker.pkg.dev/$PROJECT/$REPO/krama-stt:$TAG"

for v in CPU MAX_STREAMS MAX_INSTANCES INTRA_THREADS; do
  [[ "${!v}" =~ ^[0-9]+$ ]] || { echo "refusing: $v must be a number" >&2; exit 3; }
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
  cp "$HERE/server.py" "$HERE/krama_live.py" "$HERE/fatiman_tts.py" "$HERE/fatiman_batch.py" "$HERE/requirements.txt" \
    "$HERE/requirements-tts.txt" "$HERE/requirements-tts-gpu.txt" "$HERE/Dockerfile" "$dir/"
  if [ -d "$HERE/voices-extra" ]; then cp -R "$HERE/voices-extra" "$dir/"; fi
  cp "$ROOT/services/omni-stt/ht_numbers.py" "$dir/"
  cp "$ROOT/server/stack_auth.py" "$dir/"
  printf '%s' "$dir"
}

case "${1:-}" in
  build)
    ctx="$(stage)"
    if [ "$TTS" != 0 ]; then
      # A build argument needs a config file: gcloud builds submit --tag takes none.
      printf 'steps:\n- name: gcr.io/cloud-builders/docker\n  args: [build, --build-arg, TTS=%s, -t, "%s", .]\nimages: ["%s"]\noptions:\n  machineType: E2_HIGHCPU_8\ntimeout: 1800s\n' "$TTS" "$IMAGE" "$IMAGE" > "$ctx/cloudbuild.yaml"
      run gcloud builds submit "$ctx" --config "$ctx/cloudbuild.yaml" --project "$PROJECT" --region "$REPO_REGION"
    else
      run gcloud builds submit "$ctx" --tag "$IMAGE" --project "$PROJECT" --region "$REPO_REGION" --timeout 1800s
    fi
    rm -rf "$ctx"
    echo "built $IMAGE (deploy with TAG=$TAG ./deploy.sh deploy)"
    ;;
  deploy)
    # No --no-cpu-throttling: CPU is billed only while a socket is open, and all the work happens then.
    # --timeout 3600: Cloud Run's ceiling; the client opens a new socket before it (krama.ts rotates).
    # --no-invoker-iam-check: the service checks omni-stt's token itself (a WebSocket client cannot attach
    # a Google identity token).
    run gcloud run deploy "$SERVICE" --project "$PROJECT" --region "$REGION" --image "$IMAGE" \
      --service-account "$RUN_SA" \
      --cpu "$CPU" --memory "$MEMORY" --cpu-boost \
      --min-instances 0 --max-instances "$MAX_INSTANCES" \
      --concurrency "$MAX_STREAMS" --timeout 3600 --port 8080 \
      --startup-probe "tcpSocket.port=8080,initialDelaySeconds=0,periodSeconds=2,timeoutSeconds=2,failureThreshold=90" \
      --set-env-vars "STT_MAX_CONNECTIONS=$MAX_STREAMS,DECODE_THREADS=$(( CPU / INTRA_THREADS > 0 ? CPU / INTRA_THREADS : 1 )),INTRA_THREADS=$INTRA_THREADS" \
      --set-secrets "$SECRETS" \
      --labels "managed-by=krama-stt-deploy,testing-only=true" \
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
