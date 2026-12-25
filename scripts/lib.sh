#!/usr/bin/env bash
# =============================================================================
# Shared helpers for all NetPlay bash scripts.  Usage:  source "$(dirname "$0")/lib.sh"
# =============================================================================

# Project root = the folder above scripts/ (works on the host AND inside the
# dashboard container, where the repo is mounted at /netplay).
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPTS_DIR="$ROOT/scripts"
RESULTS_DIR="$ROOT/results"
mkdir -p "$RESULTS_DIR"

# The small tools image (tc, tcpdump, dig, curl) built from chaos/Dockerfile.
TOOLS_IMAGE="${TOOLS_IMAGE:-netplay/tools:1.0}"

# Accept "edge1" or "netplay-edge1" and always return "netplay-edge1".
container_name() {
    local n="$1"
    if [[ "$n" == netplay-* ]]; then echo "$n"; else echo "netplay-$n"; fi
}

# True if the container exists and is running.
is_running() {
    [[ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" == "true" ]]
}

# Fail with a clear message if a container is not running.
require_running() {
    if ! is_running "$1"; then
        echo "ERROR: container $1 is not running. Start it with docker compose (see README.md)." >&2
        exit 1
    fi
}

# Make sure the tools image exists (it is built by "docker compose up --build").
require_tools_image() {
    if ! docker image inspect "$TOOLS_IMAGE" >/dev/null 2>&1; then
        echo "ERROR: image $TOOLS_IMAGE not found. Run: docker compose build chaos" >&2
        exit 1
    fi
}

# Run a shell command INSIDE the network namespace of another container.
# WHY: images like nginx/caddy have no "tc". A throw-away tools container that
# joins the target's network namespace (--network container:X) can change
# that namespace's qdiscs. It needs the NET_ADMIN capability to do so.
in_netns() {
    local target="$1"; shift
    require_tools_image
    docker run --rm --network "container:$target" --cap-add NET_ADMIN --cap-add NET_RAW \
        "$TOOLS_IMAGE" sh -c "$*"
}

# Shell snippet (run inside the tools container) that lists the network
# interfaces of the namespace, without loopback. "eth0@if12" -> "eth0".
LIST_DEVS="ip -o link show | awk -F': ' '{print \$2}' | cut -d@ -f1 | grep -v '^lo\$'"

# Apply a root qdisc (netem or tbf) to EVERY interface except loopback
# ("egress" = packets LEAVING the container). "replace" overwrites any old rule.
apply_qdisc() {
    local target="$1"; shift
    local qdisc="$*"
    in_netns "$target" "for dev in \$($LIST_DEVS); do \
        tc qdisc replace dev \$dev root $qdisc && echo \"\$dev: $qdisc\"; done; \
        echo '--- current qdiscs ---'; tc qdisc show | grep -v ' dev lo '"
}

# Pretty status words.
pass() { echo "PASS  $*"; }
fail() { echo "FAIL  $*"; }
info() { echo "INFO  $*"; }

# Timestamp for result file names, e.g. 20261225_171500.
ts() { date +%Y%m%d_%H%M%S; }
