#!/usr/bin/env bash
# Deploy or update the Azure infrastructure (Part L). Run it yourself, in your own terminal:
#
#   infra/deploy.sh <api-image-tag> <embed-image-tag> [postgres-zone 1|2|3]
#
# The zone only matters when the server is created (README "Part L": RegionalAllocationFailed).
#
# Prompts for the Anthropic key (nordlight-prod) and REVIEW_PASSWORD without echoing them, passes
# them to Bicep through environment variables (main.bicepparam reads them; never a command-line
# argument, a file or the deployment history: they are @secure() params), shows what-if, and only
# deploys after you type y.
#
# Every run rotates the Postgres admin password (generated inside Bicep, never output) and writes it to
# the server, the api app and the load-kb job in the same deployment.
set -euo pipefail

RESOURCE_GROUP="${RESOURCE_GROUP:-rg-nordlight-prod}"
REGISTRY="ghcr.io/tomas-statkus"
cd "$(dirname "$0")"

if [ $# -lt 2 ] || [ $# -gt 3 ]; then
  echo "usage: $0 <api-image-tag> <embed-image-tag> [postgres-zone 1|2|3]   (commit SHAs already pushed to GHCR)" >&2
  exit 2
fi
api_image="$REGISTRY/nordlight-api:$1"
embed_image="$REGISTRY/nordlight-embed:$2"
zone="${3:-}"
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
echo "api:   $api_image"
echo "embed: $embed_image"
echo "Postgres zone: ${zone:-Azure picks}"

read -rsp "Anthropic API key (nordlight-prod workspace): " NORDLIGHT_ANTHROPIC_KEY; echo
read -rsp "REVIEW_PASSWORD (24+ characters): " NORDLIGHT_REVIEW_PASSWORD; echo
[ -n "$NORDLIGHT_ANTHROPIC_KEY" ] || { echo "Empty Anthropic key" >&2; exit 1; }
[ "${#NORDLIGHT_REVIEW_PASSWORD}" -ge 24 ] || { echo "REVIEW_PASSWORD must be 24+ characters: the URL is public and Basic auth has no rate limit yet" >&2; exit 1; }
export NORDLIGHT_ANTHROPIC_KEY NORDLIGHT_REVIEW_PASSWORD

args=(--resource-group "$RESOURCE_GROUP" --parameters main.bicepparam
      --parameters "apiImage=$api_image" "embedImage=$embed_image")
[ -z "$zone" ] || args+=(--parameters "postgresZone=$zone")

az deployment group what-if "${args[@]}"
read -rp "Deploy this? [y/N] " answer
[ "$answer" = "y" ] || { echo "Not deployed."; exit 1; }

az deployment group create --name "part-l-$(date +%Y%m%d-%H%M%S)" "${args[@]}" \
  --query "properties.outputs" -o json
