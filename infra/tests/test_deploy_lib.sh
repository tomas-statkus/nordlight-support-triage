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

# oidc_subject_guard: exact match only.
IMMUTABLE="repo:example-owner@111/example-repo@222"
PLAIN="repo:example-owner/example-repo"
# expect_oidc <want-status> <description> <ours> <github>
expect_oidc() {
  local want="$1" what="$2" got
  oidc_subject_guard "$3" "$4" > /dev/null 2>&1
  got=$?
  if [ "$got" = "$want" ]; then
    echo "ok   $what"
  else
    echo "FAIL $what: status $got, want $want"
    failures=$((failures + 1))
  fi
}
expect_oidc 0 "OIDC prefix equal to GitHub's goes on"              "$IMMUTABLE" "$IMMUTABLE"
expect_oidc 1 "plain prefix when GitHub uses IDs is refused"       "$PLAIN"     "$IMMUTABLE"
expect_oidc 1 "a prefix GitHub's merely starts with is refused"    "repo:example-owner@111/example-repo" "$IMMUTABLE"
expect_oidc 1 "empty bicepparam prefix is refused"                 ""           "$IMMUTABLE"
expect_oidc 0 "GitHub prefix unreadable (no gh): warn and go on"   "$IMMUTABLE" ""


# -- deploy.yml: the image patch and the revision verdict, on JSON fixtures (no Azure) ---------------------
# The runningStateDetails texts in the fixtures are illustrative; the functions read only the states.
FIXTURES="$(dirname "$0")/fixtures"
NEW="ghcr.io/x/nordlight-api:new"

check() {  # check <description> <command...>: passes when the command succeeds
  local what="$1"; shift
  if "$@" > /dev/null 2>&1; then echo "ok   $what"; else echo "FAIL $what"; failures=$((failures + 1)); fi
}
patched="$(template_patch "$FIXTURES/app_with_init.json" "$NEW")"
check "patch sets the api container's image" jq -e --arg i "$NEW" '.properties.template.containers[0].image == $i' <<< "$patched"
check "patch sets the init container's image too" jq -e --arg i "$NEW" '.properties.template.initContainers | all(.image == $i) and length == 1' <<< "$patched"
check "patch keeps secretRefs and drops revisionSuffix and nulls" jq -e '(.properties.template.initContainers[0].env[0].secretRef == "migration-database-url") and (.properties.template | has("revisionSuffix") | not) and (.properties.template.containers[0] | has("probes") | not)' <<< "$patched"
patched="$(template_patch "$FIXTURES/app_without_init.json" "$NEW")"
check "an app without init containers gets none" jq -e --arg i "$NEW" '(.properties.template.containers[0].image == $i) and (.properties.template | has("initContainers") | not)' <<< "$patched"

expect_state() {  # expect_state <want-status> <description> <fixture>
  local want="$1" what="$2" got
  revision_state "$FIXTURES/$3" > /dev/null 2>&1
  got=$?
  if [ "$got" = "$want" ]; then echo "ok   $what"; else echo "FAIL $what: status $got, want $want"; failures=$((failures + 1)); fi
}
expect_state 0 "a running revision: keep waiting for traffic"        revision_running.json
expect_state 0 "an activating revision: keep waiting"                revision_activating.json
expect_state 0 "a revision with no state yet: keep waiting"          revision_no_state.json
expect_state 1 "an init container failure stops the wait"            revision_init_failed.json
expect_state 1 "a failed provisioning stops the wait"                revision_provisioning_failed.json
expect_state 2 "a degraded revision is reported to the caller"       revision_degraded.json
message="$(revision_state "$FIXTURES/revision_init_failed.json" 2>&1)"
if [[ "$message" == *"running Failed"* && "$message" == *"migrate"* ]]; then
  echo "ok   the failure message names the state and its details"
else
  echo "FAIL failure message: $message"; failures=$((failures + 1))
fi


expect_init() {  # expect_init <want-status> <description> <fixture>
  local want="$1" what="$2" got
  init_state "$FIXTURES/$3" > /dev/null 2>&1
  got=$?
  if [ "$got" = "$want" ]; then echo "ok   $what"; else echo "FAIL $what: status $got, want $want"; failures=$((failures + 1)); fi
}
expect_init 0 "init container finished (exit 0): keep waiting"      replicas_init_done.json
expect_init 0 "one init restart is allowed (a brief DB outage)"      replicas_init_restarted_once.json
expect_init 1 "an init restart loop stops the wait"                  replicas_init_looping.json
expect_init 0 "no replicas yet: keep waiting"                        replicas_none.json
message="$(init_state "$FIXTURES/replicas_init_looping.json" 2>&1)"
if [[ "$message" == *"migrate"* && "$message" == *"exit code: 1"* ]]; then
  echo "ok   the loop message names the container and its exit code"
else
  echo "FAIL loop message: $message"; failures=$((failures + 1))
fi

expect_update() {  # expect_update <want-status> <description> <app fixture> [operation fixture]
  local want="$1" what="$2" got
  update_state "$FIXTURES/$3" api--0000030 "$B" "${4:+$FIXTURES/$4}" > /dev/null 2>&1
  got=$?
  if [ "$got" = "$want" ]; then echo "ok   $what"; else echo "FAIL $what: status $got, want $want"; failures=$((failures + 1)); fi
}
expect_update 3 "update in progress, no new revision: keep polling"     app_update_in_progress.json
expect_update 3 "operation still running: keep polling"                 app_update_in_progress.json operation_in_progress.json
expect_update 0 "a new revision with the image: go on"                  app_new_revision.json
expect_update 1 "the app's provisioning failed: stop (19 Dec 2026)"     app_update_failed.json
expect_update 1 "the async operation failed: stop"                      app_update_in_progress.json operation_failed.json
expect_update 3 "new image in the template, same revision: keep polling" app_template_changed_no_revision.json
message="$(update_state "$FIXTURES/app_update_in_progress.json" api--0000030 "$B" "$FIXTURES/operation_failed.json" 2>&1)"
if [[ "$message" == *"ContainerAppOperationError"* && "$message" == *"Fictional reason"* ]]; then
  echo "ok   a failed operation prints Azure's code and message"
else
  echo "FAIL operation message: $message"; failures=$((failures + 1))
fi

# email_secrets_guard (Part N): a paste into the wrong prompt is refused, and the value is never printed.
HMAC="$(printf 'a%.0s' {1..64})"  # fictional
expect_secrets() {
  local want="$1" what="$2" got
  message="$(email_secrets_guard "$3" "$4" 2>&1)"
  got=$?
  if [ "$got" = "$want" ] && [[ -z "$4" || "$message" != *"$4"* ]] && [[ -z "$3" || "$message" != *"$3"* ]]; then
    echo "ok   $what"
  else
    echo "FAIL $what: status $got, want $want"; failures=$((failures + 1))
  fi
}
expect_secrets 0 "both email secrets look right"          "re_fictional" "$HMAC"
expect_secrets 1 "an empty Resend key is refused"         ""             "$HMAC"
expect_secrets 1 "the two pasted the wrong way round"     "$HMAC"        "re_fictional"
expect_secrets 1 "a short shared secret is refused"       "re_fictional" "abc123"

# alert_email_guard (Part O PR 3): one address, never printed back.
expect_alert_email() {
  local want="$1" what="$2" got
  message="$(alert_email_guard "$3" 2>&1)"
  got=$?
  if [ "$got" = "$want" ] && [[ -z "$3" || "$message" != *"$3"* ]]; then
    echo "ok   $what"
  else
    echo "FAIL $what: status $got, want $want"; failures=$((failures + 1))
  fi
}
expect_alert_email 0 "an address is accepted"            "ops@example.test"
expect_alert_email 1 "an empty address is refused"       ""
expect_alert_email 1 "a key pasted by mistake is refused" "re_fictional"
expect_alert_email 1 "two addresses are refused"         "a@example.test, b@example.test"
expect_alert_email 1 "a mailto: prefix is refused (20 Dec)" "mailto:ops@example.test"
expect_alert_email 1 "a name with brackets is refused"   "Ops <ops@example.test>"
expect_alert_email 1 "a trailing carriage return is refused" "$(printf 'ops@example.test\r')"
expect_alert_email 0 "a plus address is accepted"        "ops+alerts@mail.example.test"

[ "$failures" = 0 ] && echo "all passed" || { echo "$failures failed"; exit 1; }
