#!/usr/bin/env python3
"""
alert_edge_down.py - watch HAProxy and e-mail an alert when an edge goes DOWN.

It reads HAProxy's CSV statistics (http://localhost:8404/stats;csv), keeps the
last known state of edge1..edge3, and sends an e-mail (SMTP to the netplay.test
mail server) every time an edge changes from UP to DOWN (and a "recovered"
mail when it comes back).

Run in a terminal (needs the core + mail profiles):
  python3 scripts/alert_edge_down.py               (watch forever, check every 3 s)
  python3 scripts/alert_edge_down.py --once        (check now; alert for any DOWN edge)
Then:  bash scripts/kill_edge.sh edge2   and read alice's mailbox with read_imap.py.
"""
import argparse
import csv
import io
import os
import smtplib
import sys
import time
import urllib.request
from email.message import EmailMessage

from netplay_common import RESULTS, mail_server

STATS_URL = os.environ.get("HAPROXY_STATS_URL", "http://localhost:8404/stats;csv")
ALERT_TO = os.environ.get("ALERT_TO", "alice@netplay.test")
ALERT_FROM = "noc@netplay.test"


def edge_states() -> dict:
    """{'edge1': 'UP', 'edge2': 'DOWN', ...} from HAProxy's CSV."""
    with urllib.request.urlopen(STATS_URL, timeout=3) as r:
        text = r.read().decode().lstrip("# ")
    rows = csv.DictReader(io.StringIO(text))
    return {r["svname"]: r["status"] for r in rows
            if r["pxname"] == "be_edges" and r["svname"].startswith("edge")}


def send_alert(subject: str, body: str) -> None:
    srv = mail_server("netplay.test")
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = ALERT_FROM, ALERT_TO, subject
    msg.set_content(body)
    with smtplib.SMTP(srv["host"], srv["smtp"], timeout=10) as smtp:
        smtp.send_message(msg)
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {subject}"
    print(f"ALERT SENT to {ALERT_TO}: {subject}")
    # Keep a log of alerts in results/ (useful evidence for the report).
    RESULTS.mkdir(exist_ok=True)
    with open(RESULTS / "alerts.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--interval", type=float, default=3.0)
    args = ap.parse_args()

    try:
        last = edge_states()
    except OSError as e:
        print(f"ERROR: cannot read HAProxy stats at {STATS_URL}: {e}")
        sys.exit(1)
    print(f"Current edge states: {last}")

    if args.once:
        down = [e for e, s in last.items() if s.startswith("DOWN")]
        if down:
            send_alert(f"[NetPlay] DOWN: {', '.join(down)}",
                       f"HAProxy reports these edges DOWN: {down}\nAll states: {last}")
        else:
            print("All edges UP - no alert sent.")
        return

    print(f"Watching every {args.interval}s. Press Ctrl+C to stop.")
    while True:
        time.sleep(args.interval)
        try:
            now = edge_states()
        except OSError as e:
            print(f"warning: stats unavailable: {e}")
            continue
        for edge, state in now.items():
            before = last.get(edge, "")
            if state.startswith("DOWN") and not before.startswith("DOWN"):
                send_alert(f"[NetPlay] {edge} is DOWN",
                           f"HAProxy marked {edge} DOWN at {time.strftime('%H:%M:%S')}.\n"
                           f"Traffic is now served by the remaining edges.\nAll states: {now}")
            elif state.startswith("UP") and before.startswith("DOWN"):
                send_alert(f"[NetPlay] {edge} recovered", f"{edge} is UP again.\nAll states: {now}")
        last = now


if __name__ == "__main__":
    main()
