#!/usr/bin/env python3
"""
read_imap.py - read a mailbox with IMAP (Python's imaplib).

IMAP model = "the server is the master copy": messages STAY on the server,
flags like \\Seen are stored there too, so every device sees the same state.

Examples:
  python3 scripts/read_imap.py --user carol@partner.test
  python3 scripts/read_imap.py --user carol@partner.test --mark-seen
  python3 scripts/read_imap.py --user carol@partner.test --search "token123"
      (exit code 0 if a message whose Subject contains the text exists, else 1)
"""
import argparse
import imaplib
import sys
from email import message_from_bytes

from netplay_common import domain_of, mail_server, password_for


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", required=True)
    ap.add_argument("--password", default=None)
    ap.add_argument("--mark-seen", action="store_true", help="set the \\Seen flag on the server")
    ap.add_argument("--search", default=None, help="only check for a Subject containing this text")
    args = ap.parse_args()

    srv = mail_server(domain_of(args.user))
    password = args.password or password_for(args.user)
    print(f"IMAP {srv['host']}:{srv['imap']} as {args.user}")
    try:
        imap = imaplib.IMAP4(srv["host"], srv["imap"], timeout=15)
        imap.login(args.user, password)
    except (OSError, imaplib.IMAP4.error) as e:
        print(f"ERROR: {e}")
        sys.exit(1)

    # SELECT the INBOX folder (readonly unless we want to change flags).
    imap.select("INBOX", readonly=not args.mark_seen)

    if args.search:
        # SEARCH runs ON THE SERVER - the client does not download anything.
        _, data = imap.search(None, "SUBJECT", f'"{args.search}"')
        ids = data[0].split()
        print(f"SEARCH SUBJECT {args.search!r}: {len(ids)} match(es)")
        imap.logout()
        sys.exit(0 if ids else 1)

    _, data = imap.search(None, "ALL")
    ids = data[0].split()
    print(f"INBOX has {len(ids)} message(s) (they stay on the server)")
    for num in ids:
        # BODY.PEEK = fetch headers WITHOUT setting \Seen automatically.
        _, parts = imap.fetch(num, "(FLAGS BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)])")
        flags = parts[0][0].decode(errors="replace")
        msg = message_from_bytes(parts[0][1])
        seen = "seen" if "\\Seen" in flags else "NEW"
        print(f"  [{num.decode()}] ({seen}) From: {msg['From']} | Subject: {msg['Subject']}")
        if args.mark_seen:
            imap.store(num, "+FLAGS", "\\Seen")
    if args.mark_seen and ids:
        print("Marked all as \\Seen on the server - another IMAP client would now see them as read.")
    imap.logout()


if __name__ == "__main__":
    main()
