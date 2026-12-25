#!/usr/bin/env python3
"""
read_pop3.py - read a mailbox with POP3 (Python's poplib).

POP3 model = "download and delete": the client downloads every message and
(by default) tells the server to delete it. Afterwards the server copy is gone,
so other devices (or IMAP) will no longer see those messages.

Examples:
  python3 scripts/read_pop3.py --user carol@partner.test           (download + DELETE)
  python3 scripts/read_pop3.py --user carol@partner.test --keep    (download, keep on server)
"""
import argparse
import poplib
import sys
from email import message_from_bytes

from netplay_common import domain_of, mail_server, password_for


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", required=True, help="full address, e.g. carol@partner.test")
    ap.add_argument("--password", default=None, help="default: from .env")
    ap.add_argument("--keep", action="store_true", help="do NOT delete messages on the server")
    args = ap.parse_args()

    srv = mail_server(domain_of(args.user))
    password = args.password or password_for(args.user)
    print(f"POP3 {srv['host']}:{srv['pop3']} as {args.user}")
    try:
        box = poplib.POP3(srv["host"], srv["pop3"], timeout=15)
        # USER + PASS commands (plain text without TLS - visible in Wireshark!).
        box.user(args.user)
        box.pass_(password)
    except (OSError, poplib.error_proto) as e:
        print(f"ERROR: {e}")
        sys.exit(1)

    # STAT = number of messages and total size.
    count, size = box.stat()
    print(f"STAT: {count} message(s), {size} bytes")
    for i in range(1, count + 1):
        # RETR n = download message n completely.
        _, lines, _ = box.retr(i)
        msg = message_from_bytes(b"\r\n".join(lines))
        print(f"  [{i}] From: {msg['From']} | Subject: {msg['Subject']} | Date: {msg['Date']}")
        if not args.keep:
            # DELE n = mark for deletion (really deleted when we send QUIT).
            box.dele(i)
    # QUIT commits the deletions.
    box.quit()
    if count and not args.keep:
        print(f"Deleted {count} message(s) from the server (POP3 download-and-delete).")
    elif count:
        print("Messages kept on the server (--keep).")


if __name__ == "__main__":
    main()
