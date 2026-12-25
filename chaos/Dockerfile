# =============================================================================
# "tools" image used for chaos + clients:
#   tc (netem/tbf), dig, curl, tcpdump, ping, python3 + aiohttp (flood.py).
# Built once, tagged netplay/tools:1.0, reused by chaos, client-a, client-b
# and by the bash scripts ("docker run --network container:<target> ...").
# =============================================================================

# Small Linux base image (about 8 MB), pinned version.
FROM alpine:3.21

# bash          : our scripts use bash
# curl          : HTTP client (HTTP/1.1, HTTP/2, and HTTP/3 if this build supports it)
# iproute2(-tc) : "ip" and "tc" commands (netem = loss/delay, tbf = bandwidth)
# bind-tools    : dig / nslookup for the DNS experiments
# tcpdump       : packet capture -> .pcap files for Wireshark
# python3 + py3-aiohttp : asyncio HTTP client used by scripts/flood.py
# ca-certificates : trusted CA list for HTTPS
RUN apk add --no-cache \
        bash curl iproute2 iproute2-tc bind-tools tcpdump \
        python3 py3-aiohttp ca-certificates

# Default folder when we "docker exec" into the container.
WORKDIR /scripts

# Default command: do nothing forever (compose overrides it anyway).
CMD ["sleep", "infinity"]
