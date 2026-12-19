#!/usr/bin/env bash
# Deploy or update the Azure infrastructure (Part L). Run it yourself, in your own terminal:
#
#   infra/deploy.sh <api-image-tag> <embed-image-tag> [postgres-zone 1|2|3] [--rollback]
#
# The api tag must be the LIVE one: this script always sets the api image to it, so an older SHA after
# a pipeline deploy would roll production back. A different tag is refused unless --rollback.
#
# The zone only matters when the server is created (README "Part L": RegionalAllocationFailed).
#
# Prompts for the Anthropic key (nordlight-prod), REVIEW_PASSWORD, the Resend key and the inbound email
# secret without echoing them (enter the same values every time: each run writes all four), passes
# them to Bicep through environment variables (main.bicepparam reads them; never a command-line
# argument, a file or the deployment history: they are @secure() params), shows what-if, and only
# deploys after you type y.
#
# Every run rotates the Postgres admin password (generated inside Bicep, never output) and writes it to
# the server, the api app and the load-kb job in the same deployment.
set -euo pipefail

RESOURCE_GROUP="${RESOURCE_GROUP:-rg-nordlight-prod}"
REGISTRY="ghcr.io/tomas-statkus"
GITHUB_REPO="tomas-statkus/nordlight-support-triage"
cd "$(dirname "$0")"
source ./deploy_lib.sh

rollback=0
positional=()
for arg in "$@"; do
  case "$arg" in
    --rollback) rollback=1 ;;
    -*) echo "unknown option: $arg" >&2; exit 2 ;;
    *) positional+=("$arg") ;;
  esac
done
if [ "${#positional[@]}" -lt 2 ] || [ "${#positional[@]}" -gt 3 ]; then
  echo "usage: $0 <api-image-tag> <embed-image-tag> [postgres-zone 1|2|3] [--rollback]" >&2
  echo "  Tags are commit SHAs already in GHCR. Pass the LIVE api tag: a different one is refused" >&2
  echo "  unless --rollback, because deploy.sh always sets the api image to the tag it is given." >&2
  exit 2
fi
api_image="$REGISTRY/nordlight-api:${positional[0]}"
embed_image="$REGISTRY/nordlight-embed:${positional[1]}"
zone="${positional[2]:-}"
case "$zone" in ""|1|2|3) ;; *) echo "postgres-zone must be 1, 2 or 3" >&2; exit 2;; esac

az account show --query "{subscription: name, user: user.name}" -o table
# One region for everything: the resource group must be where main.bicepparam puts the resources.
region="$(sed -n "s/^param location = '\([a-z0-9]*\)'.*/\1/p" main.bicepparam)"
group_region="$(az group show -n "$RESOURCE_GROUP" --query location -o tsv)"
if [ -z "$region" ] || [ "$region" != "$group_region" ]; then
  echo "main.bicepparam says location '$region', but $RESOURCE_GROUP is in '$group_region'. No split regions." >&2
  exit 1
fi
echo "Resource group: $RESOURCE_GROUP ($group_region)"

# Before any prompt: a tag that isn't the live one would silently roll the api back. "No app" is a
# count of 0 from list, never an az error read as empty (set -e stops on a failed az call).
api_count="$(az containerapp list -g "$RESOURCE_GROUP" --query "length([?name=='api'])" -o tsv)"
live_api_image=""
if [ "$api_count" != 0 ]; then
  live_api_image="$(az containerapp show -n api -g "$RESOURCE_GROUP" --query "properties.template.containers[0].image" -o tsv)"
fi
api_tag_guard "$live_api_image" "$api_image" "$rollback" || exit 1

# The federated credential must trust exactly the subject GitHub presents, or every pipeline deploy
# fails at azure/login. With gh installed, a failed read stops the script (set -e), never "unchecked".
oidc_prefix="$(sed -n "s/^param githubOidcSubjectPrefix = '\([^']*\)'.*/\1/p" main.bicepparam)"
github_prefix=""
if command -v gh > /dev/null; then
  github_prefix="$(gh api "repos/$GITHUB_REPO/actions/oidc/customization/sub" --jq .sub_claim_prefix)"
fi
oidc_subject_guard "$oidc_prefix" "$github_prefix" || exit 1

echo "api:   $api_image"
echo "embed: $embed_image"
echo "Postgres zone: ${zone:-Azure picks}"

read -rsp "Anthropic API key (nordlight-prod workspace): " NORDLIGHT_ANTHROPIC_KEY; echo
read -rsp "REVIEW_PASSWORD (24+ characters): " NORDLIGHT_REVIEW_PASSWORD; echo
[ -n "$NORDLIGHT_ANTHROPIC_KEY" ] || { echo "Empty Anthropic key" >&2; exit 1; }
[ "${#NORDLIGHT_REVIEW_PASSWORD}" -ge 24 ] || { echo "REVIEW_PASSWORD must be 24+ characters: the URL is public and Basic auth has no rate limit yet" >&2; exit 1; }
# The email channel (Part N). The second must equal the email worker's secret of the same name.
read -rsp "RESEND_API_KEY (sending-only, taskwirehq.com): " NORDLIGHT_RESEND_API_KEY; echo
read -rsp "INBOUND_HMAC_SECRET (as in the email worker): " NORDLIGHT_INBOUND_HMAC_SECRET; echo
email_secrets_guard "$NORDLIGHT_RESEND_API_KEY" "$NORDLIGHT_INBOUND_HMAC_SECRET" || exit 1
# Alerts (Part O PR 3): the api's alert emails and the Azure budget's go here. Silent like the secrets, so
# the address isn't left in the terminal's scrollback.
read -rsp "Alert email (ALERT_TO and the Azure budget's contact): " NORDLIGHT_ALERT_EMAIL; echo
alert_email_guard "$NORDLIGHT_ALERT_EMAIL" || exit 1
export NORDLIGHT_ANTHROPIC_KEY NORDLIGHT_REVIEW_PASSWORD NORDLIGHT_RESEND_API_KEY NORDLIGHT_INBOUND_HMAC_SECRET \
  NORDLIGHT_ALERT_EMAIL

args=(--resource-group "$RESOURCE_GROUP" --parameters main.bicepparam
      --parameters "apiImage=$api_image" "embedImage=$embed_image")
[ -z "$zone" ] || args+=(--parameters "postgresZone=$zone")

az deployment group what-if "${args[@]}"
read -rp "Deploy this? [y/N] " answer
[ "$answer" = "y" ] || { echo "Not deployed."; exit 1; }

az deployment group create --name "part-l-$(date +%Y%m%d-%H%M%S)" "${args[@]}" \
  --query "properties.outputs" -o json
