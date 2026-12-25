#!/usr/bin/env bash
# =============================================================================
# Drop a percentage of packets leaving a container (tc netem loss).
# Usage: bash scripts/set_loss.sh <container> <percent>
#   e.g. bash scripts/set_loss.sh edge1 5      (5 % of edge1's outgoing packets are lost)
# Undo:  bash scripts/clear_netem.sh edge1
# =============================================================================
set -euo pipefail
source "$(dirname "$0")/lib.sh"

if [[ $# -lt 2 ]]; then echo "Usage: $0 <container> <percent>"; exit 1; fi
TARGET="$(container_name "$1")"
PERCENT="$2"
require_running "$TARGET"

# 0 % = remove the rule completely (cleaner than "loss 0%").
if [[ "$PERCENT" == "0" || "$PERCENT" == "0.0" ]]; then
    exec bash "$SCRIPTS_DIR/clear_netem.sh" "$TARGET"
fi

echo "Setting ${PERCENT}% packet loss on ${TARGET} (egress)"
# netem "loss X%": each outgoing packet is dropped with probability X %.
apply_qdisc "$TARGET" "netem loss ${PERCENT}%"
