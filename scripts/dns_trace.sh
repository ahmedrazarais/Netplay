#!/usr/bin/env bash
# =============================================================================
# Show every step of a DNS lookup, the way a recursive resolver walks it.
# Usage: bash scripts/dns_trace.sh [name] [region a|b]
#   bash scripts/dns_trace.sh www.netplay.test a
#   bash scripts/dns_trace.sh www.netplay.test b
# Runs dig inside client-a or client-b (profile "dns").
# =============================================================================
set -euo pipefail
source "$(dirname "$0")/lib.sh"

NAME="${1:-www.netplay.test}"
REGION="${2:-a}"
CLIENT="netplay-client-${REGION}"
ROOT_NS=172.31.0.10
TLD_NS=172.31.0.11
AUTH_NS=172.31.0.12
if [[ "$REGION" == "a" ]]; then RESOLVER=172.31.1.53; else RESOLVER=172.31.2.53; fi
require_running "$CLIENT"

# dig options: +norecurse = "do not do the work for me, just tell me what YOU know"
#              +noall +answer +authority +additional = show only these sections
D="dig +norecurse +noall +answer +authority +additional +nocomments"

echo "############ DNS walk for ${NAME} from region ${REGION^^} (${CLIENT}) ############"
echo
echo "STEP 1 - ask the ROOT server (${ROOT_NS}). Expect a REFERRAL to the .test TLD (NS + glue):"
docker exec "$CLIENT" $D @"$ROOT_NS" "$NAME" A
echo
echo "STEP 2 - ask the TLD server for .test (${TLD_NS}). Expect a REFERRAL to the domain's NS:"
docker exec "$CLIENT" $D @"$TLD_NS" "$NAME" A
echo
echo "STEP 3 - ask the AUTHORITATIVE server (${AUTH_NS}). Expect the ANSWER (aa flag):"
echo "         (the answer depends on the region of the asker - geo DNS 'view')"
docker exec "$CLIENT" dig +norecurse "@$AUTH_NS" "$NAME" A | grep -E 'flags:|IN\s+A|IN\s+MX|IN\s+CNAME' || true
echo
echo "STEP 4 - what a normal app does: ask the regional RECURSIVE resolver (${RESOLVER})"
echo "         which performs steps 1-3 itself and caches the result for the TTL:"
docker exec "$CLIENT" dig "@$RESOLVER" "$NAME" A +noall +answer +stats | grep -vE '^;; (WHEN|MSG SIZE)' || true
echo
echo "STEP 5 - the same walk done automatically by dig +trace (starting at our root):"
docker exec "$CLIENT" dig +trace "@$ROOT_NS" "$NAME" A 2>&1 | grep -vE '^;; (Received|global)' || true
