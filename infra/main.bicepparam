// Non-secret parameters. The image tags are set by deploy.sh (--parameters overrides these);
// the Anthropic key and review password are prompted for there and never written to a file.
using 'main.bicep'

param githubRepo = 'tomas-statkus/nordlight-support-triage'
param apiImage = 'ghcr.io/tomas-statkus/nordlight-api:main'
param embedImage = 'ghcr.io/tomas-statkus/nordlight-embed:main'
param anthropicModel = 'claude-haiku-5-5'
param anthropicApiKey = readEnvironmentVariable('NORDLIGHT_ANTHROPIC_KEY', '')
param reviewPassword = readEnvironmentVariable('NORDLIGHT_REVIEW_PASSWORD', '')
