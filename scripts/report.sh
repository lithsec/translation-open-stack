# shellcheck shell=bash
# Sourced by the pod's start scripts: report true|false "<detail>" tells STACK_REPORT_URL that the stack is ready, or
# that it is not coming. Signed with the stack's own key, audience "report", so the stack itself refuses the token as
# a connection credential. Without STACK_SIGNING_KEY or STACK_REPORT_URL: no report, and nothing leaves the pod.
report() {
  [ -n "${STACK_SIGNING_KEY:-}" ] && [ -n "${STACK_REPORT_URL:-}" ] || return 0
  local tok
  tok=$(cd "$ROOT/server" && python3 -c "import os, stack_auth; print(stack_auth.sign(os.environ['STACK_SIGNING_KEY'], 'pod:' + os.environ.get('RUNPOD_POD_ID', '?'), 300, aud=stack_auth.AUD_REPORT))")
  curl -s -m 20 -X POST "$STACK_REPORT_URL" -H "Authorization: Bearer $tok" \
    -H "content-type: application/json" -d "{\"ok\": $1, \"detail\": \"$2\"}" >/dev/null || true
}
