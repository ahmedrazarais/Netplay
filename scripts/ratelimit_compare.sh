#!/usr/bin/env bash
# =============================================================================
# Before/after experiment: flood the origin with rate limiting OFF, then ON.
# Usage: bash scripts/ratelimit_compare.sh [url] [concurrency] [duration]
#   default url = http://origin/static/hello.txt (as seen from the chaos container)
# The flood runs INSIDE netplay-chaos (python3 + aiohttp are installed there).
# Output: results/ratelimit_before.json, ratelimit_after.json,
#         results/ratelimit_compare_<ts>.json and ratelimit_compare_latest.json
# =============================================================================
set -euo pipefail
source "$(dirname "$0")/lib.sh"

URL="${1:-http://origin/static/hello.txt}"
CONC="${2:-30}"
DUR="${3:-10}"
CHAOS="netplay-chaos"
require_running "$CHAOS"
require_running "netplay-origin"

echo "=== 1/2: rate limiting OFF ==="
bash "$SCRIPTS_DIR/toggle_ratelimit.sh" off
# /results inside chaos == ./results on the host.
docker exec "$CHAOS" python3 /scripts/flood.py --url "$URL" --concurrency "$CONC" \
    --duration "$DUR" --name ratelimit_off --out-file /results/ratelimit_before.json

echo "=== 2/2: rate limiting ON ==="
bash "$SCRIPTS_DIR/toggle_ratelimit.sh" on
docker exec "$CHAOS" python3 /scripts/flood.py --url "$URL" --concurrency "$CONC" \
    --duration "$DUR" --name ratelimit_on --out-file /results/ratelimit_after.json

# Leave the lab in its default state.
bash "$SCRIPTS_DIR/toggle_ratelimit.sh" off

# Combine both runs into one comparison file (python3 is on the host and in the dashboard).
STAMP="$(ts)"
python3 - "$RESULTS_DIR" "$STAMP" <<'PY'
import json, sys, pathlib
res = pathlib.Path(sys.argv[1]); stamp = sys.argv[2]
before = json.loads((res / "ratelimit_before.json").read_text())
after = json.loads((res / "ratelimit_after.json").read_text())
out = {"before": before, "after": after,
       "summary": {k: {"off": before[k], "on": after[k]} for k in ("rps", "ok_rps", "rejected_rps", "error_rate")}}
for name in (f"ratelimit_compare_{stamp}.json", "ratelimit_compare_latest.json"):
    (res / name).write_text(json.dumps(out, indent=2))
print("\n=== Comparison (rate limit OFF vs ON) ===")
print(f"{'metric':22s} {'OFF':>12s} {'ON':>12s}")
for k in ("rps", "ok_rps", "rejected_rps", "error_rate"):
    print(f"{k:22s} {before[k]:>12} {after[k]:>12}")
print(f"{'p95 latency ms':22s} {before['latency_ms']['p95']:>12} {after['latency_ms']['p95']:>12}")
print(f"Saved results/ratelimit_compare_{stamp}.json")
PY
