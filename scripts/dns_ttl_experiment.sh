#!/usr/bin/env bash
# =============================================================================
# TTL experiment: how long do viewers keep using an OLD (dead) server address
# after we change DNS?  Answer: up to the record's TTL, because resolvers cache.
#
# Usage: bash scripts/dns_ttl_experiment.sh <ttl_seconds> [timeout_seconds]
#   bash scripts/dns_ttl_experiment.sh 5
#   bash scripts/dns_ttl_experiment.sh 60
#
# Steps:
#  1. Write region A's zone with "www <TTL> A edge1" (new serial), wait for reload.
#  2. Flush resolver-a's cache, query once -> the answer is now cached for TTL s.
#  3. "Failover": change www to edge3 (bigger serial). Start the clock.
#  4. Every 1 s ask resolver-a; stop when it returns edge3. That time = measured
#     propagation delay (should be close to the TTL).
#  5. Restore the original zone file and restart the authoritative server.
# Output: results/dns_ttl_<ttl>_<timestamp>.json
# =============================================================================
set -euo pipefail
source "$(dirname "$0")/lib.sh"

TTL="${1:?Usage: $0 <ttl_seconds> [timeout_seconds]}"
TIMEOUT="${2:-$((TTL + 30))}"
ZONE="$ROOT/dns/auth/db.netplay.test.region-a"
BACKUP="$ZONE.bak"
CLIENT="netplay-client-a"
RESOLVER_C="netplay-resolver-a"
RESOLVER_IP="172.31.1.53"
OLD_IP="172.30.0.11"   # edge1
NEW_IP="172.30.0.13"   # edge3
for c in "$CLIENT" "$RESOLVER_C" netplay-dns-auth; do require_running "$c"; done

# Writes the region-A zone file with a given serial, TTL and www address.
write_zone() {
    local serial="$1" ttl="$2" ip="$3"
    cat > "$ZONE" <<EOF
; TEMPORARY file written by scripts/dns_ttl_experiment.sh (original saved as .bak)
\$ORIGIN netplay.test.
\$TTL 300
@       IN SOA  ns1.netplay.test. hostmaster.netplay.test. ( ${serial} 3600 600 86400 30 )
@       IN NS   ns1.netplay.test.
ns1     IN A    172.31.0.12
@       IN A    172.30.0.20
lb      IN A    172.30.0.20
www  ${ttl} IN A    ${ip}
origin  IN A    172.30.0.10
edge1   IN A    172.30.0.11
edge2   IN A    172.30.0.12
edge3   IN A    172.30.0.13
web     IN A    172.30.0.30
@       IN MX   10 mail.netplay.test.
mail    IN A    172.31.0.25
EOF
}

# Ask the authoritative server directly (as region A) until it serves "ip".
wait_auth() {
    local ip="$1"
    for _ in $(seq 1 20); do
        if docker exec "$CLIENT" dig +short @172.31.0.12 www.netplay.test A | grep -qx "$ip"; then return 0; fi
        sleep 1
    done
    echo "ERROR: authoritative server did not reload the zone"; return 1
}

restore() {
    if [[ -f "$BACKUP" ]]; then
        mv "$BACKUP" "$ZONE"
        # Original file has a LOWER serial, so "reload" would ignore it -> restart.
        docker restart netplay-dns-auth >/dev/null
        docker exec "$RESOLVER_C" unbound-control flush www.netplay.test >/dev/null 2>&1 || true
        echo "Restored original zone file and restarted netplay-dns-auth."
    fi
}
trap restore EXIT

cp "$ZONE" "$BACKUP"
BASE_SERIAL="$(date +%s)"

echo "1) Setting www = ${OLD_IP} (edge1) with TTL=${TTL}s"
write_zone "$BASE_SERIAL" "$TTL" "$OLD_IP"
wait_auth "$OLD_IP"

echo "2) Flushing resolver cache and priming it"
docker exec "$RESOLVER_C" unbound-control flush www.netplay.test >/dev/null
docker exec "$CLIENT" dig +noall +answer @"$RESOLVER_IP" www.netplay.test A

echo "3) FAILOVER: changing www -> ${NEW_IP} (edge3)"
write_zone "$((BASE_SERIAL + 1))" "$TTL" "$NEW_IP"
wait_auth "$NEW_IP"
T0="$(date +%s.%N)"

echo "4) Polling resolver-a every 1 s until it returns the new address (timeout ${TIMEOUT}s)"
SEEN=""
while true; do
    NOW="$(date +%s.%N)"
    ELAPSED="$(python3 -c "print(round($NOW - $T0, 1))")"
    ANSWER="$(docker exec "$CLIENT" dig +noall +answer @"$RESOLVER_IP" www.netplay.test A | awk '{print $2, $5}')"
    echo "   t=${ELAPSED}s  resolver says: ${ANSWER}   (format: remaining-TTL IP)"
    if echo "$ANSWER" | grep -q "$NEW_IP"; then SEEN="$ELAPSED"; break; fi
    if python3 -c "import sys; sys.exit(0 if $ELAPSED > $TIMEOUT else 1)"; then break; fi
    sleep 1
done

OUT="$RESULTS_DIR/dns_ttl_${TTL}_$(ts).json"
if [[ -n "$SEEN" ]]; then
    echo "RESULT: with TTL=${TTL}s, region A switched to the new edge after ${SEEN}s"
    echo "{\"ttl_s\": ${TTL}, \"switch_after_s\": ${SEEN}, \"timeout_s\": ${TIMEOUT}}" > "$OUT"
else
    echo "RESULT: no switch within ${TIMEOUT}s"
    echo "{\"ttl_s\": ${TTL}, \"switch_after_s\": null, \"timeout_s\": ${TIMEOUT}}" > "$OUT"
fi
echo "Saved $OUT"
