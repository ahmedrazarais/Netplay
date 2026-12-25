#!/usr/bin/env bash
# =============================================================================
# POP3 vs IMAP demonstration.
# Usage: bash scripts/mail_demo.sh
#  1. alice@netplay.test sends 2 mails to carol@partner.test (crosses domains:
#     netplay's Postfix looks up partner.test MX in our DNS and relays).
#  2. IMAP reads carol's inbox twice -> both times the mails are still there.
#  3. POP3 downloads them (and deletes them, the default POP3 behaviour).
#  4. IMAP reads again -> inbox is now EMPTY. That is the difference.
# =============================================================================
set -euo pipefail
source "$(dirname "$0")/lib.sh"
cd "$SCRIPTS_DIR"

TOKEN="demo-$(date +%s)"
echo "=== 1. Sending 2 messages alice@netplay.test -> carol@partner.test ==="
python3 send_mail.py --from alice@netplay.test --to carol@partner.test --subject "$TOKEN first"
python3 send_mail.py --from alice@netplay.test --to carol@partner.test --subject "$TOKEN second"

echo "Waiting for delivery (relay via MX lookup) ..."
for _ in $(seq 1 30); do
    if python3 read_imap.py --user carol@partner.test --search "$TOKEN" >/dev/null 2>&1; then break; fi
    sleep 1
done

echo
echo "=== 2. IMAP read #1 (messages stay on the server) ==="
python3 read_imap.py --user carol@partner.test
echo
echo "=== 2b. IMAP read #2 (still there - another device would see the same) ==="
python3 read_imap.py --user carol@partner.test

echo
echo "=== 3. POP3 download (default: delete after download) ==="
python3 read_pop3.py --user carol@partner.test

echo
echo "=== 4. IMAP read #3 (POP3 removed them -> inbox empty) ==="
python3 read_imap.py --user carol@partner.test
