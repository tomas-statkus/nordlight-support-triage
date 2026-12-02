#!/usr/bin/env bash
# Claude Code Stop hook: "done" means linted and tested.
# Exit 2 sends the output back to Claude and stops it from ending its turn.
set -u
cd "${CLAUDE_PROJECT_DIR:-$(dirname "$0")/../..}" || exit 2

VENV=.venv/bin
if [ ! -x "$VENV/ruff" ] || [ ! -x "$VENV/pytest" ]; then
  echo "Stop hook: $VENV/ruff or $VENV/pytest missing; run: pip install -r requirements.txt" >&2
  exit 2
fi

lint_paths=(eval)
[ -d service ] && lint_paths=(service eval)

failed=0
if ! out=$("$VENV/ruff" check "${lint_paths[@]}" 2>&1); then
  echo "ruff check failed:" >&2; echo "$out" >&2; failed=1
fi
if ! out=$("$VENV/pytest" -q eval/tests 2>&1); then
  echo "pytest -q eval/tests failed:" >&2; echo "$out" | tail -40 >&2; failed=1
fi
if [ -d service ]; then
  if ! out=$(cd service && "../$VENV/pytest" -q 2>&1); then
    echo "pytest -q (service) failed:" >&2; echo "$out" | tail -40 >&2; failed=1
  fi
fi

[ "$failed" -eq 0 ] || exit 2
exit 0
