#!/usr/bin/env bash
set -euo pipefail

with_browser=0
out=""
for arg in "$@"; do
  case "$arg" in
    --with-browser) with_browser=1 ;;
    *) out="$arg" ;;
  esac
done

sha="$(git rev-parse --short HEAD)"
out="${out:-/tmp/opencode/review-evidence-${sha}.log}"
mkdir -p "$(dirname "$out")"

{
  echo "# review evidence"
  echo "commit: $(git rev-parse HEAD)"
  echo "date: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo "## status"
  git status --short
  echo
  echo "## diffstat"
  git diff --stat
  echo
  echo "## backend"
  just check
  echo
  echo "## frontend"
  just frontend-check
  if [[ "$with_browser" == "1" ]]; then
    echo
    echo "## browser"
    just frontend-verify
  fi
} 2>&1 | tee "$out"

echo "review evidence: $out"
