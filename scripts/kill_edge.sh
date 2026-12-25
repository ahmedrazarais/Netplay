#!/usr/bin/env bash
# =============================================================================
# Stop an edge container to simulate a dead server.
# Usage: bash scripts/kill_edge.sh <edge1|edge2|edge3>
# HAProxy notices after 3 failed health checks (~6 s) and stops using it.
# =============================================================================
set -euo pipefail
source "$(dirname "$0")/lib.sh"

if [[ $# -lt 1 ]]; then echo "Usage: $0 <edge1|edge2|edge3>"; exit 1; fi
TARGET="$(container_name "$1")"
case "$TARGET" in
    netplay-edge1|netplay-edge2|netplay-edge3) ;;
    *) echo "ERROR: only edge1, edge2, edge3 can be killed with this script"; exit 1 ;;
esac

echo "Stopping ${TARGET} at $(date +%T)"
# -t 1: give nginx 1 second to exit, then force it.
docker stop -t 1 "$TARGET"
echo "Stopped. Watch HAProxy mark it DOWN: http://localhost:8404/stats"
