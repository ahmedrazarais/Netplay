#!/usr/bin/env python3
"""
flood.py - a SMALL HTTP load generator (asyncio + aiohttp).

IMPORTANT: this is a single-machine demo. A real DDoS comes from thousands of
machines on many networks at once. Here one container sends many requests to
show what rate limiting and caching do under load. Only use it against this lab.

Usage (inside the chaos container, which has aiohttp installed):
  docker exec netplay-chaos python3 /scripts/flood.py \
      --url http://origin/static/hello.txt --concurrency 50 --duration 10

Prints requests/sec, error rate, p50/p95/p99 latency, and saves JSON to results/.
"""
import argparse
import asyncio
import json
import math
import statistics
import time
from collections import Counter
from pathlib import Path

import aiohttp

# results/ folder next to scripts/ (on the host: ./results, in chaos: /results).
DEFAULT_RESULTS = Path(__file__).resolve().parent.parent / "results"


def percentile(sorted_values, p):
    """p-th percentile (0-100) of an already sorted list, nearest-rank method."""
    if not sorted_values:
        return None
    k = max(0, min(len(sorted_values) - 1, math.ceil(p / 100.0 * len(sorted_values)) - 1))
    return sorted_values[k]


async def worker(session, url, deadline, latencies, statuses, timeout):
    """One 'virtual user': send requests back-to-back until the deadline."""
    while time.perf_counter() < deadline:
        t0 = time.perf_counter()
        try:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=timeout)) as resp:
                await resp.read()
                statuses[resp.status] += 1
        except asyncio.TimeoutError:
            statuses["timeout"] += 1
        except aiohttp.ClientError as e:
            statuses[type(e).__name__] += 1
        latencies.append((time.perf_counter() - t0) * 1000.0)


async def run(url, concurrency, duration, timeout):
    latencies, statuses = [], Counter()
    # limit=concurrency: at most that many simultaneous TCP connections.
    connector = aiohttp.TCPConnector(limit=concurrency, force_close=False)
    async with aiohttp.ClientSession(connector=connector) as session:
        start = time.perf_counter()
        deadline = start + duration
        await asyncio.gather(*[worker(session, url, deadline, latencies, statuses, timeout)
                               for _ in range(concurrency)])
        elapsed = time.perf_counter() - start
    return latencies, statuses, elapsed


def main():
    ap = argparse.ArgumentParser(description="Small HTTP flood demo (NOT a real DDoS)")
    ap.add_argument("--url", required=True)
    ap.add_argument("--concurrency", type=int, default=50, help="parallel virtual users")
    ap.add_argument("--duration", type=float, default=10, help="seconds")
    ap.add_argument("--timeout", type=float, default=5, help="per-request timeout (s)")
    ap.add_argument("--name", default="flood", help="label used in the output file name")
    ap.add_argument("--out-file", default=None, help="explicit JSON output path")
    args = ap.parse_args()

    print(f"Flooding {args.url} with {args.concurrency} workers for {args.duration}s ...")
    latencies, statuses, elapsed = asyncio.run(run(args.url, args.concurrency, args.duration, args.timeout))

    total = sum(statuses.values())
    ok = sum(v for k, v in statuses.items() if isinstance(k, int) and 200 <= k < 400)
    rejected = statuses.get(429, 0) + statuses.get(503, 0)
    lat = sorted(latencies)
    result = {
        "url": args.url,
        "label": args.name,
        "concurrency": args.concurrency,
        "duration_s": round(elapsed, 3),
        "total_requests": total,
        "rps": round(total / elapsed, 1) if elapsed else 0,
        "ok_requests": ok,
        "ok_rps": round(ok / elapsed, 1) if elapsed else 0,
        "rejected_rps": round(rejected / elapsed, 1) if elapsed else 0,
        # Error = anything that is not a 2xx/3xx answer (429, 5xx, timeouts, resets).
        "error_rate": round((total - ok) / total, 4) if total else 0,
        "status_counts": {str(k): v for k, v in statuses.items()},
        "latency_ms": {
            "p50": round(percentile(lat, 50), 2) if lat else None,
            "p95": round(percentile(lat, 95), 2) if lat else None,
            "p99": round(percentile(lat, 99), 2) if lat else None,
            "mean": round(statistics.mean(lat), 2) if lat else None,
            "max": round(lat[-1], 2) if lat else None,
        },
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "note": "Single-machine demo load, not a distributed DDoS.",
    }

    out = Path(args.out_file) if args.out_file else DEFAULT_RESULTS / f"flood_{args.name}_{time.strftime('%Y%m%d_%H%M%S')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2))

    print(f"Requests: {total} in {elapsed:.1f}s  ->  {result['rps']} req/s")
    print(f"OK: {ok} ({result['ok_rps']}/s)   error rate: {result['error_rate'] * 100:.1f}%")
    print(f"Status counts: {result['status_counts']}")
    l = result["latency_ms"]
    print(f"Latency ms: p50={l['p50']}  p95={l['p95']}  p99={l['p99']}  max={l['max']}")
    print(f"RESULT_FILE={out}")


if __name__ == "__main__":
    main()
