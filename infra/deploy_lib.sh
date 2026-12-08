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
