#!/usr/bin/env bash
# =============================================================================
# Limit outgoing bandwidth of a container with a Token Bucket Filter (tc tbf).
# Usage: bash scripts/set_bandwidth.sh <container> <rate>
#   e.g. bash scripts/set_bandwidth.sh edge1 500kbit
#        bash scripts/set_bandwidth.sh edge1 2mbit
# TBF idea: tokens drip into a bucket at <rate>; a packet may leave only if
# there are enough tokens. "burst" = bucket size, "latency" = max queue wait.
# =============================================================================
set -euo pipefail
source "$(dirname "$0")/lib.sh"

if [[ $# -lt 2 ]]; then echo "Usage: $0 <container> <rate e.g. 500kbit|2mbit>"; exit 1; fi
TARGET="$(container_name "$1")"
RATE="$2"
require_running "$TARGET"

echo "Limiting ${TARGET} egress to ${RATE}"
apply_qdisc "$TARGET" "tbf rate ${RATE} burst 32kbit latency 400ms"
