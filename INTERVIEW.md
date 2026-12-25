# NetPlay - Interview preparation

Short model answers. Say them in your own words, and replace X/Y/Z with numbers from
your `results/` folder. Never quote a number you did not measure.

## Protocols

**1. Walk me through what happens when a viewer presses play.**
DNS resolves www.netplay.test (resolver walks root -> .test -> authoritative; geo view picks the
nearest edge). The browser loads the player page through HAProxy, dash.js downloads the MPD
manifest, then the init segment and media segments of a chosen rendition. Each segment request
goes to an edge: HIT from cache or MISS fetched from origin. dash.js measures throughput and
buffer and picks the next segment's quality.

**2. What is head-of-line blocking, and how do HTTP/2 and HTTP/3 deal with it?**
A stuck first item delays everything behind it. HTTP/1.1 has it at request level (one response at a
time per connection). HTTP/2 multiplexes streams on one connection, removing request-level HOL, but
TCP still delivers bytes in order, so one lost packet stalls all streams. HTTP/3 uses QUIC, where
each stream is independently reliable, so a loss stalls only affected streams.

**3. Why is HTTP/3 built on UDP?**
TCP lives in OS kernels and middleboxes and cannot realistically be changed. UDP is a thin
wrapper that lets QUIC implement reliability, congestion control and encryption in user space.

**4. How does a browser discover HTTP/3?**
Through the `Alt-Svc: h3=":port"` response header on an HTTP/1.1 or HTTP/2 response (or a DNS HTTPS
record). Next time it tries QUIC on that UDP port, falling back to TCP if it fails.

**5. What did your protocol benchmark measure and how?**
Time to fetch index.html + 100 small images from Caddy, from a container inside the Docker
network, using curl with 6 parallel connections for HTTP/1.1 and full multiplexing for HTTP/2/3,
at 0, 1, 3, 5 % packet loss applied with tc netem on the server's egress. Several runs each,
one warm-up, mean and stdev. Result: X/Y/Z (from protocol_benchmark_latest.csv). HTTP/3 only if
the curl build supported it - otherwise I reported it as not measured.

**6. Difference between 1-RTT and 0-RTT in QUIC?**
New connections combine transport and TLS 1.3 handshakes in one round trip before data. Resumed
connections can send the request in the very first flight (0-RTT), at the risk of replay, so only
idempotent requests should use it.

**7. What is ALPN?**
A TLS extension where client and server agree on the application protocol (h2 or http/1.1)
during the handshake, so no extra round trip is needed.

## CDN and streaming

**8. What is a CDN and why does a streaming service need one?**
A network of caching servers near users. It reduces latency, offloads the origin and the backbone,
and adds redundancy. Video is the ideal workload: large, identical bytes for many users.

**9. Explain cache HIT, MISS, STALE, UPDATING.**
HIT: served from a fresh cached copy. MISS: not cached, fetched from origin and stored. STALE:
expired copy served because the origin failed (`proxy_cache_use_stale`). UPDATING: stale copy
served while a background request refreshes it.

**10. What is a cache stampede and how did you prevent it?**
Many simultaneous misses for the same object all hit the origin. `proxy_cache_lock on` lets one
request fetch while others wait for the cached result. I tested it with 20 parallel requests and
a slow origin: the origin log showed X request(s).

**11. How did you choose the cache key?**
`$uri`: all viewers share the same entry per segment. It would be wrong if responses depended on
query strings, cookies or headers (then you add those or use `Vary`).

**12. How does nginx decide what to evict?**
The cache manager keeps total size under `max_size` by removing the least recently used entries,
and removes items not accessed within `inactive`.

**13. Why are DASH segments 4 seconds with forced keyframes?**
Players can only switch quality at keyframes, so every segment must begin with one, aligned
across renditions. 4 s balances adaptation speed against request overhead and compression efficiency.

**14. How does dash.js choose quality?**
Rules combine measured throughput (highest bitrate under a safety margin), buffer level (BOLA),
and dropped frames. It starts conservatively and switches between representations at segment boundaries.

**15. What happened when you throttled the edges?**
Estimated bandwidth fell below the 720p bitrate, the player switched down to 240p after about X s
and kept playing; quality climbed back after the limit was removed. Forcing 720p under the same
limit drained the buffer and stalled - proving ABR's value.

## DNS

**16. Recursive resolver vs authoritative server?**
Authoritative servers hold zone data and answer with the AA flag. Recursive resolvers answer
clients by walking the hierarchy and caching results for the TTL.

**17. Describe the walk for www.netplay.test in your lab.**
Unbound starts from root hints (172.31.0.10). The root returns a referral for test. with glue
(172.31.0.11). The TLD refers to ns1.netplay.test (172.31.0.12). The authoritative server answers
with the A record for the asker's region. `dns_trace.sh` shows each step.

**18. What is a glue record?**
The address of a name server that lives inside the zone being delegated (ns1.netplay.test for
netplay.test). Without it the resolver could not reach the server (circular dependency).

**19. How did you implement geographic answers?**
CoreDNS `view` plugin: server blocks for the same zone with expressions on the source IP; region A
resolver gets a zone file where www is edge1, region B gets edge2. Because authoritative servers
see the resolver's IP, I used one resolver per region; real systems use EDNS Client Subnet or anycast.

**20. How does TTL affect failover? What did you measure?**
Resolvers cache answers for the TTL, so after a change clients keep the old IP up to TTL seconds.
Measured: TTL 5 s -> switch after X s; TTL 60 s -> Y s. Short TTL = faster failover, more queries.

**21. Why did you use Unbound and not CoreDNS for the resolver?**
CoreDNS only forwards; it has no built-in iterative resolution. Unbound is a real recursive
resolver; I pointed its root hints at my private root.

## Load balancing and reliability

**22. Layer 4 vs Layer 7 load balancing?**
L4 forwards connections by IP/port without understanding content. L7 parses HTTP, can route by
path/host, add headers, and retry requests. I used L7 to route /dash/ to edges and / to the player.

**23. How do health checks with rise/fall work?**
HAProxy sends `GET /healthz` every 2 s; 3 consecutive failures = DOWN, 2 successes = UP. Detection
time is roughly fall x inter (about 6 s); measured X s.

**24. What did users experience during an edge failure?**
failover_measure.py: X failed requests out of Y during the outage, max latency Z ms. Retries with
`option redispatch` moved failed connection attempts to healthy edges, so failures mostly appeared
as extra latency.

**25. Roundrobin vs leastconn - when would you use each?**
Roundrobin for short, uniform requests; leastconn when request durations vary or a server is slow,
because it adapts to actual load.

**26. How would you improve cache hit ratio across three edges?**
Consistent hashing on the URI (`balance uri` + `hash-type consistent`) so each segment always goes
to the same edge; then each edge caches a third of the catalogue instead of all of it.

**27. Is HAProxy a single point of failure?**
Yes in this lab. In production: two load balancers with keepalived/VRRP floating IP, multiple DNS
A records, or anycast.

## Mail

**28. How does mail from alice@netplay.test reach carol@partner.test?**
Client submits to mail.netplay.test via SMTP. Postfix looks up the MX of partner.test in our DNS
(10 mail.partner.test -> 172.31.0.26), connects on port 25, optionally STARTTLS, transfers with
MAIL FROM/RCPT TO/DATA. Partner's Postfix hands it to Dovecot over LMTP, stored in Maildir.

**29. POP3 vs IMAP?**
POP3 downloads and usually deletes; one device. IMAP keeps messages and flags on the server,
supports folders and server-side search, syncs devices. mail_demo.sh shows IMAP keeping messages
and POP3 removing them.

**30. What can you see in Wireshark with and without STARTTLS?**
Without: every SMTP command, addresses, headers and body in clear text. With STARTTLS: the
greeting, EHLO and the STARTTLS command, then only encrypted TLS records (IPs, ports, sizes, timing remain visible).

**31. What happens if the recipient's server is down?**
The sending Postfix keeps the message in its deferred queue and retries with backoff for days
(default 5) before bouncing. Mail is store-and-forward.

**32. How did you build the alerting?**
alert_edge_down.py polls HAProxy's CSV stats, keeps each edge's last state, and on an UP->DOWN
transition sends an SMTP mail to alice@netplay.test; it also logs to results/alerts.log.

## TLS

**33. What happens in a TLS 1.3 handshake?**
ClientHello with key share, SNI and ALPN; ServerHello with key share; both derive keys; server
sends encrypted certificate, signature and Finished; client verifies and sends Finished. One RTT.

**34. Why did the browser warn about Caddy's certificate?**
`tls internal` uses Caddy's own local CA, which the browser does not trust. Importing its root
certificate (lab only) removes the warning.

**35. Why is QUIC traffic hard to analyse in Wireshark and how do you fix it?**
QUIC encrypts payload and most header fields. Export the session secrets with SSLKEYLOGFILE and
give the file to Wireshark to decrypt.

## Docker

**36. Image vs container?**
An image is a read-only layered template; a container is a running instance with its own
writable layer, namespaces and cgroup limits.

**37. What isolates containers?**
Linux namespaces (PID, network, mount, UTS, IPC, user) for visibility; cgroups for resource
limits; capabilities and seccomp for privileges.

**38. How did you apply packet loss to an nginx container that has no tc?**
Started a temporary tools container with `--network container:<target>` and `--cap-add NET_ADMIN`.
It shares the target's network namespace, so `tc qdisc replace dev eth0 root netem loss 5%` affects
the target's egress.

**39. Why profiles and memory limits?**
The Codespace has 2 cores / 8 GB and limited hours. Profiles start only the part being studied;
mem_limit caps each service so one runaway process cannot take the whole machine.

**40. What is the risk of mounting docker.sock into the dashboard?**
Control of the Docker daemon = root on the host (start a privileged container mounting /). Only
acceptable in a private lab; production would use a narrow control API with authentication.

## MPLS

**41. What is MPLS in one sentence?**
Forwarding based on short labels pushed at the network edge, swapped by core routers and popped
at the exit, so paths can be engineered independently of IP shortest-path routing.

**42. What do LDP and RSVP-TE do?**
LDP distributes labels for IGP prefixes, following shortest paths. RSVP-TE signals explicit paths
with bandwidth reservations for traffic engineering. Segment Routing is the modern replacement.

**43. How would you add MPLS to NetPlay?**
Containerlab topology of FRRouting routers (PE-P-PE) with OSPF + LDP, kernel MPLS enabled on the
host, then measure failover and run an L3VPN. Not done in Codespaces because kernel modules are needed.

## Project judgment

**44. What was the hardest bug?**
(Fill from NOTES.md - structure: symptom, how you investigated with logs/tcpdump/dig, root cause,
fix, lesson.) Example of a good shape: "mail stayed deferred; the Postfix log said host not found;
dig from the container showed Docker's DNS forwarded to the resolver but the resolver blocked
.test by default; fixed with `local-zone: test. nodefault`."

**45. What would you change?**
Consistent-hash load balancing for better hit ratio; HTTPS on the CDN path; Prometheus metrics;
redundant load balancers; ECS-based geo DNS; an MPLS backbone lab on a machine with kernel support.

**46. What did you write vs what do the tools do?**
Tools implement protocols (nginx, HAProxy, CoreDNS, Postfix, Caddy, FFmpeg). I designed the
architecture, IP plan and configs, wrote the chaos/benchmark/flood/failover/DNS/mail scripts, the
njs stats, the dashboard, the tests and all measurements.

**47. How does this differ from real Netflix?**
Single host; Netflix uses Open Connect appliances inside ISPs with proactive pre-filling, its own
steering service, per-title encoding, many codecs, DRM, global telemetry, and HTTPS everywhere.

**48. What breaks first at 100x traffic?**
Single HAProxy (CPU, connections) and the single origin on cache misses (new releases), then
disk/bandwidth on edges; DNS is fine (cached). Fixes: multiple load balancers + anycast, origin
shield tier, consistent hashing, pre-warming caches, autoscaling, rate limiting at the edge.

**49. Explain the project to a non-technical person.**
"Netflix doesn't send video from one far computer. I built a tiny version on my laptop: a main
store, local shops with copies, a phone book that sends people to the nearest shop, and a player
that lowers quality instead of freezing. Then I broke things on purpose and measured what happened."

**50. Explain it to a technician in 2 minutes.**
* **Problem**: what makes streaming fast and reliable, and how each layer behaves under failure.
* **Architecture**: Docker lab - nginx origin + 3 caching edges, HAProxy L7 with health checks,
  FFmpeg DASH 3-rendition ladder + dash.js, CoreDNS root/TLD/auth + Unbound resolvers with geo views,
  Postfix/Dovecot for alerts, Caddy for HTTP/1.1-2-3, tc netem chaos, FastAPI dashboard.
* **One experiment with numbers**: "With 100 ms origin RTT, cached segments took X ms vs Y ms on a
  miss; killing an edge was detected in Z s with N failed requests."
* **One bug and fix**: your NOTES.md story.
* **Improvements**: consistent hashing, origin shield, redundant LB, metrics.

## Mock interviewer - 10 tough follow-ups

1. **"Your benchmark ran on one machine. Why should I believe the HTTP/3 numbers?"**
   Relative comparison under identical conditions, loss injected with netem, several runs with
   stdev; but absolute numbers do not transfer to real networks (no real RTT, shared CPU, QUIC in
   user space costs CPU). I would repeat with added delay and on separate hosts.
2. **"netem on egress only - doesn't that bias the result?"**
   Yes, only server->client packets are lost (where most data flows). ACK loss from the client is not
   modelled; I could add an IFB device or also shape the client.
3. **"Your cache hit ratio is high because there is only one video. So what?"**
   Correct - real catalogues follow a long-tail distribution. I would generate many titles with
   Zipf popularity and measure hit ratio vs cache size to show LRU behaviour.
4. **"Why roundrobin in front of caches? Isn't that bad for hit ratio?"**
   Yes, each edge must cache everything. Consistent hashing by URI would partition the catalogue;
   trade-off is hotspot risk (bounded-load consistent hashing helps).
5. **"How would GeoDNS behave for a user on 8.8.8.8?"**
   The authoritative sees Google's resolver location, not the user. ECS shares a truncated client
   subnet; anycast or client-side steering avoid the issue.
6. **"What if the health check endpoint is healthy but the edge serves errors?"**
   /healthz only proves nginx is alive. Better: check a real cached object, or passive checks
   (`observe layer7`, `error-limit`) that mark a server down on real-traffic errors.
7. **"How do you know rate limiting didn't hurt real users?"**
   Limit was per IP; a second client was unaffected. In production you limit per key (IP, token),
   allow bursts, exempt cache hits, and monitor 429 rates for legitimate users.
8. **"Is 4 s segments optimal?"**
   Depends: live low-latency streams use 1-2 s (or CMAF chunks); VOD often uses 4-6 s for efficiency.
   I would test 2/4/6 s against startup time, switch frequency and request rate.
9. **"Security review: what's wrong with your mail setup?"**
   Plain-text passwords stored and accepted without TLS, relay allowed for all private IPs, no
   SPF/DKIM/DMARC, self-signed certs. Fixes: hashed passwords, submission on 587 with mandatory
   auth + TLS, DKIM signing, DMARC policy.
10. **"If you had one more week, what would you add and how would you measure success?"**
    Prometheus + Grafana-like metrics per layer and a Zipf workload generator; success = a
    reproducible report of hit ratio vs cache size, p95 segment latency vs loss, and failover time
    vs check interval, each with confidence intervals.
