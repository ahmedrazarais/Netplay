#!/usr/bin/env bash
# =============================================================================
# Turn nginx rate limiting at the ORIGIN on or off, then reload nginx.
# Usage: bash scripts/toggle_ratelimit.sh on|off|status
#
# How it works: origin/conf.d/default.conf always defines the zone
#   limit_req_zone $binary_remote_addr zone=perip:10m rate=5r/s;
# and includes origin/ratelimit/active.conf inside /dash/ and /static/.
# "on" writes a limit_req line into that file; "off" writes only a comment.
# "nginx -s reload" applies it with zero downtime (new workers, old ones finish).
# =============================================================================
set -euo pipefail
source "$(dirname "$0")/lib.sh"

STATE="${1:-status}"
FILE="$ROOT/origin/ratelimit/active.conf"
ORIGIN="netplay-origin"

case "$STATE" in
    on)
        # burst=10 : allow short bursts of up to 10 extra requests
        # nodelay  : serve the burst immediately instead of queueing/slowing it
        # Anything beyond rate + burst is answered with 429 (limit_req_status).
        cat > "$FILE" <<'EOF'
# Rate limiting is ON (written by scripts/toggle_ratelimit.sh).
# 5 requests/second per client IP, bursts of up to 10 extra requests, then 429.
limit_req zone=perip burst=10 nodelay;
EOF
        ;;
    off)
        cat > "$FILE" <<'EOF'
# Rate limiting is OFF.
# scripts/toggle_ratelimit.sh on  -> writes a "limit_req" line here and reloads nginx.
# scripts/toggle_ratelimit.sh off -> restores this comment-only file.
EOF
        ;;
    status)
        if grep -q '^limit_req' "$FILE"; then echo "Rate limiting: ON"; else echo "Rate limiting: OFF"; fi
        exit 0
        ;;
    *)
        echo "Usage: $0 on|off|status"; exit 1 ;;
esac

require_running "$ORIGIN"
# Test the config first; only reload if it is valid.
docker exec "$ORIGIN" nginx -t
docker exec "$ORIGIN" nginx -s reload
echo "Rate limiting is now: $(echo "$STATE" | tr a-z A-Z) (origin reloaded)"
