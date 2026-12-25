#!/usr/bin/env bash
# =============================================================================
# Start a stopped edge again.
# Usage: bash scripts/revive_edge.sh <edge1|edge2|edge3>
# HAProxy marks it UP after 2 successful health checks (~4 s).
# Note: its cache survives a stop/start (container filesystem is kept).
# =============================================================================
set -euo pipefail
source "$(dirname "$0")/lib.sh"

if [[ $# -lt 1 ]]; then echo "Usage: $0 <edge1|edge2|edge3>"; exit 1; fi
TARGET="$(container_name "$1")"
case "$TARGET" in
    netplay-edge1|netplay-edge2|netplay-edge3) ;;
    *) echo "ERROR: only edge1, edge2, edge3"; exit 1 ;;
esac

echo "Starting ${TARGET} at $(date +%T)"
docker start "$TARGET"
echo "Started. HAProxy needs 2 good health checks (~4 s) before sending traffic."
