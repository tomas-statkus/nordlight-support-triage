// Non-secret parameters. The image tags are set by deploy.sh (--parameters overrides these);
// the Anthropic key and review password are prompted for there and never written to a file.
using 'main.bicep'

// The region every resource goes in; deploy.sh refuses a resource group elsewhere, so nothing splits.
// North Europe, not Sweden Central: B1MS got RegionalAllocationFailed there in zones 1, 2 and 3
// (8 Dec 2026). README "Part L".
param location = 'northeurope'
param githubRepo = 'tomas-statkus/nordlight-support-triage'
param apiImage = 'ghcr.io/tomas-statkus/nordlight-api:main'
param embedImage = 'ghcr.io/tomas-statkus/nordlight-embed:main'
param anthropicModel = 'claude-haiku-5-5'
param anthropicApiKey = readEnvironmentVariable('NORDLIGHT_ANTHROPIC_KEY', '')
param reviewPassword = readEnvironmentVariable('NORDLIGHT_REVIEW_PASSWORD', '')
