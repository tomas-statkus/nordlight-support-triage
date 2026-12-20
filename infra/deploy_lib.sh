# Functions for infra/deploy.sh, sourced by it and by infra/tests/test_deploy_lib.sh. No side effects
# on source.

# api_tag_guard <live-image> <new-image> <rollback 0|1>
#
# deploy.sh always sets the api image to the tag it is given. After deploy.yml has deployed a newer
# image, an older tag here would quietly roll production back, so a tag that differs from the live
# one is refused unless the caller passed --rollback. An empty live image means the api app doesn't
# exist yet (first deploy): nothing to protect. Returns 0 to go on, 1 to stop; says why either way.
api_tag_guard() {
  local live="$1" new="$2" rollback="$3"
  if [ -z "$live" ]; then
    echo "api: no app yet (first deploy), no live tag to compare"
    return 0
  fi
  if [ "$live" = "$new" ]; then
    echo "api: unchanged, $live"
    return 0
  fi
  if [ "$rollback" = 1 ]; then
    echo "api: --rollback, changing $live -> $new"
    return 0
  fi
  {
    echo "Refusing: the live api image is"
    echo "  $live"
    echo "but this run would set it to"
    echo "  $new"
    echo "Pass the live api tag (api deploys go through deploy.yml), or add --rollback to change it on purpose."
  } >&2
  return 1
}

# oidc_subject_guard <bicepparam-prefix> <github-prefix>
#
# The deploy identity's federated credential trusts exactly '<prefix>:environment:production'. If the
# prefix in main.bicepparam isn't the one GitHub presents (the repo's OIDC subject setting, e.g. the
# immutable format with owner and repo IDs), every pipeline deploy fails at azure/login
# (AADSTS700213). An empty GitHub prefix means it couldn't be read (no gh CLI): warn and go on.
# Returns 0 to go on, 1 to stop; says why either way.
oidc_subject_guard() {
  local ours="$1" github="$2"
  if [ -z "$ours" ]; then
    echo "Refusing: no githubOidcSubjectPrefix found in main.bicepparam" >&2
    return 1
  fi
  if [ -z "$github" ]; then
    echo "OIDC subject: not checked (no gh CLI). Must equal the repo's sub_claim_prefix: $ours" >&2
    return 0
  fi
  if [ "$ours" = "$github" ]; then
    echo "OIDC subject: ${ours}:environment:production (matches GitHub)"
    return 0
  fi
  {
    echo "Refusing: main.bicepparam's githubOidcSubjectPrefix is"
    echo "  $ours"
    echo "but GitHub presents"
    echo "  $github"
    echo "Set githubOidcSubjectPrefix to GitHub's value exactly (never a wildcard)."
  } >&2
  return 1
}

# email_secrets_guard <resend-key> <hmac-secret>
#
# Catches a paste into the wrong prompt before anything is deployed: a Resend key starts with re_, and
# the shared secret is hex from `openssl rand -hex 32` (the api refuses to start with fewer than 32
# characters). Says what is wrong, never the value. Returns 0 to go on, 1 to stop.
email_secrets_guard() {
  local resend="$1" hmac="$2"
  case "$resend" in
    re_?*) ;;
    *) echo "RESEND_API_KEY must start with re_" >&2; return 1 ;;
  esac
  if ! [[ "$hmac" =~ ^[0-9a-f]{64}$ ]]; then
    echo "INBOUND_HMAC_SECRET must be 64 hex characters (openssl rand -hex 32)" >&2
    return 1
  fi
  return 0
}

# template_patch <app.json> <image>
#
# deploy.yml's JSON merge PATCH body for a new api image: properties.template only (env names and
# secretRefs, never secret values), revisionSuffix dropped (a reused suffix is a conflict) and null
# fields dropped (Azure fills its defaults). The image goes to the api container and to every init
# container (the migration runner), so migrations always match the code. An app without init
# containers (before infra/deploy.sh adds them) gets only the api container's image.
template_patch() {
  jq --arg image "$2" '{properties: {template: (
    .properties.template
    | del(.revisionSuffix)
    | .containers[0].image = $image
    | if ((.initContainers // []) | length) > 0 then .initContainers |= map(.image = $image) else . end
    | walk(if type == "object" then with_entries(select(.value != null)) else . end)
  )}}' "$1"
}

# revision_state <revision.json>
#
# For deploy.yml's wait: prints the revision's states and returns 0 (keep waiting), 1 (failed: stop
# now) or 2 (degraded: the caller stops after it holds for several polls). A failing init container
# (a migration error, a refused role) leaves provisioning "Provisioned" and shows in runningState, so
# the wait no longer runs into its 10-minute timeout with a generic message.
revision_state() {
  local provisioning running
  provisioning="$(jq -r '.properties.provisioningState // "unknown"' "$1")"
  running="$(jq -r '.properties.runningState // "unknown"' "$1")"
  echo "provisioning $provisioning, running $running$(jq -r '.properties.runningStateDetails // empty | " (\(.))"' "$1")"
  if [ "$provisioning" = "Failed" ] || [ "$running" = "Failed" ]; then
    jq -c '{provisioningError: .properties.provisioningError, runningStateDetails: .properties.runningStateDetails}' "$1"
    return 1
  fi
  [ "$running" = "Degraded" ] && return 2
  return 0
}

# init_state <replicas.json>
#
# For deploy.yml's wait, alongside revision_state: returns 1 when an init container of any replica of
# the latest revision has restarted twice or more (a restart loop), printing its state; else 0. Needed
# because a looping init container leaves the revision "Activating" and "Healthy" (seen live, 16 Dec
# 2026: the app role's ALTER refused on every start), which revision_state can't tell from a slow start.
# One restart is allowed: a brief database outage at start-up shouldn't fail a deploy.
init_state() {
  local looping
  looping="$(jq -c '[.value[]?.properties as $p | ($p.initContainers // [])[]
                    | select((.restartCount // 0) >= 2)
                    | {name, restartCount, runningState, runningStateDetails}]' "$1")"
  if [ "$looping" != "[]" ]; then
    echo "init container restarting: $looping"
    return 1
  fi
  return 0
}

# update_state <app.json> <previous-latest-revision> <image> [operation.json]
#
# For deploy.yml, right after the PATCH: did Azure turn the template change into a new revision?
# Returns 0 (a new latest revision runs <image>: go on to the traffic wait), 1 (the update failed:
# stop now) or 3 (nothing yet: keep polling; the caller stops after 2 minutes). On 19 Dec 2026 the
# PATCH was accepted (202), the app's provisioningState became Failed and no revision was ever
# created; the traffic wait only looked at revisions, so it ran into its 10-minute timeout. Azure's
# reason is only in the PATCH's async operation (Azure-AsyncOperation header), so the caller passes
# that operation's JSON when it has one: its error code and message are printed.
update_state() {
  local app="$1" previous="$2" image="$3" op="${4:-}" provisioning latest op_status
  provisioning="$(jq -r '.properties.provisioningState // "unknown"' "$app")"
  latest="$(jq -r '.properties.latestRevisionName // ""' "$app")"
  op_status=""
  [ -n "$op" ] && [ -s "$op" ] && op_status="$(jq -r '.status // ""' "$op")"
  echo "app provisioning $provisioning, latest revision ${latest:-none}${op_status:+, operation $op_status}"
  if [ "$op_status" = "Failed" ] || [ "$op_status" = "Canceled" ]; then
    jq -r '"Azure: \(.error.code // "no code"): \(.error.message // "no message")"' "$op"
    return 1
  fi
  if [ "$provisioning" = "Failed" ]; then
    echo "The app update failed before any revision was created (Azure's reason: the PATCH's async operation)"
    return 1
  fi
  if [ -n "$latest" ] && [ "$latest" != "$previous" ] \
     && [ "$(jq -r '.properties.template.containers[0].image' "$app")" = "$image" ]; then
    return 0
  fi
  return 3
}

# alert_email_guard <address>
#
# Part O PR 3: one plain address, as app/alerts.py's PLAIN_ADDRESS (Container Apps refuses an empty secret).
# 20 Dec 2026: "mailto:<address>", pasted from a mail link, got through the first version of this check and
# Azure refused the budget. Says what is wrong, never the value. Returns 0 to go on, 1 to stop.
alert_email_guard() {
  if ! [[ "$1" =~ ^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$ ]]; then
    echo "The alert email must be one plain address (name@domain.tld, no mailto:, no name or brackets)" >&2
    return 1
  fi
  return 0
}
