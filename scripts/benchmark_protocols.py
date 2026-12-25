#!/usr/bin/env python3
"""
benchmark_protocols.py - HTTP/1.1 vs HTTP/2 vs HTTP/3 under packet loss.

WHERE IT MEASURES: from INSIDE the Docker network. The client is the
netplay-chaos container (curl), the server is netplay-caddy. This avoids
Codespaces port forwarding, which cannot carry HTTP/3's UDP traffic.

WHAT ONE "PAGE LOAD" IS: index.html + 100 images, fetched in parallel like a
browser would:
  HTTP/1.1 : up to 6 parallel TCP connections (the usual browser limit)
  HTTP/2   : all 101 requests multiplexed over ONE TCP connection
  HTTP/3   : all 101 requests multiplexed over ONE QUIC (UDP) connection
Wall-clock time is measured inside the container (no docker exec overhead).

LOSS: applied with tc netem on Caddy's egress (server -> client packets),
using scripts/set_loss.sh, for each value in --losses.

HTTP/3 HONESTY: curl only does HTTP/3 if it was BUILT with HTTP/3 support.
The script checks "curl -V". If it is missing, HTTP/3 rows are skipped and
marked "unsupported" - no numbers are invented. See TESTING.md for the manual
Chrome DevTools method.

Usage (host, needs profiles core + web):
  python3 scripts/benchmark_protocols.py --runs 3 --losses 0,1,3,5
Outputs (results/): protocol_benchmark_<ts>.csv, protocol_benchmark_latest.json,
                    protocol_benchmark_latest.csv, protocol_benchmark_latest.png
"""
import argparse
import csv
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

from netplay_common import RESULTS, ROOT

CLIENT = "netplay-chaos"
SERVER = "netplay-caddy"
BASE_URL = "https://caddy:8443"
IMAGES = 100

# curl options per protocol. --parallel lets curl fetch many URLs at once.
PROTOCOLS = {
    "HTTP/1.1": ["--http1.1", "--parallel", "--parallel-max", "6"],
    "HTTP/2": ["--http2", "--parallel", "--parallel-max", "100"],
    "HTTP/3": ["--http3-only", "--parallel", "--parallel-max", "100"],
}

# Tiny timer that runs INSIDE the client container: starts curl, measures wall time.
TIMER = ("import subprocess,sys,time;t=time.perf_counter();"
         "p=subprocess.run(sys.argv[1:],capture_output=True,text=True);"
         "print('__WALL__',round((time.perf_counter()-t)*1000,1),p.returncode);print(p.stdout)")


def sh(cmd, timeout=300):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def running(name):
    r = sh(["docker", "inspect", "-f", "{{.State.Running}}", name])
    return r.stdout.strip() == "true"


def curl_has_http3():
    r = sh(["docker", "exec", CLIENT, "curl", "-V"])
    return "HTTP3" in r.stdout, r.stdout.strip().splitlines()[0] if r.stdout else "curl not found"


def set_loss(percent):
    r = sh(["bash", str(ROOT / "scripts" / "set_loss.sh"), SERVER, str(percent)])
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit(f"Could not set loss {percent}% on {SERVER}")


def page_load(proto_flags):
    """One page load. Returns (wall_ms, ok_count, versions_seen, curl_rc)."""
    urls = [f"{BASE_URL}/index.html"] + [f"{BASE_URL}/img/{i:03d}.png" for i in range(1, IMAGES + 1)]
    args = ["curl", "-sk", "--max-time", "60", "-w", "%{http_version} %{response_code}\\n"] + proto_flags
    for u in urls:
        # Each URL gets its own "-o /dev/null" so the body is discarded.
        args += ["-o", "/dev/null", u]
    r = sh(["docker", "exec", CLIENT, "python3", "-c", TIMER] + args, timeout=120)
    wall_ms, rc, ok, versions = None, None, 0, set()
    for line in r.stdout.splitlines():
        parts = line.split()
        if line.startswith("__WALL__"):
            wall_ms, rc = float(parts[1]), int(parts[2])
        elif len(parts) == 2:
            versions.add(parts[0])
            if parts[1] == "200":
                ok += 1
    return wall_ms, ok, sorted(versions), rc


def make_chart(summary, png_path):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed -> no PNG (pip install matplotlib). CSV/JSON are saved.")
        return False
    losses = sorted({s["loss_percent"] for s in summary})
    protos = [p for p in PROTOCOLS if any(s["protocol"] == p and s["mean_ms"] is not None for s in summary)]
    width = 0.8 / max(1, len(protos))
    fig, ax = plt.subplots(figsize=(8, 4.5))
    for i, p in enumerate(protos):
        means, errs = [], []
        for l in losses:
            s = next((x for x in summary if x["protocol"] == p and x["loss_percent"] == l), None)
            means.append(s["mean_ms"] if s and s["mean_ms"] is not None else 0)
            errs.append(s["stdev_ms"] if s and s["stdev_ms"] is not None else 0)
        ax.bar([x + i * width for x in range(len(losses))], means, width, yerr=errs, capsize=3, label=p)
    ax.set_xticks([x + width * (len(protos) - 1) / 2 for x in range(len(losses))])
    ax.set_xticklabels([f"{l}%" for l in losses])
    ax.set_xlabel("Packet loss on server egress")
    ax.set_ylabel("Page load time (ms), mean +/- stdev")
    ax.set_title(f"index.html + {IMAGES} images (measured inside Docker)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(png_path, dpi=120)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--losses", default="0,1,3,5")
    args = ap.parse_args()
    losses = [float(x) if "." in x else int(x) for x in args.losses.split(",") if x.strip()]

    for c in (CLIENT, SERVER):
        if not running(c):
            sys.exit(f"{c} is not running. Start: docker compose --profile web up -d --build")

    h3, curl_version = curl_has_http3()
    print(f"Client curl: {curl_version}")
    print(f"HTTP/3 support in client curl: {'YES' if h3 else 'NO (HTTP/3 rows will be marked unsupported)'}")

    rows = []
    try:
        for loss in losses:
            set_loss(loss)
            print(f"\n=== loss {loss}% on {SERVER} ===")
            for proto, flags in PROTOCOLS.items():
                if proto == "HTTP/3" and not h3:
                    rows.append({"protocol": proto, "loss_percent": loss, "run": 0, "wall_ms": None,
                                 "ok_responses": 0, "versions": "", "curl_rc": None, "note": "unsupported by client curl"})
                    continue
                # One warm-up load (not recorded): first TLS handshake, Caddy warm-up.
                page_load(flags)
                for run in range(1, args.runs + 1):
                    wall, ok, versions, rc = page_load(flags)
                    rows.append({"protocol": proto, "loss_percent": loss, "run": run, "wall_ms": wall,
                                 "ok_responses": ok, "versions": "/".join(versions), "curl_rc": rc, "note": ""})
                    print(f"  {proto:8s} run {run}: {wall} ms, {ok}/{IMAGES + 1} OK, versions={versions}, rc={rc}")
    finally:
        # Always remove the packet loss again, even after Ctrl+C or an error.
        sh(["bash", str(ROOT / "scripts" / "clear_netem.sh"), SERVER])

    # Summary: only complete page loads (all 101 responses 200) count.
    summary = []
    for loss in losses:
        for proto in PROTOCOLS:
            good = [r["wall_ms"] for r in rows if r["protocol"] == proto and r["loss_percent"] == loss
                    and r["wall_ms"] is not None and r["ok_responses"] == IMAGES + 1]
            total = len([r for r in rows if r["protocol"] == proto and r["loss_percent"] == loss and r["run"] > 0])
            summary.append({
                "protocol": proto, "loss_percent": loss, "runs": total, "complete_runs": len(good),
                "mean_ms": round(statistics.mean(good), 1) if good else None,
                "median_ms": round(statistics.median(good), 1) if good else None,
                "stdev_ms": round(statistics.stdev(good), 1) if len(good) > 1 else 0.0 if good else None,
            })

    stamp = time.strftime("%Y%m%d_%H%M%S")
    RESULTS.mkdir(exist_ok=True)
    fields = ["protocol", "loss_percent", "run", "wall_ms", "ok_responses", "versions", "curl_rc", "note"]
    for path in (RESULTS / f"protocol_benchmark_{stamp}.csv", RESULTS / "protocol_benchmark_latest.csv"):
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
    notes = ("Measured inside Docker (chaos -> caddy). Loss applied on caddy egress with tc netem. "
             + ("" if h3 else "HTTP/3 NOT measured: client curl lacks HTTP/3 support; use Chrome DevTools method in TESTING.md."))
    out = {"generated": time.strftime("%Y-%m-%dT%H:%M:%S"), "http3_supported": h3, "curl": curl_version,
           "runs_per_case": args.runs, "images": IMAGES, "notes": notes, "summary": summary, "rows": rows}
    (RESULTS / "protocol_benchmark_latest.json").write_text(json.dumps(out, indent=2))
    png = RESULTS / "protocol_benchmark_latest.png"
    made = make_chart(summary, png)

    print("\nSummary (mean ms of complete page loads):")
    for s in summary:
        print(f"  loss {s['loss_percent']:>4}%  {s['protocol']:8s}  mean={s['mean_ms']}  "
              f"stdev={s['stdev_ms']}  complete={s['complete_runs']}/{s['runs']}")
    print(f"\nSaved results/protocol_benchmark_{stamp}.csv, protocol_benchmark_latest.json"
          + (", protocol_benchmark_latest.png" if made else ""))


if __name__ == "__main__":
    main()
