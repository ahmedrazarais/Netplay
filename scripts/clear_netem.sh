#!/usr/bin/env bash
# =============================================================================
# Remove any loss/delay/bandwidth rule from a container (back to normal).
# Usage: bash scripts/clear_netem.sh <container>      e.g. clear_netem.sh edge1
#        bash scripts/clear_netem.sh all              (all NetPlay containers)
# =============================================================================
set -euo pipefail
source "$(dirname "$0")/lib.sh"

if [[ $# -lt 1 ]]; then echo "Usage: $0 <container|all>"; exit 1; fi

clear_one() {
    local target="$1"
    if ! is_running "$target"; then echo "skip $target (not running)"; return 0; fi
    echo "Clearing qdisc rules on ${target}"
    # "tc qdisc del ... root" fails harmlessly if there is no rule -> "|| true".
    in_netns "$target" "for dev in \$($LIST_DEVS); do \
        tc qdisc del dev \$dev root 2>/dev/null || true; done; tc qdisc show | grep -v ' dev lo '"
}

if [[ "$1" == "all" ]]; then
    for c in origin edge1 edge2 edge3 haproxy caddy player; do
        clear_one "netplay-$c"
    done
else
    clear_one "$(container_name "$1")"
fi
