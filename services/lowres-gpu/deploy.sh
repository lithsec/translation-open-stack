#!/usr/bin/env bash
# Build lowres-gpu (lowres.py: the low-resource languages' hearing engines on one L4 behind one port) and deploy
# it to Cloud Run as one tagged revision, scaled to zero.
#
#   export PROJECT=my-project
#   LAO_IMAGE=<lao-stt GPU image, stock, by digest> LAO_CHURCH_IMAGE=<lao-stt GPU image, church-b, by digest> \
#     ./deploy.sh build-slim # Cloud Build in REGION: Dockerfile.slim (no Omnilingual: krama, lao, lao-church,
#                            # fatiman)
#                            # -> lowres-gpu:TAG-slim
#   BASE_IMAGE=<an omni-stt image, by digest> ./deploy.sh build
#                            # Cloud Build: BASE_IMAGE + krama + this checkout's servers -> lowres-gpu:TAG
#   IMAGE=<by digest> ./deploy.sh deploy
#                            # one revision, tagged REVISION_TAG (shared), no traffic, min 0 / max MAX_INSTANCES
#   ./deploy.sh teardown     # delete the service (the image stays in the registry)
#
# ENGINES (krama,lao,lao-church,fatiman: the owner's 2026-12-14 decisions; Omnilingual stays on omni-stt for now;
# fatiman is a Haitian voice the managed server uses only while the GPU is awake for the others) picks the
# engines; an engine list with omni or omni-church needs the omni-based image (build), krama and Lao the slim one
# (build-slim: same region as the service, a fraction of the size, the faster cold start). Lao's weights come from
# lao-stt's GPU images (LAO_IMAGE, LAO_CHURCH_IMAGE), private, like the church-trained ones they carry.
#
# BASE_IMAGE: the omni-stt image to layer on (omni-stt's deploy.sh build, build-ft, build-voices). With
# omni-church in ENGINES it must carry the fine-tuned card CHURCH_CARD (omniASR_LLM_300M_gc); the stock card is in
# every omni-stt image. The fine-tuned weights never leave the private registry: the build runs in Cloud Build,
# the image goes to the base's own repository, and a public registry is refused. A public or stock-only build:
# a stock base and ENGINES=omni,krama.
#
# Which Omnilingual variant hears a connection is the token's call (lowres.py: the signed "omni" claim; without
# it LOWRES_OMNI_DEFAULT, stock by default), never the URL. Lao's the same, by the "lao" claim (stock without it).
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
# Sizing (README "Sizing"): one L4; CPU and MEMORY 4 / 16Gi without Omnilingual (the instance the managed
# server's price assumes: $1.0465 an hour), 6 / 24Gi with it. OMNI_STREAMS (12) /listen sockets per Omnilingual
# engine, OMNI_SPEAKERS (8) /speak sockets, KRAMA_STREAMS (24, the measured capacity at unchanged lag) krama
# streams, KRAMA_GPU_MEM_GB (6), LAO_STREAMS (24: both Lao engines together; one alone carries 48, but the CPU is
# shared with krama) Lao streams, FATIMAN_STREAMS (12: /speak sockets, one per Haitian room; the batch engine's slots)
# Fatiman voices. --concurrency is the sum over ENGINES plus 8, so a full engine answers with its
# own 4429 rather than Cloud Run's 429.
#
# Cold start (README "Cold start"): the router opens the port at once and serves each engine as soon as it is up;
# a request for one still loading waits for it (LOWRES_HOLD_S, 90 s). Probe one engine with /health?engine=krama.
# LOWRES_AFTER (default empty: every engine at once) names engines to start only once the others are up. Measured
# 2026-12-15 (README "Fatiman"): starting fatiman with the others cost krama and Lao nothing, so it is off.
#
# Optional: SERVICE (lowres-gpu), REGION (us-east4), TAG (default: the git commit), IMAGE (default: lowres-gpu:TAG
# in BASE_IMAGE's repository; build-slim: lowres-gpu:TAG-slim in REGION's REPO, omni-stt), ENGINES (krama),
# LOWRES_OMNI_DEFAULT (stock), CHURCH_CARD (omniASR_LLM_300M_gc), DEPLOY_FLAGS, DRY_RUN=1 (print, run nothing).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
OMNI="$ROOT/services/omni-stt"
KRAMA="$ROOT/services/krama-stt"
LAO="$ROOT/services/lao-stt"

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
ENGINES="${ENGINES:-krama,lao,lao-church,fatiman}"
LOWRES_AFTER="${LOWRES_AFTER-}"
REPO="${REPO:-omni-stt}"
LOWRES_OMNI_DEFAULT="${LOWRES_OMNI_DEFAULT:-stock}"
REVISION_TAG="${REVISION_TAG:-shared}"
CHURCH_CARD="${CHURCH_CARD:-omniASR_LLM_300M_gc}"
has_engine() { [[ ",$ENGINES," == *",$1,"* ]]; }
if has_engine omni || has_engine omni-church; then
  CPU="${CPU:-6}"; MEMORY="${MEMORY:-24Gi}"
else
  CPU="${CPU:-4}"; MEMORY="${MEMORY:-16Gi}"
fi
OMNI_STREAMS="${OMNI_STREAMS:-12}"
OMNI_SPEAKERS="${OMNI_SPEAKERS:-8}"
KRAMA_STREAMS="${KRAMA_STREAMS:-24}"
LAO_STREAMS="${LAO_STREAMS:-24}"
FATIMAN_STREAMS="${FATIMAN_STREAMS:-12}"
KRAMA_GPU_MEM_GB="${KRAMA_GPU_MEM_GB:-6}"
MAX_INSTANCES="${MAX_INSTANCES:-1}"

for v in OMNI_STREAMS OMNI_SPEAKERS KRAMA_STREAMS LAO_STREAMS FATIMAN_STREAMS MAX_INSTANCES CPU; do
  [[ "${!v}" =~ ^[0-9]+$ ]] || { echo "refusing: $v must be a number" >&2; exit 3; }
done
[[ "$KRAMA_GPU_MEM_GB" =~ ^[0-9]+(\.[0-9]+)?$ ]] || { echo "refusing: KRAMA_GPU_MEM_GB must be a number" >&2; exit 3; }
[[ "$MEMORY" =~ ^[0-9]+Gi$ ]] || { echo "refusing: MEMORY must be like 16Gi" >&2; exit 3; }
[[ "$ENGINES" =~ ^[a-z-]+(,[a-z-]+)*$ ]] || { echo "refusing: ENGINES must be names like omni,omni-church,krama" >&2; exit 3; }
[[ "$LOWRES_AFTER" =~ ^([a-z-]+(,[a-z-]+)*)?$ ]] || { echo "refusing: LOWRES_AFTER must be engine names" >&2; exit 3; }
late=""
for e in ${LOWRES_AFTER//,/ }; do has_engine "$e" && late="${late:+$late,}$e"; done
LOWRES_AFTER="$late"   # only engines this revision runs
[[ "$CHURCH_CARD" =~ ^[A-Za-z0-9_]+$ ]] || { echo "refusing: CHURCH_CARD must be a card name" >&2; exit 3; }
[[ "$LOWRES_OMNI_DEFAULT" =~ ^(stock|church)$ ]] || { echo "refusing: LOWRES_OMNI_DEFAULT must be stock or church" >&2; exit 3; }
[[ "$REVISION_TAG" =~ ^[a-z][a-z0-9-]{0,40}$ ]] || { echo "refusing: REVISION_TAG must be a plain tag name" >&2; exit 3; }
[[ "$REPO" =~ ^[a-z0-9-]+$ ]] || { echo "refusing: REPO must be an Artifact Registry repository name" >&2; exit 3; }
[[ "$REGION" =~ ^[a-z]+-[a-z]+[0-9]+$ ]] || { echo "refusing: REGION must be like us-east4" >&2; exit 3; }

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
  mkdir -p "$dir/krama"
  cp "$KRAMA/server.py" "$KRAMA/krama_live.py" "$KRAMA/krama_batch.py" "$KRAMA/requirements.txt" "$dir/krama/"
  cp "$ROOT/server/stack_auth.py" "$dir/krama/"
  cp "$HERE/lowres.py" "$dir/"
  if [ "${1:-}" = slim ]; then
    mkdir -p "$dir/lao"
    cp "$LAO/server.py" "$LAO/fc_stream.py" "$LAO/fc_batch.py" "$LAO/endpointer.py" "$LAO/requirements-gpu.txt" "$dir/lao/"
    cp "$ROOT/server/stack_auth.py" "$dir/lao/"
    mkdir -p "$dir/fatiman"
    cp "$ROOT/services/fatiman-tts/server.py" "$ROOT/services/fatiman-tts/fatiman_tts.py" \
       "$ROOT/services/fatiman-tts/fatiman_batch.py" "$ROOT/services/fatiman-tts/requirements.txt" \
       "$ROOT/services/fatiman-tts/LICENSE.model.txt" \
       "$ROOT/server/stack_auth.py" "$OMNI/ht_numbers.py" "$dir/fatiman/"
    cp "$HERE/Dockerfile.slim" "$dir/Dockerfile"
    printf '%s' "$dir"
    return
  fi
  cp "$HERE/Dockerfile" "$dir/"
  mkdir -p "$dir/omni/engines"
  cp "$OMNI/server.py" "$OMNI/omni_batch.py" "$OMNI/denoise.py" "$OMNI/partials.py" "$OMNI/ctc_stream.py" "$OMNI/dips.py" \
     "$OMNI/voices.py" "$OMNI/ht_numbers.py" "$OMNI/mic.html" "$dir/omni/"
  cp "$ROOT/server/audio_in.py" "$ROOT/server/stack_auth.py" "$ROOT/server/licences.py" "$dir/omni/"
  cp "$ROOT/server/engines/"{__init__,base,common,omnilingual,mms,coqui}.py "$dir/omni/engines/"
  printf '%s' "$dir"
}

# The engine settings for ENGINES only, and the sockets they take (for --concurrency).
engine_env() {
  local out="ENGINES=$ENGINES" conc=8
  if has_engine omni || has_engine omni-church; then
    out="$out;LOWRES_OMNI_DEFAULT=$LOWRES_OMNI_DEFAULT;OMNI_MMAP=1;EDITION=both;HT_VOICE=coqui;ENDPOINT_MS=200;MAX_UTTERANCE_S=10;MIN_SPEECH_MS=1000;CUT_ENDPOINT_MS=100;STT_BATCH_MAX=8;STT_BATCH_WAIT_MS=10"
  fi
  if has_engine omni; then
    out="$out;OMNI__STT_MAX_CONNECTIONS=$OMNI_STREAMS;OMNI__STT_MAX_SPEAKERS=$OMNI_SPEAKERS"
    conc=$(( conc + OMNI_STREAMS + OMNI_SPEAKERS ))
  fi
  if has_engine omni-church; then
    out="$out;OMNI_CHURCH__STT_MAX_CONNECTIONS=$OMNI_STREAMS;OMNI_CHURCH__OMNI_CARD=$CHURCH_CARD"
    conc=$(( conc + OMNI_STREAMS ))
  fi
  if has_engine krama; then
    out="$out;KRAMA__STT_MAX_CONNECTIONS=$KRAMA_STREAMS;KRAMA__KRAMA_GPU_MEM_GB=$KRAMA_GPU_MEM_GB"
    conc=$(( conc + KRAMA_STREAMS ))
  fi
  if has_engine lao || has_engine lao-church; then
    out="$out;LOWRES_LAO_STREAMS=$LAO_STREAMS"
    conc=$(( conc + LAO_STREAMS ))
  fi
  if has_engine fatiman; then
    out="$out;FATIMAN__TTS_SLOTS=$FATIMAN_STREAMS;FATIMAN__TTS_MAX_CONNECTIONS=$FATIMAN_STREAMS"
    conc=$(( conc + FATIMAN_STREAMS ))
  fi
  [ -n "$LOWRES_AFTER" ] && out="$out;LOWRES_AFTER=$LOWRES_AFTER"
  printf '%s|%s' "$out" "$conc"
}

case "${1:-}" in
  build-slim)
    IMAGE="${IMAGE:-$REGION-docker.pkg.dev/$PROJECT/$REPO/lowres-gpu:$TAG-slim}"
    private_image "$IMAGE"
    : "${LAO_IMAGE:?set LAO_IMAGE to the lao-stt GPU image with the stock weights (by digest)}"
    : "${LAO_CHURCH_IMAGE:?set LAO_CHURCH_IMAGE to the lao-stt GPU image with the church-b weights (by digest)}"
    private_image "$LAO_IMAGE"
    private_image "$LAO_CHURCH_IMAGE"
    host="${IMAGE%%/*}"
    ctx="$(stage slim)"
    printf 'steps:\n- name: gcr.io/cloud-builders/docker\n  args: [build, --build-arg, "LAO_IMAGE=%s", --build-arg, "LAO_CHURCH_IMAGE=%s", -t, "%s", .]\nimages: ["%s"]\noptions:\n  machineType: E2_HIGHCPU_8\n  diskSizeGb: 100\ntimeout: 3600s\n' \
      "$LAO_IMAGE" "$LAO_CHURCH_IMAGE" "$IMAGE" "$IMAGE" > "$ctx/cloudbuild.yaml"
    run gcloud builds submit "$ctx" --config "$ctx/cloudbuild.yaml" --project "$PROJECT" --region "${host%-docker.pkg.dev}"
    rm -rf "$ctx"
    echo "built $IMAGE (deploy with IMAGE=<it, by digest> ./deploy.sh deploy)"
    ;;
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
    # The startup probe is a TCP check: the router opens the port at once (README "Cold start"); it still allows 4
    # minutes, for an image whose router itself is slow to start.
    for e in ${ENGINES//,/ }; do
      if [[ "$e" == omni* ]] && [[ "$IMAGE" == *-slim ]]; then
        echo "refusing: the slim image has no Omnilingual; $e needs the omni-based image (./deploy.sh build)" >&2; exit 3
      fi
    done
    ec="$(engine_env)"
    run gcloud run deploy "$SERVICE" --project "$PROJECT" --region "$REGION" --image "$IMAGE" \
      ${traffic[@]+"${traffic[@]}"} --tag "$REVISION_TAG" \
      --service-account "$RUN_SA" \
      --gpu 1 --gpu-type nvidia-l4 --no-gpu-zonal-redundancy \
      --cpu "$CPU" --memory "$MEMORY" --no-cpu-throttling --cpu-boost \
      --min-instances 0 --max-instances "$MAX_INSTANCES" \
      --concurrency "${ec#*|}" --timeout 3600 --port 8080 \
      --startup-probe "tcpSocket.port=8080,initialDelaySeconds=0,periodSeconds=2,timeoutSeconds=2,failureThreshold=120" \
      --set-env-vars "^;^${ec%|*}" \
      --set-secrets "$(secrets)" \
      --labels "managed-by=lowres-gpu-deploy,testing-only=true" \
      --no-invoker-iam-check --quiet ${DEPLOY_FLAGS:-}
    ;;
  stage)
    stage "${2:-}"
    ;;
  teardown)
    run gcloud run services delete "$SERVICE" --project "$PROJECT" --region "$REGION" --quiet
    ;;
  *)
    sed -n '2,/^set -euo/p' "$0" | sed '$d'
    exit 2
    ;;
esac
