#!/usr/bin/env python3
"""
send_mail.py - send one e-mail with SMTP (Python's smtplib).

By default the message is handed to the SENDER's own mail server (like a real
mail client does). If the recipient is in the other domain, that server looks
up the recipient domain's MX record in our DNS and relays the message there.

Examples (from the host, mail profile running):
  python3 scripts/send_mail.py --from alice@netplay.test --to carol@partner.test --subject Hi
  python3 scripts/send_mail.py --from alice@netplay.test --to bob@netplay.test --verbose
  python3 scripts/send_mail.py ... --starttls     (encrypt the SMTP session)
"""
import argparse
import smtplib
import ssl
import sys
import time
import uuid
from email.message import EmailMessage
from email.utils import formatdate

from netplay_common import domain_of, mail_server


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="sender", default="alice@netplay.test")
    ap.add_argument("--to", default="carol@partner.test")
    ap.add_argument("--subject", default="Hello from NetPlay")
    ap.add_argument("--body", default="This message travelled over SMTP.")
    ap.add_argument("--starttls", action="store_true", help="upgrade the connection to TLS first")
    ap.add_argument("--verbose", action="store_true", help="print the full SMTP conversation")
    args = ap.parse_args()

    # Build the message (headers + body).
    msg = EmailMessage()
    msg["From"] = args.sender
    msg["To"] = args.to
    msg["Subject"] = args.subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = f"<{uuid.uuid4().hex}@{domain_of(args.sender)}>"
    msg.set_content(args.body)

    # Submit to the sender's own server.
    srv = mail_server(domain_of(args.sender))
    print(f"Connecting to SMTP {srv['host']}:{srv['smtp']} (server of {domain_of(args.sender)})")
    t0 = time.perf_counter()
    try:
        with smtplib.SMTP(srv["host"], srv["smtp"], timeout=15) as smtp:
            # Level 1 prints every command (EHLO, MAIL FROM, RCPT TO, DATA) and reply.
            if args.verbose:
                smtp.set_debuglevel(1)
            smtp.ehlo("client.netplay.test")
            if args.starttls:
                # Lab certificate is self-signed, so do not verify it here.
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                smtp.starttls(context=ctx)
                smtp.ehlo("client.netplay.test")
                print("STARTTLS: session is now encrypted")
            refused = smtp.send_message(msg)
    except (OSError, smtplib.SMTPException) as e:
        print(f"ERROR sending mail: {e}")
        sys.exit(1)

    if refused:
        print(f"Some recipients were refused: {refused}")
        sys.exit(1)
    print(f"Accepted for delivery in {(time.perf_counter() - t0) * 1000:.0f} ms: "
          f"{args.sender} -> {args.to}  subject={args.subject!r}")


if __name__ == "__main__":
    main()
