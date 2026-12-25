#!/usr/bin/env bash
# =============================================================================
# Add delay (latency) to packets leaving a container (tc netem delay).
# Usage: bash scripts/set_delay.sh <container> <ms> [jitter_ms]
#   e.g. bash scripts/set_delay.sh origin 100        (origin feels "far away")
#        bash scripts/set_delay.sh edge2 80 20       (80 ms +/- 20 ms jitter)
# =============================================================================
set -euo pipefail
source "$(dirname "$0")/lib.sh"

if [[ $# -lt 2 ]]; then echo "Usage: $0 <container> <ms> [jitter_ms]"; exit 1; fi
TARGET="$(container_name "$1")"
MS="$2"
JITTER="${3:-0}"
require_running "$TARGET"

# Build the netem argument: "delay 100ms" or "delay 80ms 20ms".
if [[ "$JITTER" == "0" ]]; then
    ARGS="delay ${MS}ms"
else
    ARGS="delay ${MS}ms ${JITTER}ms"
fi

echo "Setting ${ARGS} on ${TARGET} (egress)"
apply_qdisc "$TARGET" "netem ${ARGS}"
