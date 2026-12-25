# =============================================================================
# One mail server = Postfix (SMTP: sends/receives mail between servers)
#                 + Dovecot (POP3 + IMAP: lets users read their mailbox).
# Same image for netplay.test and partner.test; MAIL_DOMAIN picks the domain.
# =============================================================================

# Official Debian 12 ("bookworm") slim image.
FROM debian:bookworm-slim

# Install without interactive questions.
ENV DEBIAN_FRONTEND=noninteractive

# Pre-answer Postfix's installer questions, then install:
#   postfix          : SMTP server (MTA)
#   dovecot-core     : Dovecot base
#   dovecot-imapd    : IMAP server
#   dovecot-pop3d    : POP3 server
#   dovecot-lmtpd    : LMTP = how Postfix hands mail to Dovecot for storage
#   ssl-cert         : creates a self-signed "snakeoil" cert for STARTTLS/TLS
RUN echo "postfix postfix/main_mailer_type string Internet Site" | debconf-set-selections \
 && echo "postfix postfix/mailname string mail.localdomain" | debconf-set-selections \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
        postfix dovecot-core dovecot-imapd dovecot-pop3d dovecot-lmtpd \
        ssl-cert ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# All mailboxes are owned by one system user "vmail" (uid/gid 5000).
# Mail users (alice, bob, ...) are "virtual": they exist only in Dovecot's
# password file, not as Linux accounts.
RUN groupadd -g 5000 vmail \
 && useradd -u 5000 -g vmail -d /var/mail/vhosts -s /usr/sbin/nologin vmail \
 && mkdir -p /var/mail/vhosts \
 && chown -R vmail:vmail /var/mail/vhosts

# Make sure the self-signed certificate exists (used for STARTTLS and IMAPS/POP3S).
RUN make-ssl-cert generate-default-snakeoil --force-overwrite

# Our Dovecot configuration (replaces Debian's multi-file default config).
COPY dovecot.conf /etc/dovecot/dovecot.conf

# Start-up script: creates users, configures Postfix, starts both daemons.
COPY entrypoint.sh /entrypoint.sh
# Strip Windows line endings just in case, and make it executable.
RUN sed -i 's/\r$//' /entrypoint.sh && chmod +x /entrypoint.sh

# 25 = SMTP, 110 = POP3, 143 = IMAP
EXPOSE 25 110 143

ENTRYPOINT ["/entrypoint.sh"]
