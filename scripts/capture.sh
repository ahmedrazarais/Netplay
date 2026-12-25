#!/usr/bin/env bash
# =============================================================================
# Capture packets of one container into a .pcap file for Wireshark.
# Usage: bash scripts/capture.sh <container> [seconds] [tcpdump filter]
#   bash scripts/capture.sh edge1 15 "tcp port 80"
#   bash scripts/capture.sh mail-netplay 20 "tcp port 25"     (SMTP between servers)
#   bash scripts/capture.sh caddy 15 "udp port 8443"          (QUIC / HTTP/3)
#   bash scripts/capture.sh resolver-a 15 "port 53"           (DNS recursion walk)
# Output: results/capture_<container>_<timestamp>.pcap
# In Codespaces: right-click the file in the Explorer -> Download, then open
# it in Wireshark on your own computer.
# =============================================================================
set -euo pipefail
source "$(dirname "$0")/lib.sh"

if [[ $# -lt 1 ]]; then echo "Usage: $0 <container> [seconds] [filter]"; exit 1; fi
TARGET="$(container_name "$1")"
SECS="${2:-10}"
FILTER="${3:-}"
require_running "$TARGET"
require_tools_image

OUT="$RESULTS_DIR/capture_${TARGET#netplay-}_$(ts).pcap"
echo "Capturing on ${TARGET} for ${SECS}s (filter: '${FILTER:-none}') -> ${OUT}"
echo "Generate traffic now (curl, player, send_mail.py ...)."

# A tools container joins the target's network namespace and runs tcpdump:
#   -i any : all interfaces   -U : write packets immediately
#   -s 0   : full packets     -w - : write pcap to stdout (we redirect it to the file)
# Writing to stdout avoids volume-path problems when run from the dashboard.
docker run --rm --network "container:$TARGET" --cap-add NET_ADMIN --cap-add NET_RAW \
    "$TOOLS_IMAGE" timeout "$SECS" tcpdump -i any -U -s 0 -w - $FILTER > "$OUT" || true

echo "Saved $(wc -c < "$OUT") bytes to $OUT"
