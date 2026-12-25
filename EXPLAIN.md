# NetPlay - Explained

## Layman summary

When you watch Netflix, the video does not come from one far-away computer. I built a small
version of that system on my laptop. It has a main video store (the origin), several smaller
shops near the viewers that keep copies of popular videos (the edges), and a receptionist who
sends each visitor to a shop that is open and not too busy (the load balancer). It also has a
phone-book system that tells each viewer which shop is nearest (DNS), and a video player that
lowers the picture quality instead of freezing when the connection gets slow. On top of that
there is a small post office that sends an e-mail alert when a shop closes. Then I deliberately
broke things - a bad network, a dead shop, a flood of fake visitors - and measured how the
system reacted. The result is a hands-on explanation of why streaming services stay fast and
reliable.

## How to read this document

Every stage has the same seven parts:
**(a)** the problem in simple words, **(b)** the theory, **(c)** what was built and which files
do what, **(d)** how to run it and what to expect, **(e)** what to break on purpose,
**(f)** a layman explanation, **(g)** five interview questions with short model answers.
After the stages comes a technology deep dive, "what I wrote vs what tools do", the limits
compared with real Netflix, and a glossary. Exact commands are in TESTING.md.

---

## Stage 1 - CDN: origin + 3 edges

**(a) Problem.** If every viewer downloads video from one central server, that server and its
network link become a bottleneck, and viewers far away see high latency. One server is also a
single point of failure.

**(b) Theory.** A Content Delivery Network (CDN) puts *caching reverse proxies* ("edges") close
to users. A request reaches an edge; if the edge has a fresh copy (cache **HIT**) it answers
immediately; otherwise (**MISS**) it fetches from the **origin**, stores the response and
answers. Important ideas:
* **Cache key**: what identifies "the same content". We use the URI path (`$uri`), so every
  viewer asking for `/dash/chunk-2-00005.m4s` shares one entry.
* **Freshness / TTL**: how long a stored copy may be served (`proxy_cache_valid 200 10m`).
* **Eviction**: disks are finite. nginx's cache manager deletes the Least Recently Used files
  when `max_size` is reached, and files unused for `inactive` (30 min).
* **Cache stampede (thundering herd)**: a popular segment expires and 1000 viewers miss at
  once, sending 1000 requests to the origin. `proxy_cache_lock on` lets only one request go to
  the origin; the others wait and then get the cached copy.
* **Serve stale on error**: if the origin is down, an old copy is better than an error
  (`proxy_cache_use_stale`). Video segments of a finished movie never change, so stale is safe.
* **Hit ratio** = hits / all requests. Higher = less origin load and lower latency.

**(c) What was built.**
* `origin/conf.d/default.conf` - nginx origin: serves `/dash/` from the media volume with
  correct MIME types, `/static/`, `/healthz`; defines the rate-limit zone (off by default).
* `origin/ratelimit/active.conf` - the on/off switch file for rate limiting.
* `edge/nginx.conf` - the caching proxy: `proxy_cache_path` (levels, keys_zone, max_size,
  inactive), `proxy_cache_key $uri`, `proxy_cache_valid`, `proxy_cache_lock`,
  `proxy_cache_use_stale`, `X-Cache-Status` and `X-Served-By` headers, a log format containing
  `cache=$upstream_cache_status rt=$request_time`.
* `edge/njs/stats.js` - `/stats` endpoint that counts HIT/MISS lines in the edge's log.
* `docker-compose.yml` - origin + edge1..3 with static IPs on the `netplay_cdn` network.
* Scripts: `cache_demo.sh`, `edge_stats.sh`, `reset_edge_stats.sh`.

**(d) Run and expect.** `curl -sI localhost:8081/dash/init-0.m4s` twice: `X-Cache-Status: MISS`
then `HIT`. With `set_delay.sh origin 100`, `cache_demo.sh` shows MISS taking hundreds of ms and
HIT a few ms. `edge_stats.sh` shows counters.

**(e) Break it.** Add delay to the origin (cache value becomes visible). Stop the origin and
request cached vs uncached files (stale works, uncached fails). Purge the cache and fire 20
parallel requests (cache lock: origin sees one). Set a tiny `max_size` (e.g. 1m) and watch
evictions turn HITs back into MISSes.

**(f) Layman.** The main warehouse is far away. Local shops keep copies of what people ask
for. The first customer for an item waits while the shop orders it; everyone after gets it
off the shelf instantly. If the warehouse closes for a day, the shop still sells what it has.

**(g) Interview questions.**
1. *What does `X-Cache-Status: MISS` mean?* The edge had no fresh copy, fetched it from the
   origin, stored it, and returned it. The next request should be a HIT.
2. *What is a cache stampede and how did you prevent it?* Many simultaneous misses for the same
   key hammer the origin. `proxy_cache_lock on` collapses them into one origin request.
3. *Why cache key = URI?* Segments are identical for every user; ignoring headers/query strings
   maximises sharing. Risk: if content varied by query string, users would get wrong content.
4. *How does nginx evict?* A cache-manager process enforces `max_size` by deleting least recently
   used entries, and deletes entries not accessed within `inactive`.
5. *Why is serving stale content acceptable for VOD?* Segment files of a finished video never
   change, so a stale copy is byte-identical; availability matters more.

---

## Stage 2 - DASH adaptive streaming

**(a) Problem.** Network speed changes all the time. A single fixed-quality video either looks
bad on fast connections or freezes ("buffering") on slow ones.

**(b) Theory.** **MPEG-DASH** (Dynamic Adaptive Streaming over HTTP) encodes the video in
several qualities (**renditions**, the "bitrate ladder") and cuts each into short **segments**
(4 s here). A **manifest** (`manifest.mpd`, XML) lists the renditions and a URL template for
segments. Each segment starts with a **keyframe** (an I-frame that can be decoded alone),
because a player can only switch quality at a keyframe boundary - so the encoder forces a
keyframe every 4 s (`-g 120` at 30 fps, `force_key_frames`). Segments are fragmented MP4
(`.m4s`) with an **init segment** per rendition holding codec setup. The player is plain HTTP:
it downloads segment after segment, measures throughput and **buffer level**, and its **ABR**
(adaptive bitrate) algorithm picks the rendition for the next segment. dash.js combines a
throughput rule (pick the highest bitrate below measured bandwidth x safety factor) and a
buffer-based rule (BOLA: if the buffer is large, you can afford higher quality). Because it is
plain HTTP, every segment is cacheable by the CDN.

**(c) What was built.**
* `video-prep/make_dash.sh` - FFmpeg: `testsrc2` video + `sine` audio (no downloads), split into
  240p/480p/720p, x264 `veryfast`, bitrates 400k/1000k/2500k, keyframes every 4 s, DASH muxer
  with `SegmentTemplate`, output into the `media` volume. Skips if already done.
* `player/index.html` - dash.js 4.7.4 player, quality buttons (auto/forced), live metrics
  (quality, bitrate, buffer, estimated bandwidth, switch count), Chart.js chart, and a HEAD
  request every 2 s showing which edge/LB server answered.
* HAProxy routes `/` to the player container and `/dash/` to the edges.

**(d) Run and expect.** Open port 8000. Video plays, quality goes to 720p, buffer fills to tens
of seconds, chart updates, LB server rotates.

**(e) Break it.** Limit all edges with `set_bandwidth.sh edgeN 600kbit`: estimated bandwidth
falls, quality drops to 240p, playback continues. Force 720p with the button while throttled:
the buffer drains and the video stalls - this shows why ABR exists. Add 10 % loss: throughput
estimate becomes noisy, more switches.

**(f) Layman.** The video is stored in small, medium and large versions, chopped into 4-second
pieces. The player constantly checks how fast pieces arrive and asks for the next piece in the
size the connection can handle - so it gets blurrier instead of stopping.

**(g) Interview questions.**
1. *Why must segments start with a keyframe?* Other frames reference earlier frames; a player
   switching rendition mid-GOP could not decode. Aligned keyframes allow clean switching.
2. *What is in an MPD?* Periods, AdaptationSets (video, audio), Representations (bitrate,
   resolution, codec) and segment addressing (template with `$RepresentationID$` and `$Number$`).
3. *Segment length trade-off?* Short segments = faster adaptation and startup, but more requests
   and worse compression; long segments = efficient but slow to react. 2-6 s is typical.
4. *Throughput vs buffer-based ABR?* Throughput-based follows measured speed (reacts fast, can
   oscillate); buffer-based (BOLA) uses buffer occupancy (stable, slower to ramp up). dash.js mixes them.
5. *Why HTTP instead of a special streaming protocol?* HTTP works through firewalls, uses existing
   CDNs and caches, and scales; the intelligence moves into the client.

---

## Stage 3 - Load balancer (HAProxy)

**(a) Problem.** Three edges exist, but viewers should not need to know which one to use, and
must not be sent to a dead one.

**(b) Theory.** A **load balancer** is a single entry point that spreads requests across
backend servers. **Layer 4** balancing (TCP) only sees IPs/ports; **Layer 7** (HTTP) sees URLs
and headers and can route by path (we send `/dash/` to edges and `/` to the player). Algorithms:
**roundrobin** (take turns), **leastconn** (fewest open connections - better for long or uneven
requests), source hash / consistent hashing (same client or URL to the same server - improves cache
hit ratio). **Active health checks** probe each server (`GET /healthz` every 2 s); after `fall`
consecutive failures the server is DOWN, after `rise` successes it is UP again. **Retries** and
**redispatch** retry a failed connection on another server, hiding some failures from users.

**(c) What was built.** `loadbalancer/haproxy.cfg`: frontend on :8000 with a path ACL;
`be_edges` with `balance "${LB_ALGO}"`, `option httpchk` + `http-check send/expect`,
`inter 2s fall 3 rise 2`, `retries 2`, `option redispatch`, response header
`X-LB-Server: %[srv_name]`; `be_player`; stats page on :8404. Scripts: `kill_edge.sh`,
`revive_edge.sh`, `set_lb_algo.sh`, `failover_measure.py`.

**(d) Run and expect.** Six sequential requests rotate edge1, edge2, edge3. Stats page shows
three green servers. `failover_measure.py` reports DOWN after ~6 s and UP ~4 s after restart.

**(e) Break it.** Kill an edge during playback (the player keeps going). Kill two edges. Kill
all three (HAProxy returns 503 - no healthy server). Make one edge slow with `set_delay.sh` and
compare roundrobin vs leastconn under `flood.py` load. Change `fall`/`inter` and re-measure
detection time.

**(f) Layman.** A receptionist at the door sends each visitor to a counter. Every two seconds
she checks that each counter is staffed; if a counter does not answer three times, she stops
sending people there until it answers twice again.

**(g) Interview questions.**
1. *L4 vs L7 load balancing?* L4 forwards TCP/UDP connections by IP/port (fast, protocol
   agnostic); L7 parses HTTP and can route by path/host/header, add headers, retry requests.
2. *Why rise/fall instead of reacting to one failed check?* Avoids flapping on a single lost
   packet; trade-off is detection time (fall x inter).
3. *Roundrobin vs leastconn?* Roundrobin is fine for short, uniform requests; leastconn adapts
   when requests have different durations or a server is slower.
4. *How do users notice a failure before the health check marks it DOWN?* Connection attempts
   to the dead server fail; with retries + redispatch HAProxy resends to another server, so users
   mostly see extra latency (up to the connect timeout) instead of errors.
5. *Is the load balancer itself a single point of failure?* Yes here. In production you run two
   or more with a floating IP (VRRP/keepalived), DNS with several IPs, or anycast.

---

## Stage 4 - Chaos and attack demos

**(a) Problem.** Systems look fine on a perfect network. Real networks lose packets, add delay,
have limited bandwidth, and sometimes receive floods of traffic. We need to reproduce that on
purpose.

**(b) Theory.** Linux traffic control (**tc**) attaches a **queueing discipline (qdisc)** to an
interface's **egress** (outgoing) queue. **netem** emulates WAN behaviour: `loss X%`,
`delay Y ms [jitter]`, duplication, reordering. **tbf** (token bucket filter) limits rate:
tokens arrive at the configured rate, a packet needs tokens to leave, excess waits (up to
`latency`) or is dropped. Each container has its own network namespace and thus its own
interfaces and qdiscs. A **flood** sends many requests to exhaust server resources (connections,
CPU, bandwidth). **Rate limiting** (nginx `limit_req`, leaky bucket per client IP) rejects excess
requests early with 429, protecting the server. A single-machine flood is a *DoS demo*; a real
**DDoS** comes from thousands of distributed sources and must be absorbed upstream (anycast CDN,
scrubbing centres, SYN cookies, provider filtering).

**(c) What was built.**
* `chaos/Dockerfile` - tools image (tc, dig, curl, tcpdump, python3 + aiohttp).
* `scripts/lib.sh` - `in_netns` runs a throw-away tools container inside the target's network
  namespace with NET_ADMIN; `apply_qdisc` applies a qdisc to all non-loopback interfaces.
* `set_loss.sh`, `set_delay.sh`, `set_bandwidth.sh`, `clear_netem.sh`, `show_netem.sh`,
  `kill_edge.sh`, `revive_edge.sh`.
* `flood.py` - asyncio + aiohttp workers; reports req/s, error rate, p50/p95/p99; JSON output.
* `toggle_ratelimit.sh` (on/off/status + `nginx -s reload`), `ratelimit_compare.sh` (before/after).
* `capture.sh` - tcpdump into `results/*.pcap`.

**(d) Run and expect.** `set_loss.sh edge2 10` then ping shows about 10 % loss.
`ratelimit_compare.sh` shows accepted rate dropping to about the limit and many 429s when ON.

**(e) Break it.** Combine delay + bandwidth on one edge and watch leastconn avoid it. Flood
through HAProxy (mostly cache hits - edges cope) vs directly at the origin (no cache). Flood with
rate limiting on and watch a normal `curl` from the host still succeed (different source IP).

**(f) Layman.** I built a "bad weather machine" for the network - it can make roads slow, lose
some parcels, or narrow the road. And I sent a crowd of fake customers to one shop; the bouncer
(rate limit) only lets a few in per second, so the shop does not collapse.

**(g) Interview questions.**
1. *Why does netem only affect egress?* qdiscs shape the outgoing queue; to affect incoming
   traffic you use an IFB device or shape on the other side. We shape the server side, where data flows out.
2. *How do you run tc in a container whose image has no tc?* Start a tools container with
   `--network container:<target>` and `--cap-add NET_ADMIN`; it shares the target's interfaces.
3. *What do p95/p99 tell you that the average does not?* Tail latency - what the slowest 5 %/1 %
   of users experience; averages hide spikes.
4. *Why 429 instead of 503 for rate limiting?* 429 Too Many Requests tells the client it is
   being limited (it may retry later); 503 suggests the server is broken.
5. *Why is your flood not a real DDoS test?* One source IP, one machine, a shared CPU with the
   target, no network-layer attacks; per-IP limiting stops it easily, a botnet would not be stopped.

---

## Stage 5 - HTTP/1.1 vs HTTP/2 vs HTTP/3

**(a) Problem.** A web page or player needs many small files. How fast they arrive depends on
the HTTP version, especially when packets are lost.

**(b) Theory.**
* **HTTP/1.1**: one request at a time per TCP connection (pipelining is practically unused).
  Browsers open ~6 connections per host; request 7 waits = **head-of-line (HOL) blocking at the
  request level**. Each connection costs a TCP + TLS handshake.
* **HTTP/2**: one TCP connection, many **streams** multiplexed as binary frames, HPACK header
  compression. Request-level HOL is gone - but all streams share one TCP byte stream. If one TCP
  segment is lost, TCP delivers nothing after it until the retransmission arrives, so **all
  streams wait = HOL blocking at the TCP level**. Under loss HTTP/2 can be worse than six HTTP/1.1
  connections (a loss stalls only one of six).
* **HTTP/3**: runs on **QUIC** over UDP. QUIC implements reliability, congestion control and
  TLS 1.3 itself, **per stream**: a lost packet only blocks the streams whose data it carried.
  Handshake: 1-RTT for new connections (transport + crypto combined), **0-RTT** on resumption
  (send the request in the first flight; replay risk for non-idempotent requests). Connection IDs
  let connections survive IP changes (Wi-Fi to 4G). Browsers discover HTTP/3 via the **Alt-Svc**
  header (`h3=":8443"`) on an HTTP/1.1 or 2 response, then try QUIC next time.

**(c) What was built.** `web-protocols/gen_images.py` (100 x 48x48 noise PNGs + index.html that
reports protocol per resource via Resource Timing), `web-protocols/Caddyfile` (`tls internal`,
`protocols h1 h2 h3`, https on 8443, no-store), compose publishes TCP+UDP 8443,
`scripts/benchmark_protocols.py` (curl `--parallel` inside the chaos container, loss via
`set_loss.sh caddy X`, warm-up + N runs, CSV/JSON/PNG, HTTP/3 support detected honestly).

**(d) Run and expect.** `curl --http2 ... -w '%{http_version}'` prints 2; Alt-Svc header present.
Benchmark writes a chart of mean page-load time per protocol and loss level.

**(e) Break it.** Increase loss to 5 % and 10 %; add delay (`set_delay.sh caddy 50`) to make
handshake costs visible; reduce HTTP/1.1 parallelism to 1 to show request-level HOL.

**(f) Layman.** HTTP/1.1 is six checkout lanes, one customer each at a time. HTTP/2 is one lane
where everyone is served in parallel - but if one item falls on the floor, the whole lane stops
until it is picked up. HTTP/3 gives every customer their own little conveyor belt on the same
lane, so a dropped item only stops one customer.

**(g) Interview questions.**
1. *Two kinds of head-of-line blocking?* Request-level (HTTP/1.1: response 2 waits for response
   1 on a connection) - solved by HTTP/2 multiplexing. Transport-level (TCP: a lost segment blocks
   all later bytes) - solved by QUIC's independent streams.
2. *Why does QUIC use UDP?* TCP is implemented in OS kernels and middleboxes; changing it is
   nearly impossible. UDP lets QUIC run in user space and evolve quickly.
3. *What is 0-RTT and its risk?* Resumed clients send data in the first packet using a previous
   session's keys; an attacker can replay it, so only idempotent requests should use it.
4. *How does a browser find out a server speaks HTTP/3?* Alt-Svc response header (or an HTTPS DNS
   record); it then races/tries QUIC on the advertised UDP port.
5. *Why could HTTP/2 be slower than HTTP/1.1 under loss?* One TCP connection: one loss shrinks
   one congestion window and stalls all streams; with 6 connections a loss affects 1/6 of transfers.

---

## Stage 6 - DNS hierarchy

**(a) Problem.** Users type names, computers need IP addresses. And a streaming service wants
each user sent to a *nearby* edge.

**(b) Theory.** DNS is a distributed, hierarchical database. A **stub resolver** (in your OS)
asks a **recursive resolver** (ISP or 8.8.8.8). The recursive resolver walks the tree: it asks a
**root** server, which returns a **referral** (NS records + **glue** A records) to the **TLD**
server (`.test`), which refers to the domain's **authoritative** server, which returns the
answer with the **AA** flag. Each record has a **TTL**: resolvers cache answers for that long.
Record types: **A** (IPv4), **AAAA** (IPv6), **NS** (name server of a zone), **MX** (mail server,
with priority), **CNAME** (alias), **SOA** (zone metadata: serial, timers). **GeoDNS** answers
differently depending on who asks - but the authoritative server sees the **resolver's** IP, not
the user's; EDNS Client Subnet (ECS) is the standard fix. Short TTLs allow fast failover but
increase query load; long TTLs reduce load but keep users on a dead IP.

**(c) What was built.**
* `dns/root/` - CoreDNS root zone: NS for `.`, delegation `test. NS ns1.tld.test.` + glue.
* `dns/tld/` - CoreDNS `test.` zone: delegations for `netplay.test` and `partner.test` + glue.
* `dns/auth/` - CoreDNS with the **view** plugin: region A (resolver-a / client-a / region A
  subnet) gets `db.netplay.test.region-a` (www -> edge1), region B gets www -> edge2, everyone else
  the default (www -> HAProxy). A, NS, MX, SOA records; `partner.test` zone with MX.
* `dns/resolver/` - Unbound image; `root.hints` points to our root; iterator-only, `.test`
  unblocked, `unbound-control` enabled for cache flushes.
* Compose: networks `netplay_dns`, `netplay_region_a`, `netplay_region_b`; clients use their
  regional resolver via `dns:`.
* `scripts/dns_trace.sh` (manual step-by-step + `dig +trace`), `scripts/dns_ttl_experiment.sh`.

**(d) Run and expect.** Root gives referral, TLD gives referral, auth gives AA answer; region A
gets 172.30.0.11, region B 172.30.0.12; MX for partner.test is `10 mail.partner.test.`.
TTL experiment switch time is about the TTL.

**(e) Break it.** Stop `dns-tld`: cached names still resolve until TTL expiry, new names fail
(SERVFAIL). Stop `dns-auth` similarly. Introduce a zone syntax error and read the CoreDNS log.
Forget to bump the serial and see that the change is ignored. Run the TTL experiment with 5 and 60.

**(f) Layman.** DNS is a chain of phone books: the national book says which regional book to
check, the regional book says which company book to check, and the company book has the number.
Your local operator remembers answers for a while (the TTL) - so if a number changes, people may
keep calling the old number until the operator forgets it.

**(g) Interview questions.**
1. *Recursive vs authoritative server?* Authoritative servers own zone data and answer for it;
   recursive resolvers find answers on behalf of clients by walking the hierarchy and caching.
2. *What is a glue record?* An A record for a name server that lives inside the zone it serves
   (ns1.netplay.test for netplay.test), included in the referral to break the circular dependency.
3. *How does TTL affect failover?* Clients keep using a cached answer until its TTL expires, so
   worst-case switch time is about the TTL (plus any resolver that ignores TTLs).
4. *Why is GeoDNS imprecise?* The authoritative server sees the resolver's address; a user on a
   public resolver far away gets a far edge. ECS or anycast solve it.
5. *What does the SOA serial do?* Version number of the zone; secondaries (and CoreDNS `reload`)
   only pick up changes when it increases/changes.

---

## Stage 7 - Mail: SMTP, POP3, IMAP

**(a) Problem.** Operators need alerts (an edge died), and mail is a classic multi-protocol system
that shows DNS (MX), server-to-server transfer and client access working together.

**(b) Theory.** **SMTP** (port 25) moves mail: a client submits to its own server, which looks up
the recipient domain's **MX** record, connects to that server and transfers the message with
commands `EHLO`, `MAIL FROM`, `RCPT TO`, `DATA`, `.`, `QUIT`. The envelope (MAIL FROM/RCPT TO) is
separate from the headers (From:/To:). **STARTTLS** upgrades the plain connection to TLS after
`EHLO` (opportunistic unless enforced). Mail is stored (here **Maildir**: one file per message).
Users read it with **POP3** (port 110: download, usually delete, single device) or **IMAP**
(port 143: messages and flags stay on the server, multiple devices stay in sync, server-side search).
**LMTP** is how the MTA (Postfix) hands mail to the mailbox server (Dovecot). An **open relay**
accepts mail for any destination from anyone - abused by spammers; we only relay for private IPs.

**(c) What was built.**
* `mail/Dockerfile` - Debian + Postfix + Dovecot (imapd, pop3d, lmtpd), vmail user, snakeoil cert.
* `mail/entrypoint.sh` - creates users from env (passwords from `.env`), Postfix virtual domain +
  LMTP transport, STARTTLS `may`, relay restrictions, logs to stdout; starts Dovecot and Postfix.
* `mail/dovecot.conf` - POP3 + IMAP + LMTP, passwd-file users, Maildir, TLS.
* DNS: `netplay.test MX 10 mail.netplay.test` (172.31.0.25), `partner.test MX 10 mail.partner.test` (172.31.0.26).
* Scripts: `send_mail.py`, `read_pop3.py`, `read_imap.py`, `mail_demo.sh`, `alert_edge_down.py`.

**(d) Run and expect.** alice@netplay.test -> carol@partner.test is relayed after an MX lookup
(`relay=mail.partner.test[172.31.0.26]:25 status=sent`). mail_demo shows IMAP keeps, POP3 deletes.

**(e) Break it.** Stop `resolver-a`: Postfix defers mail ("Host or domain name not found") and
retries later - restart the resolver and watch the queue flush (`docker exec netplay-mail-netplay
postqueue -p`, `postqueue -f`). Stop `mail-partner`: mail is queued, not lost. Remove the MX
record (bump serial): Postfix falls back to the A record of the domain - if none, mail bounces.
Capture with and without STARTTLS.

**(f) Layman.** SMTP is the postal trucks between post offices; the MX record is the address of
the right post office for a town. POP3 is like collecting your letters and taking them home -
the post office keeps nothing. IMAP is like a PO box you can check from any branch; the letters
stay there.

**(g) Interview questions.**
1. *How does a mail server know where to deliver mail for another domain?* DNS MX lookup for the
   domain (lowest preference first), then A/AAAA of that host, then SMTP to port 25.
2. *POP3 vs IMAP?* POP3 downloads (and usually deletes); state lives on the client. IMAP keeps
   mail and flags on the server, supports folders and server-side search, syncs many devices.
3. *What does STARTTLS protect and what not?* It encrypts the SMTP session (commands, addresses,
   content) against passive sniffing; opportunistic STARTTLS can be stripped by an active attacker
   (MTA-STS/DANE fix that), and it does not encrypt the mail at rest.
4. *Envelope vs headers?* Envelope (MAIL FROM/RCPT TO) is used for routing and bounces; headers
   (From:/To:) are what the user sees; they can differ (BCC, mailing lists, spoofing - hence SPF/DKIM/DMARC).
5. *What is an open relay?* A server that forwards mail from anyone to anywhere; spammers abuse
   it. `reject_unauth_destination` + `mynetworks` limits relaying to trusted clients.

---

## Stage 8 - Dashboard

**(a) Problem.** Many scripts and commands; demos and interviews need one place to click and see results.

**(b) Theory.** A **REST-ish API** exposes actions as HTTP endpoints returning JSON. **FastAPI**
uses Python type hints/pydantic to validate input and runs on an ASGI server (uvicorn). The
frontend is a static page using `fetch()` and Chart.js. Long tasks run in background threads as
"jobs" that the page polls. Running scripts that call `docker` from inside a container needs the
**Docker socket** - which grants root-equivalent control, a serious security risk outside a lab.

**(c) What was built.** `dashboard/app.py` (endpoints for status, chaos, kill/revive, CDN stats,
LB stats, live probe, failover job, flood job, rate limit, DNS trace, mail send/read, alert check,
benchmark job, test suite job, results listing), `dashboard/static/index.html` + `app.js` (tabs:
Protocols, Streaming, CDN, DNS, Mail, Attack, Backbone placeholder, System; charts for hit rate,
live latency, benchmark, flood and rate-limit comparison), `dashboard/Dockerfile` (python slim +
docker CLI copied from the official docker CLI image).

**(d) Run and expect.** `--profile dashboard up`, open port 8080, CDN tab shows hit ratios and a
live latency line labelled with the edge that answered.

**(e) Break it.** Kill an edge from the CDN tab and watch the latency chart and HAProxy table
change. Run the flood while watching latency. Stop the dashboard's network access to DNS (stop
dns profile) and see the DNS tab show errors gracefully.

**(f) Layman.** A control panel with buttons for every experiment and charts that show what happened.

**(g) Interview questions.**
1. *Why does the dashboard call existing scripts instead of re-implementing them?* One source of
   truth; the same experiments run from the terminal, tests and dashboard.
2. *What is the risk of mounting docker.sock?* Anyone controlling the container can start a
   privileged container mounting the host filesystem = root on host.
3. *How do you prevent command injection?* Allow-lists for container names/users, pydantic range
   validation, and `subprocess.run` with argument lists (no shell).
4. *Why background jobs?* Benchmarks take minutes; HTTP requests would time out. The client polls `/api/jobs/{id}`.
5. *How would you productionise it?* Authentication, a dedicated control service with narrow
   permissions instead of docker.sock, metrics via Prometheus, persistent job storage.

---

## Stage 9 - MPLS (theory only)

**(a) Problem.** Between data centres and inside ISPs, operators need to control which paths
traffic takes, recover from link failures in milliseconds, and separate customers.

**(b) Theory.** MPLS forwards on labels: ingress LER pushes, LSRs swap, egress pops; LDP
distributes labels along IGP paths; RSVP-TE/Segment Routing steer traffic; L3VPNs use a label
stack + VRFs + MP-BGP. Full details in `mpls/README.md`.

**(c) Built.** Only `mpls/README.md` and the dashboard "Backbone" placeholder. Reason: needs
kernel MPLS modules, not available in Codespaces.

**(d)/(e)** Not applicable; the README sketches a Containerlab + FRRouting lab and experiments.

**(f) Layman.** Instead of reading the full address at every crossroads, the first post office
sticks a coloured label on the parcel and every sorting centre just looks at the colour.

**(g) Interview questions.**
1. *Push/swap/pop?* Ingress adds a label, core routers replace it per hop, egress (or penultimate hop) removes it.
2. *Why MPLS if IP routing works?* Traffic engineering (non-shortest paths), fast reroute, VPNs, QoS.
3. *What does LDP do?* Assigns labels to IGP prefixes and advertises them to neighbours, creating LSPs.
4. *What is an L3VPN?* Customer routes in separate VRFs, exchanged via MP-BGP with route
   distinguishers/targets; an inner label identifies the VPN, an outer label the transport path.
5. *Why not in your lab?* Kernel MPLS modules cannot be loaded in Codespaces; documented the
   Containerlab + FRR design instead of shipping something untested.

---

# Technology deep dive

## Docker

* **Image vs container**: an image is a read-only template made of layers (each Dockerfile
  instruction adds one); a container is a running instance with a thin writable layer on top.
* **Namespaces** give isolation: PID (own process tree), NET (own interfaces, routes, iptables,
  qdiscs - why tc per container works), MNT (own filesystem view), UTS (hostname), IPC, USER.
* **cgroups** limit resources: `mem_limit: 64m` sets the memory cgroup limit; exceeding it gets
  the process OOM-killed (exit 137).
* **Capabilities**: root inside a container is restricted; `NET_ADMIN` adds the right to change
  network config (tc), `NET_RAW` to open raw sockets (ping, tcpdump).
* **Bridge networks**: each user-defined network is a Linux bridge with a subnet; containers get
  veth pairs. Docker runs an **embedded DNS server (127.0.0.11)** that resolves container/service
  names and forwards other names to the configured `dns:` servers.
* **Volumes** persist data outside the container lifecycle (`media`, `web_site`, `caddy_data`);
  **bind mounts** map host folders (configs, scripts, results).
* **Compose** describes services, networks, volumes in YAML; `depends_on` with
  `service_completed_successfully` orders one-shot jobs; **profiles** start optional groups.
* `--network container:X` makes a new container share X's network namespace (our chaos trick).

## Nginx

* **Architecture**: one master process (reads config, binds ports, manages workers) and a few
  **event-driven workers**. Each worker runs an event loop using **epoll** (Linux): it asks the
  kernel "which of my thousands of sockets are ready?" and handles them without blocking, so one
  worker serves thousands of connections without one thread per connection.
* **Reverse proxy**: `proxy_pass` forwards requests to an upstream; `keepalive` reuses upstream
  connections; `proxy_http_version 1.1` + empty `Connection` header are needed for that.
* **proxy_cache**: the cache key (`proxy_cache_key`) is hashed with MD5; the hash names the file
  on disk (`levels=1:2` creates sub-directories from the last hash characters). Keys and metadata
  live in the shared-memory `keys_zone` so all workers see them. A **cache loader** process loads
  metadata at start; the **cache manager** process enforces `max_size` by removing least recently
  used entries and removes entries idle longer than `inactive`.
* **Cache lock**: the first request for a missing key fetches; others wait up to
  `proxy_cache_lock_timeout`, then they go to the upstream themselves (uncached).
* **Stale + background update**: serve expired content while one background subrequest refreshes it.
* **limit_req**: leaky-bucket rate limiting per key (client IP) with `burst` and `nodelay`.
* **Reload** (`nginx -s reload`): master re-reads config, starts new workers, old workers finish
  current requests - zero downtime.
* **njs**: a JavaScript subset embedded in nginx for small logic (our `/stats`).

## Caddy

* Go web server with **automatic HTTPS**. `tls internal` creates a local CA (root + intermediate)
  stored in `/data/caddy/pki` and issues certificates for the site names.
* Supports HTTP/1.1, HTTP/2 and **HTTP/3 (QUIC, via the quic-go library)** on the same port
  number (TCP for h1/h2, UDP for h3) and adds the **Alt-Svc** header automatically.

## HTTP/1.1 vs 2 vs 3 (summary table)

| | HTTP/1.1 | HTTP/2 | HTTP/3 |
|---|---|---|---|
| Transport | TCP (+TLS optional) | TCP + TLS (in browsers) | QUIC over UDP (TLS 1.3 built in) |
| Format | text | binary frames | binary frames (QUIC streams) |
| Parallelism | ~6 connections | many streams on 1 connection | many independent streams on 1 connection |
| HOL blocking | request level | TCP level | none across streams |
| Header compression | none | HPACK | QPACK |
| New connection setup | TCP 1 RTT + TLS 1-2 RTT | same | 1 RTT (0-RTT on resumption) |
| Connection migration | no | no | yes (connection IDs) |

## tc and netem

* `tc qdisc replace dev eth0 root netem loss 5%` - root qdisc on egress of eth0.
* netem parameters: `delay 100ms 20ms` (jitter), `loss 5%`, `duplicate`, `reorder`, `corrupt`.
* `tbf rate 500kbit burst 32kbit latency 400ms` - token bucket rate limiting.
* Only one root qdisc per interface: setting loss replaces a previous delay (you can combine:
  `netem delay 50ms loss 2%`).
* Inspect with `tc -s qdisc show` (shows sent/dropped counters).

## FFmpeg + DASH

* **lavfi** virtual inputs (`testsrc2`, `sine`) generate media without files.
* `-filter_complex split/scale` builds the ladder; `libx264 -preset veryfast` trades compression
  for speed; `-b:v / -maxrate / -bufsize` cap bitrate (VBV) so segments do not exceed the
  bandwidth a player planned for.
* Keyframes: `-g` (GOP size), `-keyint_min`, `-sc_threshold 0` (no extra keyframes at scene
  cuts), `-force_key_frames expr:gte(t,n_forced*4)` -> segment-aligned keyframes.
* DASH muxer: `-seg_duration 4`, `-use_template 1` (SegmentTemplate), `-use_timeline 0`
  (fixed duration), `-adaptation_sets "id=0,streams=v id=1,streams=a"`.
* dash.js ABR: throughput rule + BOLA (buffer) + insufficient-buffer and dropped-frames rules;
  it starts conservatively and ramps up.

## CoreDNS

* Single Go binary; behaviour composed of **plugins** listed per **server block** (zone + port)
  in the **Corefile**: `file` (serve a zone file; `reload` checks the SOA serial), `log`,
  `errors`, `view` (choose server block by expression on the request, e.g. `client_ip()`),
  `forward`, `cache`, etc.
* No built-in iterative recursion -> we used Unbound for the resolvers.
* Zone files: `$ORIGIN`, `$TTL`, SOA, NS, A, MX records; names without a trailing dot are relative.

## Unbound (resolver)

* Validating, recursive, caching resolver. Starts from **root hints**, follows referrals, caches
  every RRset with its TTL. `unbound-control flush <name>` clears one name from the cache.

## HAProxy

* Event-driven proxy for TCP (L4) and HTTP (L7). Sections: `global`, `defaults`, `frontend`
  (listeners + routing rules/ACLs), `backend` (servers + algorithm + checks), `listen` (both).
* Algorithms: roundrobin, static-rr, leastconn, source, uri, hdr, random; `hash-type consistent`.
* Health checks: `option httpchk`, `http-check send/expect`, `inter`, `fall`, `rise`.
  Passive checks (`observe layer7`) can also mark servers down on real-traffic errors.
* Stats page/CSV and a runtime API socket for live changes (enable/disable servers, weights).

## Postfix and Dovecot

* Postfix is a set of small daemons coordinated by `master`: `smtpd` (receives), `cleanup`,
  `qmgr` (queue manager), `smtp` (sends, does MX lookups), `lmtp` (delivers to Dovecot).
  Mail that cannot be delivered stays in the **deferred queue** and is retried with backoff.
* SMTP session: `220` greeting, `EHLO` -> capabilities (STARTTLS, SIZE, PIPELINING),
  `MAIL FROM:<a>`, `RCPT TO:<b>`, `DATA`, message, `.`, `250 queued`, `QUIT`.
* Dovecot: IMAP/POP3 server, authentication (passdb/userdb), mail storage (Maildir: `new/`,
  `cur/`, `tmp/`; flags encoded in file names), LMTP delivery.

## TLS

* **CA / certificates**: a certificate binds a public key to a name, signed by a CA the client
  trusts. Our labs use self-signed / internal CAs, hence browser warnings.
* **TLS 1.3 handshake**: ClientHello (key share, SNI, ALPN e.g. `h2`) -> ServerHello (key share)
  + encrypted certificate/finished -> client finished: 1 RTT; 0-RTT with resumption (PSK).
* **ALPN** negotiates h2 vs http/1.1 inside the TLS handshake.
* **Why QUIC is hard to read in Wireshark**: QUIC encrypts almost the whole packet including most
  transport headers (packet numbers, ACKs); only the Initial packets are protected with keys
  derivable from the connection ID. Without the session secrets you see UDP blobs.
* **SSLKEYLOGFILE**: browsers/curl (OpenSSL, NSS, BoringSSL) can write per-session secrets to a
  file; Wireshark uses it to decrypt TLS and QUIC.

## Wireshark

* Captures (or opens .pcap) and decodes packets with **dissectors** (one per protocol) that hand
  the payload to the next dissector (Ethernet -> IP -> TCP -> TLS -> HTTP/2). Ports and heuristics
  pick dissectors; "Decode As" overrides (e.g. SMTP on 2525). Useful: display filters (`smtp`,
  `dns`, `quic`, `tcp.analysis.retransmission`), Follow TCP Stream, Statistics -> Conversations.

## FastAPI

* Python web framework built on Starlette (ASGI) and pydantic: function signatures define query
  and body parameters; validation errors become 422 responses automatically; interactive docs at
  `/docs` (try http://localhost:8080/docs). Plain `def` endpoints run in a thread pool, so blocking
  subprocess calls do not freeze the event loop.

## MPLS

* See Stage 9 and `mpls/README.md`: labels (20-bit, stackable), LER/LSR, push/swap/pop, PHP,
  LDP, RSVP-TE, Segment Routing, L3VPN (VRF + MP-BGP), fast reroute, QoS (TC bits).

---

# What I wrote vs what tools do

| Area | The tool does | I designed / wrote |
|---|---|---|
| CDN | nginx proxies, stores, evicts, locks | Cache policy (key, validity, lock, stale, sizes), headers, log format, njs `/stats`, cache experiments |
| Video | FFmpeg encodes and segments; dash.js plays and adapts | Bitrate ladder, segment/keyframe alignment, player UI + metrics + chart + edge display |
| Load balancing | HAProxy balances and health-checks | Routing ACLs, algorithm switch, check timings, failover measurement script |
| Chaos | Linux tc/netem/tbf | The namespace-joining technique, scripts, flood tool, rate-limit toggle and comparison |
| HTTP versions | Caddy and curl implement the protocols | Test page generator, benchmark methodology, loss sweep, honest HTTP/3 detection, charts |
| DNS | CoreDNS/Unbound resolve | Whole private hierarchy, zones, delegations + glue, geo views, trace and TTL experiments |
| Mail | Postfix/Dovecot implement SMTP/POP3/IMAP | Two-domain setup, user provisioning, MX design, demo and alert scripts |
| Dashboard | FastAPI/Chart.js | API design, job runner, validation, all UI and charts |
| Glue | Docker Compose | Networks/IP plan, profiles, memory limits, test suite, documentation |

---

# Limits vs real Netflix

* **Scale**: one host, microsecond "network"; real CDNs have thousands of servers in hundreds of
  locations and terabits of capacity.
* **Open Connect**: Netflix places its own cache appliances inside ISPs and pre-fills them
  (proactive caching overnight) rather than pulling on first MISS.
* **Steering**: Netflix's control plane chooses the cache per client using network topology and
  health (BGP-based), not only GeoDNS.
* **Encoding**: per-title / per-shot encoding, many renditions, codecs (AVC, HEVC, VP9, AV1),
  HDR, multiple audio tracks, subtitles; DRM (Widevine/PlayReady/FairPlay) - none here.
* **Protocols**: real traffic is all HTTPS; our CDN path is plain HTTP inside Docker.
* **Reliability**: no redundant load balancer, no multi-region origin, no autoscaling.
* **Security**: lab shortcuts (docker.sock, plain-text mail passwords, relay for private IPs).
* **Observability**: simple counters instead of a metrics/logging pipeline.
* **DDoS**: our flood is one machine; real defence is distributed (anycast, scrubbing).

---

# Glossary

* **ABR** - Adaptive Bitrate: player picks quality per segment.
* **Alt-Svc** - HTTP header advertising an alternative protocol/port (e.g. h3).
* **Anycast** - same IP announced from many places; routing picks the nearest.
* **Authoritative server** - DNS server that owns a zone's records.
* **Backend** - group of servers behind a load balancer.
* **Bitrate ladder** - list of renditions (resolution + bitrate).
* **Cache key** - value identifying a cached object (here the URI).
* **Cache stampede** - many simultaneous misses overloading the origin.
* **cgroup** - kernel feature limiting resources of a process group.
* **CDN** - Content Delivery Network.
* **Container** - isolated process group created from an image.
* **DASH** - Dynamic Adaptive Streaming over HTTP.
* **Edge** - cache server close to users.
* **Egress** - outgoing traffic of an interface.
* **FEC (MPLS)** - Forwarding Equivalence Class: packets treated the same way.
* **Glue record** - A record of a name server included with a delegation.
* **GOP** - Group of Pictures: frames between keyframes.
* **Health check** - periodic probe deciding if a server is UP.
* **HOL blocking** - head-of-line blocking: later items wait behind a stuck first item.
* **HIT / MISS / STALE** - served from cache / fetched from origin / expired copy served.
* **IMAP / POP3** - mailbox access protocols (sync on server / download).
* **Keyframe (I-frame)** - frame decodable on its own.
* **LDP** - Label Distribution Protocol (MPLS).
* **LMTP** - Local Mail Transfer Protocol (MTA to mailbox server).
* **LRU** - Least Recently Used eviction.
* **Maildir** - mail storage format, one file per message.
* **Manifest (MPD)** - DASH description of renditions and segments.
* **MX record** - mail exchanger for a domain, with priority.
* **Namespace** - kernel isolation of a resource (network, PID, mount...).
* **netem** - network emulator qdisc (loss, delay).
* **Origin** - authoritative source of content behind the CDN.
* **p95 / p99** - 95th / 99th percentile latency.
* **qdisc** - queueing discipline attached to an interface.
* **QUIC** - UDP-based encrypted transport used by HTTP/3.
* **Rate limiting** - capping request rate per client.
* **Recursive resolver** - DNS server that walks the hierarchy for clients.
* **Referral** - DNS answer pointing to the next server (NS records).
* **Rendition / Representation** - one quality version of the video.
* **Reverse proxy** - server that receives client requests and forwards them to backends.
* **rise / fall** - consecutive successes/failures to mark a server UP/DOWN.
* **RTT** - round-trip time.
* **Segment** - short piece (4 s) of a rendition.
* **SNI** - Server Name Indication: hostname sent in the TLS ClientHello.
* **SOA** - Start of Authority record (zone metadata, serial).
* **STARTTLS** - command upgrading a plain-text connection to TLS.
* **tbf** - token bucket filter qdisc (rate limiting).
* **TTL** - time to live: how long a DNS answer (or cache entry) may be reused.
* **Volume** - Docker-managed persistent storage.
* **0-RTT** - sending application data in the first packet of a resumed connection.
