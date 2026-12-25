#!/usr/bin/env bash
# =============================================================================
# Switch HAProxy's load-balancing algorithm (recreates the haproxy container).
# Usage: bash scripts/set_lb_algo.sh roundrobin|leastconn
# Host only (needs "docker compose"). Check the result in the X-LB-Server
# header:  for i in $(seq 6); do curl -sI localhost:8000/dash/manifest.mpd | grep -i x-lb; done
# =============================================================================
set -euo pipefail
source "$(dirname "$0")/lib.sh"

ALGO="${1:?Usage: $0 roundrobin|leastconn}"
case "$ALGO" in roundrobin|leastconn) ;; *) echo "algorithm must be roundrobin or leastconn"; exit 1 ;; esac

cd "$ROOT"
# LB_ALGO is passed into the container and read by haproxy.cfg as "${LB_ALGO}".
LB_ALGO="$ALGO" docker compose up -d --no-deps --force-recreate haproxy
echo "HAProxy now uses: $ALGO   (to make it permanent set LB_ALGO=$ALGO in .env)"
