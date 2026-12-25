#!/bin/bash
# =============================================================================
# Start-up script for one mail server (Postfix + Dovecot).
# Environment (from docker-compose.yml):
#   MAIL_DOMAIN            e.g. netplay.test
#   MAIL_USER1/MAIL_PASS1  first user  (e.g. alice / password)
#   MAIL_USER2/MAIL_PASS2  second user (e.g. bob / password)
# =============================================================================
set -euo pipefail

# Refuse to start without a domain.
: "${MAIL_DOMAIN:?MAIL_DOMAIN must be set}"

echo "[mail] Configuring mail server for ${MAIL_DOMAIN}"

# ---- 1. Users ----------------------------------------------------------------
# Dovecot password file and Postfix "valid recipients" table, rebuilt each start.
: > /etc/dovecot/users
: > /etc/postfix/vmailbox
for i in 1 2 3; do
    u_var="MAIL_USER$i"
    p_var="MAIL_PASS$i"
    # ${!name} = "value of the variable whose name is stored in name".
    user="${!u_var:-}"
    pass="${!p_var:-}"
    [[ -z "$user" ]] && continue
    # Dovecot: login name + password ({PLAIN} = stored unhashed; lab only).
    echo "${user}@${MAIL_DOMAIN}:{PLAIN}${pass}" >> /etc/dovecot/users
    # Postfix: this address exists ("OK"); unknown addresses get rejected.
    echo "${user}@${MAIL_DOMAIN} OK" >> /etc/postfix/vmailbox
    echo "[mail]   user ${user}@${MAIL_DOMAIN}"
done
chmod 644 /etc/dovecot/users
# Compile the Postfix lookup table into its binary .db form.
postmap /etc/postfix/vmailbox

# ---- 2. Postfix configuration (postconf -e edits /etc/postfix/main.cf) -----
echo "mail.${MAIL_DOMAIN}" > /etc/mailname
postconf -e \
    "myhostname = mail.${MAIL_DOMAIN}" \
    "mydomain = ${MAIL_DOMAIN}" \
    "myorigin = \$mydomain" \
    "mydestination = localhost" \
    "inet_interfaces = all" \
    "inet_protocols = ipv4" \
    "mynetworks = 127.0.0.0/8 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16" \
    "virtual_mailbox_domains = ${MAIL_DOMAIN}" \
    "virtual_mailbox_maps = hash:/etc/postfix/vmailbox" \
    "virtual_transport = lmtp:unix:private/dovecot-lmtp" \
    "smtpd_relay_restrictions = permit_mynetworks, reject_unauth_destination" \
    "smtpd_recipient_restrictions = permit_mynetworks, reject_unauth_destination" \
    "smtpd_tls_cert_file = /etc/ssl/certs/ssl-cert-snakeoil.pem" \
    "smtpd_tls_key_file = /etc/ssl/private/ssl-cert-snakeoil.key" \
    "smtpd_tls_security_level = may" \
    "smtp_tls_security_level = may" \
    "smtpd_tls_loglevel = 1" \
    "smtp_tls_loglevel = 1" \
    "smtp_host_lookup = dns" \
    "maillog_file = /dev/stdout" \
    "biff = no" \
    "append_dot_mydomain = no" \
    "compatibility_level = 3.6"
# What the settings above mean:
#  mydestination=localhost   : our domain is "virtual" (handled by Dovecot), not local Linux users
#  mynetworks                : LAB ONLY - any private IP may send/relay mail without login
#  virtual_*                 : accept mail for MAIL_DOMAIN, hand it to Dovecot via LMTP
#  reject_unauth_destination : strangers may not use us to relay to other domains (no open relay)
#  *_tls_security_level=may  : offer/use STARTTLS when possible, but do not require it
#  smtp_host_lookup=dns      : find the other domain's server with a DNS MX lookup
#  maillog_file=/dev/stdout  : Postfix logs straight to "docker logs"

# Run Postfix services without chroot (chroot needs copied system files; simpler in Docker).
postconf -F '*/*/chroot = n'

# ---- 3. Start Dovecot (goes to the background by itself) --------------------
rm -f /run/dovecot/master.pid
dovecot
echo "[mail] Dovecot started (POP3 110, IMAP 143, LMTP socket)"

# ---- 4. Start Postfix in the foreground (keeps the container alive) --------
echo "[mail] Starting Postfix (SMTP 25)"
exec postfix start-fg
