# shellcheck shell=bash
# Sourced by the start scripts of a pod nobody watches: run a program so that all of it can be stopped.
#
#   "${OWN_GROUP[@]}" CMD... &   start CMD in a process group of its own, whose number is $!
#   end_group PID                stop that group: everything CMD started, and what those started. First politely, then not.
#
# A server that dies leaves its children: VoxCPM2's model runs in a child of its service, vLLM's in a child of its
# API server, and each kept its memory on the card (10 GB) until the next start found no room.
# (setsid, the program, is not on every system; Python is here anyway.)
# shellcheck disable=SC2034  # used by the scripts that source this
OWN_GROUP=(python3 -c 'import os, sys; os.setsid(); os.execvp(sys.argv[1], sys.argv[1:])')

end_group() {
  local i
  kill -TERM -- "-$1" 2>/dev/null || return 0
  for ((i = 0; i < ${END_GROUP_S:-10} * 5; i++)); do
    kill -0 -- "-$1" 2>/dev/null || return 0
    sleep 0.2
  done
  kill -KILL -- "-$1" 2>/dev/null || true
  sleep 1          # the card's memory is free once the driver has seen them go
}
