# =============================================================================
# Recursive resolver image (Unbound).
# WHY NOT CoreDNS? CoreDNS can only FORWARD queries to another resolver; it has
# no built-in iterative recursion (walking root -> TLD -> authoritative).
# Unbound is a real recursive resolver, and we point its "root hints" at OUR
# root server so it walks OUR private hierarchy.
# =============================================================================
FROM alpine:3.21

# unbound    : the resolver; bind-tools : dig (for debugging inside it)
RUN apk add --no-cache unbound bind-tools

# Our configuration and the list of root servers (only ours: 172.31.0.10).
COPY unbound.conf /etc/unbound/unbound.conf
COPY root.hints /etc/unbound/root.hints

EXPOSE 53/udp 53/tcp

# -d = stay in the foreground (Docker needs the main process to keep running).
CMD ["unbound", "-d", "-c", "/etc/unbound/unbound.conf"]
