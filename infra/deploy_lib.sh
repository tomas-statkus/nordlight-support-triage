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
