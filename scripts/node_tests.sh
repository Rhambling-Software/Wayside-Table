#!/bin/sh
# Run node's test runner over one glob, and fail when it finds no tests.
#
#   sh scripts/node_tests.sh "scripts/tests/*.test.mjs"
#
# `node --test` passes when nothing matches. In CI the Foundry module's tests
# were bind-mounted from a path the runner's Docker daemon cannot see, so the
# step was green on zero tests (#1674). ci.yml now pipes the files in instead.
set -eu

tap="$(mktemp)"
trap 'rm -f "$tap"' EXIT

node --test \
  --test-reporter=spec --test-reporter-destination=stdout \
  --test-reporter=tap --test-reporter-destination="$tap" \
  "$1"

if ! grep -q '^# tests [1-9]' "$tap"; then
  echo "No tests ran for $1" >&2
  exit 1
fi
