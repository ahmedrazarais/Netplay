#!/usr/bin/env bash
# =============================================================================
# Print hit/miss counters of all three edges (their /stats endpoints).
# Usage: bash scripts/edge_stats.sh
# =============================================================================
set -uo pipefail
source "$(dirname "$0")/lib.sh"

for e in 1 2 3; do
    echo "edge${e}: $(curl -s --max-time 2 "http://localhost:808${e}/stats" || echo 'unreachable (stopped?)')"
done
