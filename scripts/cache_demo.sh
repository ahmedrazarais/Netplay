#!/usr/bin/env bash
# =============================================================================
# CDN cache demo: request every DASH file twice directly from ONE edge and
# show MISS (first time, fetched from origin) then HIT (served from cache),
# with the response time of each. Then print each edge's /stats.
# Usage: bash scripts/cache_demo.sh [edge_url]
#   default edge_url = http://localhost:8081 (edge1). Inside Docker: http://edge1
# Tip: make the origin "far away" first to see a big difference:
#   bash scripts/set_delay.sh origin 100
# =============================================================================
set -euo pipefail
source "$(dirname "$0")/lib.sh"

EDGE_URL="${1:-${EDGE1_URL:-http://localhost:8081}}"

# video-prep uses fixed names: representations 0,1,2 = 240p/480p/720p video,
# 3 = audio. Request each init segment + the first 3 chunks of each.
FILES="manifest.mpd"
for rep in 0 1 2 3; do
    FILES="$FILES init-${rep}.m4s"
    for n in 00001 00002 00003; do FILES="$FILES chunk-${rep}-${n}.m4s"; done
done

printf "%-22s %-10s %-10s %-10s %-10s\n" "file" "1st" "time(s)" "2nd" "time(s)"
for f in $FILES; do
    # -D - prints headers to stdout; -o /dev/null discards the body;
    # -w prints the total time. We pick X-Cache-Status out of the headers.
    r1="$(curl -s -D - -o /dev/null -w 'TIME %{time_total}' "$EDGE_URL/dash/$f" | tr -d '\r')"
    r2="$(curl -s -D - -o /dev/null -w 'TIME %{time_total}' "$EDGE_URL/dash/$f" | tr -d '\r')"
    s1="$(echo "$r1" | grep -i '^x-cache-status' | awk '{print $2}')"
    s2="$(echo "$r2" | grep -i '^x-cache-status' | awk '{print $2}')"
    t1="$(echo "$r1" | grep '^TIME' | awk '{print $2}')"
    t2="$(echo "$r2" | grep '^TIME' | awk '{print $2}')"
    printf "%-22s %-10s %-10s %-10s %-10s\n" "$f" "${s1:--}" "$t1" "${s2:--}" "$t2"
done

echo
echo "Per-edge counters (/stats):"
for e in 1 2 3; do
    if [[ "$EDGE_URL" == http://localhost* ]]; then u="http://localhost:808${e}/stats"; else u="http://edge${e}/stats"; fi
    echo "  edge${e}: $(curl -s --max-time 2 "$u" || echo 'unreachable')"
done
