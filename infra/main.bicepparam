// Non-secret parameters. The image tags are set by deploy.sh (--parameters overrides these);
// the secrets below are prompted for there and never written to a file.
using 'main.bicep'

// The region every resource goes in; deploy.sh refuses a resource group elsewhere, so nothing splits.
// North Europe, not Sweden Central: B1MS got RegionalAllocationFailed there in zones 1, 2 and 3
// (8 Dec 2026). README "Part L".
param location = 'northeurope'
// GitHub's OIDC subject prefix, exactly as the repo presents it. The repo uses the immutable format
// (use_immutable_subject): names plus owner and repo IDs, so a renamed or re-created repo with the same
// name doesn't match. deploy.sh checks it equals
// `gh api repos/tomas-statkus/nordlight-support-triage/actions/oidc/customization/sub --jq .sub_claim_prefix`.
param githubOidcSubjectPrefix = 'repo:tomas-statkus@122392826/nordlight-support-triage@1470609076'
param apiImage = 'ghcr.io/tomas-statkus/nordlight-api:main'
param embedImage = 'ghcr.io/tomas-statkus/nordlight-embed:main'
param anthropicModel = 'claude-haiku-5-5'
param anthropicApiKey = readEnvironmentVariable('NORDLIGHT_ANTHROPIC_KEY', '')
param reviewPassword = readEnvironmentVariable('NORDLIGHT_REVIEW_PASSWORD', '')
param resendApiKey = readEnvironmentVariable('NORDLIGHT_RESEND_API_KEY', '')
param inboundHmacSecret = readEnvironmentVariable('NORDLIGHT_INBOUND_HMAC_SECRET', '')
param alertEmail = readEnvironmentVariable('NORDLIGHT_ALERT_EMAIL', '')
