#!/usr/bin/env bash
# =============================================================================
# NetPlay end-to-end checks. Prints PASS / FAIL / SKIP per check and saves a
# summary to results/test_summary.txt.
# Usage:  bash scripts/test_all.sh
# Needs the core lab running. DNS and mail checks are SKIPPED (not failed) if
# their profiles are not running. Takes about 1 minute.
# Works from the host (default URLs) and from the dashboard (env URLs).
# =============================================================================
set -uo pipefail
source "$(dirname "$0")/lib.sh"

LB_URL="${LB_URL:-http://localhost:8000}"
EDGE1_URL="${EDGE1_URL:-http://localhost:8081}"
SUMMARY="$RESULTS_DIR/test_summary.txt"
PASS_N=0; FAIL_N=0; SKIP_N=0
TMP="$(mktemp -d)"

# Record one result line on screen and in the summary file.
record() {
    local status="$1" name="$2" detail="$3"
    printf "%-5s %-34s %s\n" "$status" "$name" "$detail" | tee -a "$SUMMARY"
    case "$status" in PASS) PASS_N=$((PASS_N+1));; FAIL) FAIL_N=$((FAIL_N+1));; SKIP) SKIP_N=$((SKIP_N+1));; esac
}

# Value of one response header (case-insensitive), from a "curl -D" header dump.
header() { grep -i "^$1:" "$2" | head -n1 | cut -d' ' -f2- | tr -d '\r\n'; }

echo "NetPlay test run $(date '+%Y-%m-%d %H:%M:%S')" > "$SUMMARY"
echo "LB_URL=$LB_URL EDGE1_URL=$EDGE1_URL" >> "$SUMMARY"
echo "----------------------------------------------------------------" | tee -a "$SUMMARY"

# ---- 1. Core services up -----------------------------------------------------
missing=""
for c in origin edge1 edge2 edge3 haproxy player chaos; do
    is_running "netplay-$c" || missing="$missing $c"
done
prep_exit="$(docker inspect -f '{{.State.ExitCode}}' netplay-video-prep 2>/dev/null || echo '?')"
if [[ -z "$missing" && "$prep_exit" == "0" ]]; then
    record PASS "core services up" "7 running, video-prep exit 0"
else
    record FAIL "core services up" "not running:${missing:- none}; video-prep exit=$prep_exit"
fi

# ---- 2. DASH manifest reachable through the load balancer --------------------
code="$(curl -s -o "$TMP/m.mpd" -w '%{http_code}' --max-time 5 "$LB_URL/dash/manifest.mpd")"
if [[ "$code" == "200" ]] && grep -q "<MPD" "$TMP/m.mpd"; then
    reps="$(grep -c '<Representation' "$TMP/m.mpd")"
    record PASS "DASH manifest via LB" "HTTP 200, $reps representations"
else
    record FAIL "DASH manifest via LB" "HTTP $code"
fi

# ---- 3. Cache MISS then HIT on edge1 ----------------------------------------
# A brand-new file guarantees the first request cannot already be cached.
name="test-$(date +%s)-$RANDOM.txt"
echo "cache test $name" > "$ROOT/origin/static/$name"
curl -s -D "$TMP/h1" -o /dev/null --max-time 5 "$EDGE1_URL/static/$name"
curl -s -D "$TMP/h2" -o /dev/null --max-time 5 "$EDGE1_URL/static/$name"
s1="$(header X-Cache-Status "$TMP/h1")"; s2="$(header X-Cache-Status "$TMP/h2")"
rm -f "$ROOT/origin/static/$name"
if [[ "$s1" == "MISS" && "$s2" == "HIT" ]]; then
    record PASS "cache MISS then HIT (edge1)" "1st=$s1 2nd=$s2"
else
    record FAIL "cache MISS then HIT (edge1)" "1st=${s1:-none} 2nd=${s2:-none}"
fi

# ---- 4. Load balancer failover -----------------------------------------------
if is_running netplay-edge1; then
    docker stop -t 1 netplay-edge1 >/dev/null
    # fall 3 x inter 2s = ~6 s to be marked DOWN; wait a bit longer.
    sleep 8
    ok=0; via_edge1=0; servers=""
    for i in $(seq 1 12); do
        c="$(curl -s -D "$TMP/hf" -o /dev/null -w '%{http_code}' --max-time 5 "$LB_URL/dash/manifest.mpd")"
        s="$(header X-LB-Server "$TMP/hf")"
        [[ "$c" == "200" ]] && ok=$((ok+1))
        [[ "$s" == "edge1" ]] && via_edge1=$((via_edge1+1))
        servers="$servers $s"
    done
    docker start netplay-edge1 >/dev/null
    if [[ "$ok" == "12" && "$via_edge1" == "0" ]]; then
        record PASS "LB failover (edge1 stopped)" "12/12 OK, served by:$(echo $servers | tr ' ' '\n' | sort | uniq -c | tr '\n' ' ')"
    else
        record FAIL "LB failover (edge1 stopped)" "$ok/12 OK, $via_edge1 via edge1"
    fi
else
    record FAIL "LB failover (edge1 stopped)" "edge1 was not running before the test"
fi

# ---- 5. Packet loss applies (tc netem) ---------------------------------------
if bash "$SCRIPTS_DIR/set_loss.sh" edge3 30 > "$TMP/loss.txt" 2>&1 && grep -q "loss 30%" "$TMP/loss.txt"; then
    # Measure it: 30 pings from chaos to edge3 (replies leave edge3 -> may be dropped).
    loss="$(docker exec netplay-chaos ping -c 30 -i 0.2 -q 172.30.0.13 2>/dev/null | grep -o '[0-9.]*% packet loss')"
    bash "$SCRIPTS_DIR/clear_netem.sh" edge3 >/dev/null 2>&1
    record PASS "packet loss applies (edge3 30%)" "netem active; measured ping: ${loss:-n/a}"
else
    bash "$SCRIPTS_DIR/clear_netem.sh" edge3 >/dev/null 2>&1
    record FAIL "packet loss applies (edge3 30%)" "$(tail -n 2 "$TMP/loss.txt" | tr '\n' ' ')"
fi

# ---- 6. Rate limiting works ----------------------------------------------------
if bash "$SCRIPTS_DIR/toggle_ratelimit.sh" on >/dev/null 2>&1; then
    codes="$(docker exec netplay-chaos sh -c 'for i in $(seq 1 40); do curl -s -o /dev/null -w "%{http_code}\n" http://origin/static/hello.txt; done')"
    bash "$SCRIPTS_DIR/toggle_ratelimit.sh" off >/dev/null 2>&1
    n429="$(echo "$codes" | grep -c '^429$' || true)"; n200="$(echo "$codes" | grep -c '^200$' || true)"
    if [[ "$n429" -gt 0 && "$n200" -gt 0 ]]; then
        record PASS "rate limiting (origin)" "40 fast requests: $n200 x 200, $n429 x 429"
    else
        record FAIL "rate limiting (origin)" "200=$n200 429=$n429"
    fi
else
    record FAIL "rate limiting (origin)" "toggle_ratelimit.sh on failed"
fi

# ---- 7. DNS (profile dns) --------------------------------------------------------
if is_running netplay-client-a && is_running netplay-client-b; then
    a="$(docker exec netplay-client-a dig +short @172.31.1.53 www.netplay.test A | tail -n1)"
    b="$(docker exec netplay-client-b dig +short @172.31.2.53 www.netplay.test A | tail -n1)"
    mx="$(docker exec netplay-client-a dig +short @172.31.1.53 partner.test MX | tail -n1)"
    if [[ "$a" == "172.30.0.11" && "$b" == "172.30.0.12" && "$mx" == "10 mail.partner.test." ]]; then
        record PASS "DNS resolves (geo + MX)" "A->$a (edge1) B->$b (edge2) MX=$mx"
    else
        record FAIL "DNS resolves (geo + MX)" "A=${a:-none} B=${b:-none} MX=${mx:-none}"
    fi
else
    record SKIP "DNS resolves (geo + MX)" "profile dns not running"
fi

# ---- 8. Mail send/receive across domains (profile mail) -------------------------
if is_running netplay-mail-netplay && is_running netplay-mail-partner; then
    token="t$(date +%s)$RANDOM"
    if python3 "$SCRIPTS_DIR/send_mail.py" --from alice@netplay.test --to carol@partner.test \
            --subject "netplay-test $token" > "$TMP/send.txt" 2>&1; then
        found=no
        for _ in $(seq 1 30); do
            if python3 "$SCRIPTS_DIR/read_imap.py" --user carol@partner.test --search "$token" >/dev/null 2>&1; then found=yes; break; fi
            sleep 1
        done
        if [[ "$found" == "yes" ]]; then
            record PASS "mail send/receive (SMTP+IMAP)" "alice@netplay.test -> carol@partner.test delivered"
        else
            record FAIL "mail send/receive (SMTP+IMAP)" "sent, but not in carol's INBOX after 30 s (check docker logs netplay-mail-netplay)"
        fi
    else
        record FAIL "mail send/receive (SMTP+IMAP)" "$(tail -n1 "$TMP/send.txt")"
    fi
else
    record SKIP "mail send/receive (SMTP+IMAP)" "profile mail not running"
fi

rm -rf "$TMP"
echo "----------------------------------------------------------------" | tee -a "$SUMMARY"
echo "TOTAL: $PASS_N passed, $FAIL_N failed, $SKIP_N skipped" | tee -a "$SUMMARY"
echo "Summary saved to results/test_summary.txt"
[[ "$FAIL_N" -eq 0 ]]
