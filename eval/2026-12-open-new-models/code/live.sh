#!/usr/bin/env bash
# Live smoke and lag: the branch's stack with en,km,lo,ht, rooms in simultaneous mode (stream=1), clips streamed at real
# time by ../../tools/pace.py. Run A: live hearing on (krama for km, FastConformer for lo; FATIMAN=1 for ht).
# Run B: LIVE_STT=0 (Omnilingual's turns, the stack before this branch). Clips: 10 FLEURS sentences a language with
# 1.5 s gaps (mkclip.py); en -> ht speaks through Fatiman.
#   bash live.sh A|B
set -uo pipefail
RUN="$1"; HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT=/workspace/tos; W=/workspace/work; L="$W/live"
. /workspace/env.sh
mkdir -p "$L"
[ -f "$L/km.wav" ] || python3 -I "$HERE/mkclip.py" "$W/clips" "$L" km lo en
export LANGS=en,km,lo,ht SRCS=en,km,lo,ht FATIMAN=1 OMNI_LARGE=1
[ "$RUN" = B ] && export LIVE_STT=0
unset STACK_TOKEN STACK_SIGNING_KEY
LOG="$W/stack_live_$RUN.log"
cd "$ROOT"
bash scripts/run.sh "$LANGS" "$SRCS" > "$LOG" 2>&1 &
PID=$!
for i in $(seq 1 360); do
  grep -q "\[stack\] ready on" "$LOG" 2>/dev/null && break
  kill -0 $PID 2>/dev/null || { echo "stack died"; tail -n 40 "$LOG"; exit 1; }
  sleep 5
done
echo "$(date -u +%T) stack up after ~$((i*5)) s ($RUN)"
sleep 10
for d in km-en lo-en en-ht; do
  s=${d%-*}; t=${d#*-}
  kill -0 $PID 2>/dev/null || { echo "stack died"; break; }
  echo "$(date -u +%T) $RUN $d"
  STACK_TOKEN=evaltoken python3 -I "$ROOT/eval/tools/pace.py" --service stack --url ws://127.0.0.1:8790 --src "$s" --lang "$t" \
    --option stream=1 --option room="r$RUN$d" --out "$L/${RUN}_$d.jsonl" --save-audio "$L/${RUN}_$d.out.wav" "$L/$s.wav" 2>&1 | tail -n 2
  python3 -I "$ROOT/eval/tools/lag.py" "$L/${RUN}_$d.jsonl" 2>&1 | tail -n 12
  sleep 3
done
grep -iE "live|krama|fclao|fastconformer|fatiman" "$LOG" | grep -v "^\s*$" | tail -n 25
kill $PID; sleep 5
for p in $(pgrep -f "/workspace/tos/server/server.py"; pgrep -f "services/(krama-stt|lao-stt|fatiman-tts)/server.py"); do kill "$p" 2>/dev/null; done
echo "== $(date -u +%T) live $RUN done"
