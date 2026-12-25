# NetPlay - Testing guide

Every command below is run from the **repository root** in a bash terminal (Codespaces
terminal or Linux/WSL). "Expected" shows the *shape* of the output; numbers such as times
and counts are whatever your machine measures - write them in NOTES.md.

Run the automated checks any time:

```bash
bash scripts/test_all.sh
```

Expected (core only; DNS/mail are SKIP until their profiles run):

```
PASS  core services up                   7 running, video-prep exit 0
PASS  DASH manifest via LB               HTTP 200, 4 representations
PASS  cache MISS then HIT (edge1)        1st=MISS 2nd=HIT
PASS  LB failover (edge1 stopped)        12/12 OK, served by: 6 edge2 6 edge3
PASS  packet loss applies (edge3 30%)    netem active; measured ping: <N>% packet loss
PASS  rate limiting (origin)             40 fast requests: <a> x 200, <b> x 429
SKIP  DNS resolves (geo + MX)            profile dns not running
SKIP  mail send/receive (SMTP+IMAP)      profile mail not running
TOTAL: 6 passed, 0 failed, 2 skipped
```

The summary is saved in `results/test_summary.txt`.

---

## Stage 0 - Start-up

```bash
cp .env.example .env
docker compose up --build -d
docker compose ps
docker logs netplay-video-prep | tail -n 5
```

Expected: `docker compose ps` lists origin, edge1-3, haproxy, player, chaos as `running`
(video-prep is not listed by `ps` once it has exited; `docker ps -a` shows `Exited (0)`).
The video-prep log ends with `[video-prep] Total files: <n>`.

Memory check (stay well below 8 GB):

```bash
docker stats --no-stream --format "table {{.Name}}\t{{.MemUsage}}"
```

---

## Stage 1 - CDN (origin + 3 edges)

### 1a. Origin directly

```bash
curl -sI http://localhost:8090/dash/manifest.mpd
```

Expected: `HTTP/1.1 200 OK`, `Content-Type: application/dash+xml`, `X-Origin: origin`.

### 1b. MISS then HIT on one edge

```bash
curl -s -o /dev/null -D - http://localhost:8081/dash/init-0.m4s | grep -iE 'x-cache|x-served'
curl -s -o /dev/null -D - http://localhost:8081/dash/init-0.m4s | grep -iE 'x-cache|x-served'
```

Expected: first `X-Cache-Status: MISS`, second `X-Cache-Status: HIT`, both `X-Served-By: edge1`.
(If the file was already requested before, both say HIT - use another chunk, or
`bash scripts/reset_edge_stats.sh --purge-cache`.)

### 1c. Make the origin "far away" and measure the cache benefit

```bash
bash scripts/reset_edge_stats.sh --purge-cache
bash scripts/set_delay.sh origin 100
bash scripts/cache_demo.sh
bash scripts/clear_netem.sh origin
```

Expected: a table where the 1st column is `MISS` with a time of at least ~0.2 s (100 ms delay
is added to every packet the origin sends, and TCP needs several round trips), and the 2nd
column is `HIT` with a time of a few milliseconds. Then `/stats` JSON for each edge.

### 1d. Hit/miss counters

```bash
bash scripts/edge_stats.sh
```

Expected: `edge1: {"edge":"edge1","total":N,"hit_ratio":0.xx,"HIT":..,"MISS":..,...}`

### 1e. Stale content when the origin is down

```bash
curl -s -o /dev/null -D - http://localhost:8081/dash/chunk-0-00001.m4s | grep -i x-cache   # make sure it is cached
docker stop netplay-origin
curl -s -o /dev/null -w '%{http_code}\n' -D - http://localhost:8081/dash/chunk-0-00001.m4s | grep -iE 'x-cache|^[0-9]'
docker start netplay-origin
```

Expected: while the entry is fresh (10 min) it is a `HIT` with 200. After it expires, nginx
returns `STALE` with 200 instead of a 502 because of `proxy_cache_use_stale`.
A file never requested before returns 502/504 while the origin is down (nothing to serve).

### 1f. Cache lock (stampede protection)

```bash
bash scripts/reset_edge_stats.sh --purge-cache
bash scripts/set_delay.sh origin 300
# 20 parallel requests for the same uncached segment
for i in $(seq 20); do curl -s -o /dev/null http://localhost:8081/dash/chunk-2-00005.m4s & done; wait
docker logs netplay-origin 2>&1 | grep -c 'chunk-2-00005'
bash scripts/clear_netem.sh origin
```

Expected: the origin log shows the segment requested **once** (maybe twice if the lock
timeout was hit), not 20 times. Edge1's `/stats` shows 1 MISS and the rest HIT/UPDATING.

---

## Stage 2 - DASH streaming

```bash
curl -s http://localhost:8000/dash/manifest.mpd | head -n 30
docker run --rm -v netplay_media:/m alpine ls /m/dash | head
```

Expected: an XML `<MPD ...>` with one video AdaptationSet containing 3 `Representation`s
(height 240, 480, 720, bandwidth ~400000 / 1000000 / 2500000) and one audio AdaptationSet;
`SegmentTemplate media="chunk-$RepresentationID$-$Number%05d$.m4s" duration=...`.
The file list shows `init-0.m4s ... init-3.m4s`, `chunk-0-00001.m4s`, ...

Player: open port 8000 (Codespaces: Ports tab). Expected: the test pattern plays (muted),
"Current quality" shows e.g. `1280x720`, buffer grows to ~10-30 s, chart updates every second,
"Load balancer chose" rotates edge1/edge2/edge3.

Break it - throttle every edge:

```bash
for e in edge1 edge2 edge3; do bash scripts/set_bandwidth.sh $e 600kbit; done
# watch the player for ~30 s, then
bash scripts/clear_netem.sh all
```

Expected: estimated bandwidth falls below 1000 kbit/s, quality switches down to 240p
(426x240), "Quality switches" increases, video keeps playing (maybe a short stall if the
buffer empties). After clearing, quality climbs back to 720p.

---

## Stage 3 - Load balancer

```bash
for i in $(seq 6); do curl -s -o /dev/null -D - http://localhost:8000/dash/manifest.mpd | grep -i x-lb-server; done
```

Expected (roundrobin): `edge1, edge2, edge3, edge1, edge2, edge3`.

Stats page: http://localhost:8404/stats (Codespaces: Ports tab, port 8404) - three green rows.

Failover, measured:

```bash
python3 scripts/failover_measure.py --edge edge1
```

Expected: `HAProxy marked edge1 DOWN after ~6s` (fall 3 x inter 2 s; it can be a bit more
or less depending on check timing), later `marked edge1 UP after ~4s` (rise 2 x inter 2 s), and a
JSON summary with `failed_during_outage` (often 0 thanks to `retries` + `option redispatch`,
but some requests may take up to ~3 s = `timeout connect`). Files: `results/failover_*.json|csv`.

Switch algorithm:

```bash
bash scripts/set_lb_algo.sh leastconn
for i in $(seq 6); do curl -s -o /dev/null -D - http://localhost:8000/dash/manifest.mpd | grep -i x-lb-server; done
bash scripts/set_lb_algo.sh roundrobin
```

Expected: with sequential requests leastconn often keeps choosing the same edge (all have 0
open connections, ties are broken in order) - that is correct behaviour; the difference
appears under concurrent load (`flood.py`).

---

## Stage 4 - Chaos and attack demos

### 4a. netem rules

```bash
bash scripts/set_loss.sh edge2 10
bash scripts/show_netem.sh edge2
docker exec netplay-chaos ping -c 50 -i 0.2 -q 172.30.0.12
bash scripts/set_delay.sh edge2 80 20
docker exec netplay-chaos ping -c 10 172.30.0.12
bash scripts/clear_netem.sh edge2
```

Expected: `qdisc netem 8001: dev eth0 root refcnt 2 limit 1000 loss 10%`; ping summary shows
roughly 10 % packet loss (random, so 4-16 % is normal for 50 pings); with delay, ping times
around 60-100 ms. After clearing: `qdisc noqueue`.

### 4b. Flood

```bash
docker exec netplay-chaos python3 /scripts/flood.py --url http://haproxy:8000/dash/manifest.mpd --concurrency 50 --duration 10
```

Expected output format:

```
Requests: <N> in 10.0s  ->  <rps> req/s
OK: <n> (<ok_rps>/s)   error rate: <e>%
Status counts: {'200': ...}
Latency ms: p50=..  p95=..  p99=..  max=..
RESULT_FILE=/results/flood_flood_<ts>.json
```

### 4c. Rate limiting before/after

```bash
bash scripts/ratelimit_compare.sh
```

Expected: a comparison table. With rate limiting ON, `ok_rps` drops to roughly 5/s (the
configured rate) per client IP, `rejected_rps` becomes large (HTTP 429), and `error_rate`
rises close to 1.0 for the flooding client. Saved: `results/ratelimit_compare_latest.json`.

Reminder: this is a single-machine demo, not a real DDoS (see EXPLAIN.md).

---

## Stage 5 - HTTP/1.1 vs HTTP/2 vs HTTP/3

```bash
docker compose --profile web up --build -d
docker exec netplay-chaos curl -sk -o /dev/null -w '%{http_version}\n' --http1.1 https://caddy:8443/
docker exec netplay-chaos curl -sk -o /dev/null -w '%{http_version}\n' --http2 https://caddy:8443/
docker exec netplay-chaos curl -sk -D - -o /dev/null https://caddy:8443/ | grep -i alt-svc
docker exec netplay-chaos curl -V | head -n 1; docker exec netplay-chaos curl -V | grep -o HTTP3
docker exec netplay-chaos curl -sk -o /dev/null -w '%{http_version}\n' --http3-only https://caddy:8443/
```

Expected: `1.1`, `2`, `alt-svc: h3=":8443"; ma=2592000`. The last two lines show whether the
curl in the tools image supports HTTP/3: if `HTTP3` is printed, the last command prints `3`.
If not, curl reports that HTTP/3 is not supported - then HTTP/3 can only be checked with a
browser (below).

Benchmark (takes several minutes; 4 loss levels x 3 protocols x (1 warm-up + runs)):

```bash
pip install matplotlib        # once, for the PNG chart (host only)
python3 scripts/benchmark_protocols.py --runs 3 --losses 0,1,3,5
```

Expected: per-run lines like `HTTP/2   run 1: <ms> ms, 101/101 OK, versions=['2'], rc=0`,
a summary table, and files `results/protocol_benchmark_<ts>.csv`,
`protocol_benchmark_latest.json`, `protocol_benchmark_latest.png`.
What theory predicts (verify, do not assume): at 0 % loss HTTP/2 and HTTP/3 beat HTTP/1.1 for
100 small files (fewer handshakes); as loss grows, HTTP/2's single TCP connection suffers
head-of-line blocking, while HTTP/3 streams are independent.

### Honest limitation + manual Chrome DevTools method

HTTP/3 needs UDP. **Codespaces port forwarding carries TCP only**, so a browser on your laptop
cannot use HTTP/3 to a Codespace. The benchmark therefore runs inside Docker. If the tools
image's curl lacks HTTP/3, HTTP/3 is not measured automatically. Manual method (needs Docker on
your own machine so UDP 8443 is reachable):

1. `docker compose --profile web up -d`, open Chrome at https://localhost:8443/ and accept the
   certificate warning (Caddy's internal CA). Chrome may refuse QUIC with an untrusted CA; to
   trust it, copy the root cert: `docker cp netplay-caddy:/data/caddy/pki/authorities/local/root.crt .`
   and import it into your OS/Chrome trust store (lab machine only), or start Chrome with
   `--origin-to-force-quic-on=localhost:8443 --ignore-certificate-errors-spki-list=...`.
2. DevTools (F12) -> **Network** tab -> right-click the column header -> enable **Protocol**.
3. Reload (Ctrl+Shift+R) twice: the first load uses `h2`; after Caddy's `Alt-Svc` header the
   next load should show `h3`. The page itself also prints the protocol per resource.
4. Add loss: `bash scripts/set_loss.sh caddy 3`, reload, read "Load" time at the bottom of the
   Network tab. Throttling in DevTools does **not** simulate packet loss - use tc.

### Capturing QUIC / TLS for Wireshark

```bash
bash scripts/capture.sh caddy 15 "port 8443" &
docker exec -e SSLKEYLOGFILE=/results/tls_keys.log netplay-chaos curl -sk --http2 -o /dev/null https://caddy:8443/
wait
```

Open the pcap in Wireshark; Edit -> Preferences -> Protocols -> TLS -> "(Pre)-Master-Secret
log filename" = `tls_keys.log`. Without the key file you see only TLS records / QUIC packets;
with it, Wireshark decrypts HTTP/2 frames (works if curl was built with OpenSSL, which logs keys).

---

## Stage 6 - DNS hierarchy

```bash
docker compose --profile dns up --build -d
bash scripts/dns_trace.sh www.netplay.test a
bash scripts/dns_trace.sh www.netplay.test b
```

Expected:
* STEP 1 (root): no answer; AUTHORITY `test. 3600 IN NS ns1.tld.test.`; ADDITIONAL glue `ns1.tld.test. A 172.31.0.11`.
* STEP 2 (TLD): AUTHORITY `netplay.test. NS ns1.netplay.test.` + glue `172.31.0.12`.
* STEP 3 (auth): `flags: qr aa` (aa = authoritative answer) and `www.netplay.test. 30 IN A 172.30.0.11`
  for region a, `172.30.0.12` for region b.
* STEP 4 (resolver): same address; run it twice - the second time the TTL counts down and
  `Query time` is ~0 ms (cache).
* STEP 5: `dig +trace` output walking `.` -> `test.` -> `netplay.test.`.

Other checks:

```bash
docker exec netplay-client-a dig +short www.netplay.test          # 172.30.0.11 (via Docker DNS -> resolver-a)
docker exec netplay-client-b dig +short www.netplay.test          # 172.30.0.12
docker exec netplay-client-a dig +short MX partner.test           # 10 mail.partner.test.
docker exec netplay-client-a curl -sI http://www.netplay.test/dash/manifest.mpd | grep -i x-served   # edge1
docker exec netplay-client-b curl -sI http://www.netplay.test/dash/manifest.mpd | grep -i x-served   # edge2
dig @127.0.0.1 -p 5353 www.netplay.test +short                    # from the host (install: sudo apt-get install -y dnsutils)
docker logs netplay-dns-root | tail                               # see the queries arriving at the root
```

### TTL experiment (short vs long TTL and failover speed)

```bash
bash scripts/dns_ttl_experiment.sh 5
bash scripts/dns_ttl_experiment.sh 60
```

Expected: lines `t=<s>s resolver says: <remaining-ttl> 172.30.0.11` with the remaining TTL
counting down, then the new address `172.30.0.13`. `RESULT: with TTL=5s, region A switched to
the new edge after <X>s` - theory says X is at most about the TTL (+1-2 s polling/reload).
Record X for TTL 5 and 60 in NOTES.md. Results in `results/dns_ttl_*.json`.
Lesson: short TTL = fast failover but more DNS queries; long TTL = fewer queries, slow failover.

---

## Stage 7 - Mail (SMTP, POP3, IMAP)

```bash
docker compose --profile mail up --build -d
docker logs netplay-mail-netplay | tail
python3 scripts/send_mail.py --from alice@netplay.test --to carol@partner.test --subject "first test" --verbose
python3 scripts/read_imap.py --user carol@partner.test
bash scripts/mail_demo.sh
```

Expected: `--verbose` prints the SMTP dialogue (`send: 'ehlo ...'`, `reply: b'250-mail.netplay.test'`,
`mail FROM:`, `rcpt TO:`, `data`, `250 2.0.0 Ok: queued as ...`). The mail-netplay log shows
`relay=mail.partner.test[172.31.0.26]:25 ... status=sent` (the MX lookup worked).
`mail_demo.sh`: IMAP read #1 and #2 both list the 2 messages; POP3 lists and deletes them;
IMAP read #3 shows `INBOX has 0 message(s)`.

STARTTLS:

```bash
python3 scripts/send_mail.py --from alice@netplay.test --to bob@netplay.test --starttls --verbose
```

Expected: `STARTTLS: session is now encrypted` and the mail log line `Anonymous TLS connection established`.

Alert e-mail:

```bash
python3 scripts/alert_edge_down.py &          # watcher
bash scripts/kill_edge.sh edge2; sleep 10
bash scripts/revive_edge.sh edge2; sleep 8
kill %1
python3 scripts/read_imap.py --user alice@netplay.test
```

Expected: `ALERT SENT to alice@netplay.test: [NetPlay] edge2 is DOWN`, later `edge2 recovered`;
alice's inbox lists both; `results/alerts.log` has the lines.

### Capturing SMTP in Wireshark

```bash
bash scripts/capture.sh mail-netplay 20 "tcp port 25" &
python3 scripts/send_mail.py --from alice@netplay.test --to carol@partner.test --subject "plain capture"
python3 scripts/send_mail.py --from alice@netplay.test --to bob@netplay.test --subject "tls capture" --starttls
wait
```

In Wireshark: filter `smtp` -> right-click a packet -> Follow -> TCP Stream. Without STARTTLS you
can read everything: `EHLO`, `MAIL FROM`, `RCPT TO`, `DATA`, headers and body. The server-to-server
relay to partner.test (which also uses STARTTLS because `smtp_tls_security_level = may`) shows
`EHLO`, `STARTTLS`, `220 Ready to start TLS`, then only encrypted `TLS` records - the envelope and
body are no longer visible, only IPs/ports, timing and sizes.

---

## Stage 8 - Dashboard

```bash
docker compose --profile dashboard up --build -d
curl -s http://localhost:8080/api/status | head -c 400; echo
curl -s http://localhost:8080/api/cdn/stats
curl -s -X POST localhost:8080/api/chaos/loss -H 'Content-Type: application/json' -d '{"container":"edge3","percent":5}'
curl -s -X POST localhost:8080/api/chaos/clear -H 'Content-Type: application/json' -d '{"container":"edge3"}'
```

Expected: JSON lists of containers and edge stats; chaos calls return `"ok": true` with the
`tc` output. Open the UI (Codespaces Ports tab, port 8080) and use each tab; for DNS and
Mail tabs start those profiles too.

---

## Stage 9 - MPLS

Not implemented; read `mpls/README.md`. Dashboard "Backbone" tab is a placeholder.

---

## PDF

```bash
pip install reportlab
python3 scripts/make_pdf.py
ls -l docs/NetPlay_Explanation.pdf
```
