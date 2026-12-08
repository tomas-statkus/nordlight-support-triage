#!/usr/bin/env bash
# Tests for infra/deploy_lib.sh (run by ci.yml's infra job; no Azure, no network):
#   bash infra/tests/test_deploy_lib.sh
set -uo pipefail
source "$(dirname "$0")/../deploy_lib.sh"

A="ghcr.io/tomas-statkus/nordlight-api:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
B="ghcr.io/tomas-statkus/nordlight-api:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
failures=0

# expect <want-status> <description> <live> <new> <rollback>
expect() {
  local want="$1" what="$2" got
  api_tag_guard "$3" "$4" "$5" > /dev/null 2>&1
  got=$?
  if [ "$got" = "$want" ]; then
    echo "ok   $what"
  else
    echo "FAIL $what: status $got, want $want"
    failures=$((failures + 1))
  fi
}

expect 0 "first deploy (no live app) goes on"            ""  "$A" 0
expect 0 "same tag as live goes on"                      "$A" "$A" 0
expect 1 "different tag without --rollback is refused"   "$A" "$B" 0
expect 0 "different tag with --rollback goes on"         "$A" "$B" 1
expect 0 "--rollback with the same tag goes on"          "$A" "$A" 1

# The refusal names both images, so the person sees what would have changed.
message="$(api_tag_guard "$A" "$B" 0 2>&1)"
if [[ "$message" == *"$A"* && "$message" == *"$B"* && "$message" == *"--rollback"* ]]; then
  echo "ok   refusal names the live image, the new one and --rollback"
else
  echo "FAIL refusal message: $message"
  failures=$((failures + 1))
fi

[ "$failures" = 0 ] && echo "all passed" || { echo "$failures failed"; exit 1; }
