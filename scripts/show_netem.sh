#!/usr/bin/env bash
# =============================================================================
# Show the current queueing disciplines (qdiscs) of a container.
# Usage: bash scripts/show_netem.sh <container>
# "noqueue" = no rule; "netem ... loss 5%" or "tbf rate ..." = rule active.
# =============================================================================
set -euo pipefail
source "$(dirname "$0")/lib.sh"

if [[ $# -lt 1 ]]; then echo "Usage: $0 <container>"; exit 1; fi
TARGET="$(container_name "$1")"
require_running "$TARGET"
# "-s" adds statistics: packets sent and DROPPED by the rule.
in_netns "$TARGET" "tc -s qdisc show"
