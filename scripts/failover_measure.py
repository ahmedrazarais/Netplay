#!/usr/bin/env python3
"""
failover_measure.py - MEASURE what users experience when an edge dies.

Steps:
 1. Send a request through HAProxy every 0.2 s (one "viewer").
 2. Stop one edge (docker stop).
 3. Keep sending for --after seconds, also polling HAProxy's stats to see
    WHEN it marks the edge DOWN.
 4. Start the edge again and measure how long until HAProxy marks it UP.
Outputs: results/failover_<ts>.json and .csv (every single request).

Numbers you get (real, measured on your machine):
  * failed requests during the outage, max latency seen,
  * seconds until HAProxy marked the edge DOWN (expected ~ fall*inter = 6 s),
  * seconds until it was UP again after restart (expected ~ rise*inter = 4 s).

Usage: python3 scripts/failover_measure.py --edge edge1
"""
import argparse
import csv
import io
import json
import os
import subprocess
import time
import urllib.error
import urllib.request

from netplay_common import RESULTS

LB_URL = os.environ.get("LB_URL", "http://localhost:8000")
STATS_URL = os.environ.get("HAPROXY_STATS_URL", "http://localhost:8404/stats;csv")


def one_request():
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(f"{LB_URL}/dash/manifest.mpd", timeout=5) as r:
            r.read()
            return r.status, r.headers.get("X-LB-Server"), (time.perf_counter() - t0) * 1000
    except urllib.error.HTTPError as e:
        return e.code, None, (time.perf_counter() - t0) * 1000
    except OSError:
        return 0, None, (time.perf_counter() - t0) * 1000


def edge_status(edge):
    try:
        with urllib.request.urlopen(STATS_URL, timeout=2) as r:
            text = r.read().decode().lstrip("# ")
        for row in csv.DictReader(io.StringIO(text)):
            if row["pxname"] == "be_edges" and row["svname"] == edge:
                return row["status"]
    except OSError:
        pass
    return "?"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--edge", default="edge1", choices=["edge1", "edge2", "edge3"])
    ap.add_argument("--before", type=float, default=3, help="seconds of normal traffic first")
    ap.add_argument("--after", type=float, default=15, help="seconds of traffic after the kill")
    args = ap.parse_args()
    container = f"netplay-{args.edge}"

    rows = []
    t_start = time.perf_counter()

    def sample(phase):
        code, server, ms = one_request()
        rows.append({"t": round(time.perf_counter() - t_start, 3), "phase": phase,
                     "status": code, "server": server, "ms": round(ms, 1)})
        time.sleep(0.2)

    print(f"Phase 1: normal traffic for {args.before}s")
    while time.perf_counter() - t_start < args.before:
        sample("before")

    print(f"Phase 2: stopping {container}")
    t_kill = time.perf_counter()
    subprocess.run(["docker", "stop", "-t", "1", container], check=True, capture_output=True)
    t_marked_down = None
    while time.perf_counter() - t_kill < args.after:
        sample("outage")
        if t_marked_down is None and edge_status(args.edge).startswith("DOWN"):
            t_marked_down = time.perf_counter() - t_kill
            print(f"  HAProxy marked {args.edge} DOWN after {t_marked_down:.1f}s")

    print(f"Phase 3: starting {container} again")
    t_revive = time.perf_counter()
    subprocess.run(["docker", "start", container], check=True, capture_output=True)
    t_marked_up = None
    while time.perf_counter() - t_revive < 20:
        sample("recovery")
        if edge_status(args.edge).startswith("UP"):
            t_marked_up = time.perf_counter() - t_revive
            print(f"  HAProxy marked {args.edge} UP after {t_marked_up:.1f}s")
            break

    outage = [r for r in rows if r["phase"] == "outage"]
    failed = [r for r in outage if r["status"] != 200]
    summary = {
        "edge": args.edge,
        "requests_total": len(rows),
        "requests_during_outage": len(outage),
        "failed_during_outage": len(failed),
        "max_latency_ms_during_outage": max((r["ms"] for r in outage), default=None),
        "seconds_until_marked_down": round(t_marked_down, 2) if t_marked_down else None,
        "seconds_until_marked_up_after_restart": round(t_marked_up, 2) if t_marked_up else None,
        "killed_edge_seen_after_marked_down": any(
            r["server"] == args.edge for r in outage
            if t_marked_down and r["t"] > (t_kill - t_start) + t_marked_down),
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }

    stamp = time.strftime("%Y%m%d_%H%M%S")
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"failover_{stamp}.json").write_text(json.dumps({"summary": summary, "samples": rows}, indent=2))
    with open(RESULTS / f"failover_{stamp}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["t", "phase", "status", "server", "ms"])
        w.writeheader()
        w.writerows(rows)
    print(json.dumps(summary, indent=2))
    print(f"Saved results/failover_{stamp}.json and .csv")


if __name__ == "__main__":
    main()
