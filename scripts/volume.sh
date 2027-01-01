# shellcheck shell=bash
# Sourced by the start and prepare scripts: what lets several pods share one network volume.
#
#   LOG_DIR            where this pod's logs go: $W/logs/<pod id>/ on RunPod, $W itself elsewhere.
#   vlock NAME         take a lock on the volume, waiting while another pod holds it. Released by
#   vunlock NAME       vunlock, when the script ends, or when the process that took it is gone.
#   prune_logs         delete the logs of pods that have not run for LOG_KEEP_DAYS (7).
#
# The lock is a directory, $W/.locks/NAME, and belongs to whoever creates the file "claim" in it: an exclusive
# create has one winner, on a network file system too (flock is not passed on between machines by every one of
# them). mkdir alone is not enough: the one in Ubuntu 26.04 (uutils) can succeed for two at once.
# Its holder writes a counter into it every VLOCK_BEAT_S; a counter that has not moved for VLOCK_STALE_S, by
# the waiter's own clock, means that the holder's pod was stopped, and the lock is taken over.
W="${STACK_HOME:-/workspace}"
LOG_KEEP_DAYS="${LOG_KEEP_DAYS:-7}"
VLOCK_BEAT_S="${VLOCK_BEAT_S:-10}"
VLOCK_STALE_S="${VLOCK_STALE_S:-180}"
VLOCK_DIR="$W/.locks"
VLOCK_ME="${RUNPOD_POD_ID:-local}"; VLOCK_ME="${VLOCK_ME//[^A-Za-z0-9_-]/_}"

LOG_DIR="$W"
if [ -n "${RUNPOD_POD_ID:-}" ] && mkdir -p "$W/logs/$VLOCK_ME" 2>/dev/null; then
  LOG_DIR="$W/logs/$VLOCK_ME"
  # Its age is the pod's: touched here and by idle-stop.sh every minute. Only directories that have one are pruned.
  touch "$LOG_DIR/.alive" 2>/dev/null || true
fi

prune_logs() {
  [ -n "${RUNPOD_POD_ID:-}" ] || return 0
  local f
  while IFS= read -r f; do
    [ "$(dirname "$f")" = "$LOG_DIR" ] || rm -rf "$(dirname "$f")"
  done < <(find "$W/logs" -mindepth 2 -maxdepth 2 -name .alive -mtime "+$LOG_KEEP_DAYS" 2>/dev/null)
  # The logs every pod shared before they had directories of their own.
  find "$W" -maxdepth 1 -type f -mtime "+$LOG_KEEP_DAYS" \( -name 'llmmt*.log' -o -name 'voxcpm*.log' \
    -o -name fatiman.log -o -name krama.log -o -name fclao.log -o -name idle-stop.log \) -delete 2>/dev/null || true
}

# Running, and not a zombie (a container's first process may never collect them). No answer from ps is not
# "gone": ps can fail on a busy machine, or be missing, and a lock in use must not be dropped for that.
_vlock_alive() {
  case "$(ps -o stat= -p "$1" 2>/dev/null)" in
    *Z*) return 1 ;;
    '') kill -0 "$1" 2>/dev/null ;;
    *) return 0 ;;
  esac
}
_vlock_read() { cat "$1" 2>/dev/null || true; }
# Which lock this is (a new one has another inode), whose, and its latest beat; empty when there is none.
_vlock_state() {
  local inode
  inode="$(ls -di "$1" 2>/dev/null)" || return 0
  echo "${inode%% /*} $(_vlock_read "$1/owner") $(_vlock_read "$1/beat")"
}
# Make the directory and claim it: true for one caller only. (noclobber opens with O_EXCL, in bash itself.)
_vlock_take() { mkdir "$1" 2>/dev/null && (set -C; : > "$1/claim") 2>/dev/null; }
# Out of the way in one step, then deleted: its holder may be writing into it.
_vlock_drop() {
  local gone="$1.gone.$RANDOM$RANDOM"
  if mv "$1" "$gone" 2>/dev/null; then rm -rf "$gone" 2>/dev/null || true; fi
}
VLOCK_HELD=""

vlock() {
  local lock="$VLOCK_DIR/$1" owner pid beat seen now waited=0 still=0 guard=0
  [ -d "$W" ] || return 0          # no volume: nothing is shared
  if ! mkdir -p "$VLOCK_DIR" 2>/dev/null || [ ! -w "$VLOCK_DIR" ]; then
    echo "note: cannot write to $VLOCK_DIR: going on without the '$1' lock" >&2
    return 0
  fi
  seen="$(_vlock_state "$lock")"
  until _vlock_take "$lock"; do
    if [ ! -d "$lock" ] && [ "$guard" -gt 10 ]; then
      echo "note: cannot make $lock: going on without it" >&2
      return 0
    fi
    [ -d "$lock" ] && guard=0 || guard=$((guard + 1))
    [ "$waited" -gt 0 ] || echo "== waiting for another pod on this volume: $1 ($(_vlock_read "$lock/owner"))"
    sleep 1
    waited=$((waited + 1)); still=$((still + 1))
    [ $((waited % 300)) -ne 0 ] || echo "== still waiting for $1 (${waited}s; $(_vlock_read "$lock/owner"))"
    now="$(_vlock_state "$lock")"
    if [ -z "$now" ] || [ "$now" != "$seen" ]; then seen="$now"; still=0; fi
    # This same pod's, from before a restart: no need to wait for it to go stale.
    read -r _ owner pid _ <<< "$now" || true
    if [ -n "$now" ] && [ -n "${RUNPOD_POD_ID:-}" ] && [ "$owner" = "$VLOCK_ME" ] && [[ "$pid" =~ ^[0-9]+$ ]] && ! _vlock_alive "$pid"; then
      still="$VLOCK_STALE_S"
    fi
    if [ "$still" -ge "$VLOCK_STALE_S" ]; then
      # One waiter at a time may take it over, and only the lock it watched: another may have been quicker.
      if _vlock_take "$lock.break"; then
        if [ "$(_vlock_state "$lock")" = "$seen" ]; then
          echo "== the '$1' lock was left by a pod that stopped ($(_vlock_read "$lock/owner")): taking it over"
          _vlock_drop "$lock"
        fi
        _vlock_drop "$lock.break"
      elif [ "$still" -ge $((VLOCK_STALE_S * 2)) ]; then
        _vlock_drop "$lock.break"      # its maker stopped halfway
      fi
    fi
  done
  # The process to follow is this shell, a subshell included ($$ is not): it is the parent of a command it runs.
  # shellcheck disable=SC2016
  { sh -c 'echo $PPID' > "$lock/pid"; } 2>/dev/null || true      # (a full volume: no lock, but no stop)
  pid="$(_vlock_read "$lock/pid")"
  owner="$VLOCK_ME $pid $RANDOM$RANDOM$RANDOM"
  { echo "$owner" > "$lock/owner"; } 2>/dev/null || true
  # Started from a subshell, so it is no job of this shell: bash loses track of a disowned one that is killed,
  # and then complains ("wait_for: No record of process") from an unrelated command.
  beat="$( (
    n=0
    while _vlock_alive "$pid"; do
      [ "$(_vlock_read "$lock/owner")" = "$owner" ] || exit 0     # released, or taken over
      n=$((n + 1)); echo "$n" > "$lock/beat" || true
      sleep "$VLOCK_BEAT_S"
    done
    [ "$(_vlock_read "$lock/owner")" = "$owner" ] && _vlock_drop "$lock"
  ) < /dev/null > /dev/null 2>&1 & echo $!)"
  VLOCK_HELD="$VLOCK_HELD$1|$beat|$owner"$'\n'
  trap vunlock_all EXIT
}

vunlock() {
  local name beat owner i left=""
  while IFS='|' read -r name beat owner; do
    [ -n "$name" ] || continue
    if [ "$name" != "$1" ]; then left="$left$name|$beat|$owner"$'\n'; continue; fi
    # Its beat ends first, and entirely: it deletes the lock too when it finds its process gone, and by then
    # the lock could be the next pod's.
    kill "$beat" 2>/dev/null || true
    for ((i = 0; i < 50; i++)); do _vlock_alive "$beat" || break; sleep 0.1; done
    [ "$(_vlock_read "$VLOCK_DIR/$1/owner")" = "$owner" ] && _vlock_drop "$VLOCK_DIR/$1"
  done <<< "$VLOCK_HELD"
  VLOCK_HELD="$left"
  return 0
}

vunlock_all() {
  local name _
  while IFS='|' read -r name _; do
    [ -n "$name" ] && vunlock "$name"
  done <<< "$VLOCK_HELD"
  return 0
}
