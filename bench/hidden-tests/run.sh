#!/usr/bin/env bash
# Run the hidden acceptance tests (plus the seed's original tests) against a checkout.
#   [BENCH_T10=stop|reject|merge] bench/hidden-tests/run.sh <path-to-checkout>
# The tests are copied into <checkout>/bench-hidden/ for the run and removed afterwards.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
target="$(cd "${1:?usage: run.sh <path-to-checkout>}" && pwd)"
dir="$target/bench-hidden"
out="$(mktemp -d)/results.json"

[ -d "$target/node_modules" ] || (cd "$target" && npm ci --silent)
rm -rf "$dir" && mkdir "$dir"
trap 'rm -rf "$dir"' EXIT
cp "$here"/helpers.js "$here"/*.test.js "$dir"/
for f in "$here"/../seed/test/*.test.js; do cp "$f" "$dir/seed-$(basename "$f")"; done

(cd "$target" && npx vitest run bench-hidden --reporter=json --outputFile="$out" >/dev/null 2>&1) || true
node "$here/summarize.mjs" "$out"
