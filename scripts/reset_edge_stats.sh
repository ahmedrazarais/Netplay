#!/usr/bin/env bash
# =============================================================================
# Reset the /stats hit/miss counters of all running edges by emptying the
# cache.log file they are computed from. (The cache itself is NOT cleared.)
# Usage: bash scripts/reset_edge_stats.sh
# To also empty the CACHE (next requests become MISS):
#        bash scripts/reset_edge_stats.sh --purge-cache
# =============================================================================
set -euo pipefail
source "$(dirname "$0")/lib.sh"

for e in edge1 edge2 edge3; do
    c="netplay-$e"
    if ! is_running "$c"; then echo "skip $c (not running)"; continue; fi
    # ": > file" truncates the file to 0 bytes; nginx keeps appending to it.
    docker exec "$c" sh -c ': > /var/log/nginx/cache.log'
    echo "reset counters on $c"
    if [[ "${1:-}" == "--purge-cache" ]]; then
        # Delete cached files, then restart so nginx forgets the keys in memory.
        docker exec "$c" sh -c 'rm -rf /var/cache/nginx/edge/*'
        docker restart "$c" >/dev/null
        echo "purged cache on $c (restarted)"
    fi
done
