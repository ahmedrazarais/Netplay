# NetPlay - a mini Netflix-style streaming lab in Docker

NetPlay answers one question: **what makes a streaming service fast and reliable, and what
happens to each layer when the network goes bad?** It is not one website. It is a *lab* of
separate containers - an origin server, three caching edges, a load balancer, a DNS
hierarchy, two mail domains, an HTTP/1.1-2-3 test server and chaos tools - plus one
dashboard that runs experiments and shows results. We build it, then **break it on purpose
and measure**.

* Teaching document: [EXPLAIN.md](EXPLAIN.md) (every stage, theory, what to break, interview questions)
* Exact test commands and expected output: [TESTING.md](TESTING.md)
* Interview preparation: [INTERVIEW.md](INTERVIEW.md)
* Your lab notebook (fill in): [NOTES.md](NOTES.md)
* Diagrams: [docs/architecture.md](docs/architecture.md)
* Everything as one PDF: `docs/NetPlay_Explanation.pdf` (build with `python3 scripts/make_pdf.py`)

---

## 1. Architecture

```
  client-a/b --> resolver-a/b (Unbound) --> root --> .test TLD --> netplay.test (CoreDNS, geo views)

  Browser --HTTP :8000--> HAProxy --+--> player (dash.js page)
                                    +--> edge1 / edge2 / edge3 (nginx cache) --MISS--> origin (nginx)
                                                                                         ^
                                                         video-prep (FFmpeg) --> [media volume]

  chaos (tc netem/tbf, curl, flood.py) --> any container      Caddy :8443 (HTTP/1.1, 2, 3)
  mail-netplay (Postfix+Dovecot) <--SMTP via MX--> mail-partner     dashboard :8080 (FastAPI)
```

Full Mermaid + ASCII diagrams, subnets and IPs: [docs/architecture.md](docs/architecture.md).

### One request journey

```
 user types www.netplay.test
   -> DNS: resolver walks root -> .test -> netplay.test; geo view answers edge1 (region A) or edge2 (region B)
   -> browser connects (HTTP/1.1 or 2 or 3; TLS in the Caddy lab)
   -> edge: segment in cache? HIT -> served immediately | MISS -> fetched from origin, stored, served
   -> dash.js measures bandwidth + buffer, picks 240p / 480p / 720p for the next 4-second segment
   -> edge dies? HAProxy health checks fail 3x (~6 s) -> traffic moves to other edges
                 -> alert_edge_down.py sees DOWN in HAProxy stats -> sends alert e-mail (SMTP)
```

## 2. Technology table

| Tool | Image | What it does in NetPlay |
|---|---|---|
| Docker + Compose | - | Runs every component as an isolated container on private networks |
| nginx | nginx:1.27.3-alpine | Origin server, 3 caching edges (proxy_cache), player page |
| njs (nginx JavaScript) | bundled with nginx | Tiny `/stats` endpoint (hit/miss counters) on each edge |
| FFmpeg | jrottenberg/ffmpeg:6.1-ubuntu | Generates a 30 s test video, encodes 3 qualities, packages MPEG-DASH |
| dash.js | CDN (v4.7.4) | Adaptive-bitrate video player in the browser |
| HAProxy | haproxy:3.0.5-alpine | Layer-7 load balancer, health checks, stats page |
| tc netem / tbf | tools image (alpine:3.21) | Packet loss, delay, bandwidth limits ("chaos") |
| aiohttp | tools image | `flood.py` HTTP load generator |
| Caddy | caddy:2.8.4-alpine | HTTPS server with HTTP/1.1, HTTP/2 and HTTP/3 (QUIC), internal CA |
| CoreDNS | coredns/coredns:1.11.3 | Root, TLD and authoritative DNS servers (zone files, geo "view") |
| Unbound | built on alpine:3.21 | Recursive resolvers that walk root -> TLD -> authoritative |
| Postfix | built on debian:bookworm-slim | SMTP server (sends/receives mail, MX lookups) |
| Dovecot | same image | POP3 + IMAP mailbox access, LMTP delivery |
| FastAPI + Chart.js | python:3.12-slim | Dashboard that runs the scripts and draws charts |
| tcpdump / Wireshark | tools image / your PC | Packet captures (.pcap) for analysis |
| reportlab | pip | Builds the explanation PDF |

## 3. Prerequisites

### GitHub Codespaces (recommended)

1. Push this repository to GitHub.
2. On the repo page: **Code -> Codespaces -> "..." -> New with options**, choose the
   **2-core / 8 GB** machine (default image is fine: it already has Docker, Docker Compose,
   Python 3, curl, git).
3. Wait for the terminal to open, then check: `docker version && docker compose version`.

### Optional: your own Linux / Mac / Windows machine

Install Docker Desktop (Windows/Mac) or Docker Engine + Compose plugin (Linux,
https://docs.docker.com/engine/install/). On Windows run everything inside **WSL2 Ubuntu**
(the scripts are bash). Make sure git does not convert line endings (see Troubleshooting).

## 4. Quick start (copy-paste)

```bash
# 1. Lab passwords (Compose reads .env automatically)
cp .env.example .env

# 2. Core lab: origin, 3 edges, HAProxy, player, video-prep, chaos tools
#    First run builds images and encodes the video (a few minutes).
docker compose up --build -d

# 3. Watch the video being created (container exits when done)
docker logs -f netplay-video-prep

# 4. Check it works
curl -sI http://localhost:8000/dash/manifest.mpd | grep -iE 'HTTP/|x-cache|x-served|x-lb'
bash scripts/test_all.sh
```

Open the player: Codespaces **Ports** tab -> port **8000** -> globe icon (open in browser).
Locally: http://localhost:8000

### Starting the other parts (profiles)

Core services have no profile, so they **always** start. Add profiles for the rest.
Start one profile at a time to save memory and Codespaces hours.

```bash
docker compose up --build -d                                  # core only
docker compose --profile dns up --build -d                    # core + DNS hierarchy + 2 clients
docker compose --profile mail up --build -d                   # core + mail (+ the DNS servers mail needs)
docker compose --profile web up --build -d                    # core + Caddy HTTP/1.1-2-3 lab
docker compose --profile dashboard up --build -d              # core + dashboard on :8080
docker compose --profile dns --profile mail --profile web --profile dashboard up --build -d   # everything
```

(`--profile core` is not needed: services without a profile are the core.)

## 5. Ports and URLs

| Host port | Service | URL / usage |
|---|---|---|
| 8000/tcp | HAProxy front door | http://localhost:8000 (player), http://localhost:8000/dash/manifest.mpd |
| 8404/tcp | HAProxy stats | http://localhost:8404/stats (CSV: `/stats;csv`) |
| 8090/tcp | origin (direct) | http://localhost:8090/dash/manifest.mpd |
| 8081/tcp | edge1 (direct) | http://localhost:8081/stats |
| 8082/tcp | edge2 (direct) | http://localhost:8082/stats |
| 8083/tcp | edge3 (direct) | http://localhost:8083/stats |
| 8443/tcp + 8443/udp | Caddy (profile web) | https://localhost:8443/ (self-signed CA -> browser warning) |
| 5353/udp+tcp | resolver-a (profile dns) | `dig @127.0.0.1 -p 5353 www.netplay.test` |
| 5354/udp+tcp | resolver-b (profile dns) | `dig @127.0.0.1 -p 5354 www.netplay.test` |
| 2525 / 1110 / 1143 | mail-netplay SMTP / POP3 / IMAP | `python3 scripts/send_mail.py ...` |
| 2526 / 1111 / 1144 | mail-partner SMTP / POP3 / IMAP | `python3 scripts/read_imap.py --user carol@partner.test` |
| 8080/tcp | dashboard (profile dashboard) | http://localhost:8080 |

**Codespaces:** ports are reached through the **Ports** tab (automatic port forwarding to a
private `https://<name>-<port>.app.github.dev` URL). Only **TCP/HTTP** is forwarded - DNS
over UDP, HTTP/3 (UDP) and raw SMTP/IMAP are used *from the Codespace terminal* (they work
there on `localhost`), not from your laptop's browser.

## 6. Running each stage's experiment (short version - details in TESTING.md)

| Stage | Experiment | Command |
|---|---|---|
| 1 CDN | MISS then HIT, timing with a "far" origin | `bash scripts/set_delay.sh origin 100 && bash scripts/cache_demo.sh` |
| 2 DASH | Quality drops instead of freezing | open player, then `for e in edge1 edge2 edge3; do bash scripts/set_bandwidth.sh $e 600kbit; done` |
| 3 LB | Kill an edge, measure failover | `python3 scripts/failover_measure.py --edge edge1` |
| 4 Chaos | Flood with / without rate limit | `bash scripts/ratelimit_compare.sh` |
| 5 HTTP | h1 vs h2 vs h3 under loss | `python3 scripts/benchmark_protocols.py --runs 3 --losses 0,1,3,5` |
| 6 DNS | Walk the hierarchy; TTL vs failover | `bash scripts/dns_trace.sh www.netplay.test a` / `bash scripts/dns_ttl_experiment.sh 5` |
| 7 Mail | POP3 deletes, IMAP keeps | `bash scripts/mail_demo.sh` |
| 7 Mail | Alert mail when an edge dies | `python3 scripts/alert_edge_down.py` + `bash scripts/kill_edge.sh edge2` |
| 8 Dashboard | All of the above with buttons | http://localhost:8080 |
| any | Packet capture for Wireshark | `bash scripts/capture.sh edge1 15 "tcp port 80"` |

All measured numbers are written to `results/` (CSV / JSON / PNG / PCAP).

## 7. Stop and clean up

```bash
# Include every profile so profile services are stopped/removed too.
ALL="--profile dns --profile mail --profile web --profile dashboard"
docker compose $ALL stop                 # stop everything, keep data
docker compose $ALL down                 # remove containers + networks
docker compose $ALL down -v              # ALSO delete volumes (video, certs) -> next start re-encodes
docker image prune -f                    # remove dangling images
```

## 8. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `port is already allocated` | Another program uses that host port. Find it: `sudo ss -ltnp | grep 8000`. Stop it or change the left side of the port in `docker-compose.yml` (e.g. `"18000:8000"`). |
| `$'\r': command not found` or `bad interpreter` | Windows line endings (CRLF) in a `.sh` file. `.gitattributes` forces LF; to fix an existing checkout: `sed -i 's/\r$//' scripts/*.sh video-prep/*.sh mail/*.sh` |
| HTTP/3 does not work from your laptop's browser in Codespaces | Codespaces forwards TCP only. HTTP/3 is UDP. Run the benchmark inside Docker (`benchmark_protocols.py` does), or run the lab on a local Docker install for Chrome testing. |
| A container is "Exited (137)" / `OOMKilled` | Out of memory (mem_limit or Codespace RAM). Start fewer profiles; check with `docker stats --no-stream`; raise that service's `mem_limit`. |
| `RTNETLINK answers: Operation not permitted` | `tc` needs the NET_ADMIN capability. The scripts add `--cap-add NET_ADMIN`; if you run tc by hand, do the same. |
| `Error: Specified qdisc kind is unknown` (netem) | The host kernel lacks `sch_netem`. Run `sudo modprobe sch_netem` (local Linux). If impossible in your environment, note it in NOTES.md. |
| origin never starts | It waits for `video-prep` to exit with code 0. Check `docker logs netplay-video-prep`. |
| `image netplay/tools:1.0 not found` | Run `docker compose build chaos` (or `docker compose up --build`). |
| Player loads but no video | Check `curl -I localhost:8000/dash/manifest.mpd`; the player needs internet access to load dash.js/Chart.js from their CDNs. |
| DNS answers SERVFAIL | `docker logs netplay-resolver-a` and `docker logs netplay-dns-auth`. Zone file syntax errors appear in the CoreDNS log. |
| Mail not delivered between domains | `docker logs netplay-mail-netplay` (look for `status=deferred`); check `dig @127.0.0.1 -p 5353 partner.test MX`. |
| Permission denied deleting files in `results/` | Files written by containers are owned by root: `sudo rm results/<file>`. |
| Dashboard buttons fail with docker errors | The dashboard needs `/var/run/docker.sock`; in Codespaces this works with the default Docker setup. Check `docker logs netplay-dashboard`. |

## 9. Codespaces tips (save free hours)

* **Stop the codespace when not using it**: github.com/codespaces -> "..." -> Stop codespace.
  Idle codespaces stop after 30 min by default, but stopping manually saves hours.
* **Start one profile at a time** (core + the one you are studying).
* **Delete codespaces you no longer need** (storage is billed too); your work is safe once pushed.
* Commit and push `NOTES.md` regularly. `results/` is git-ignored; keep a result file with
  `git add -f results/<file>`.
* Download `.pcap` files: Explorer -> right-click -> Download, then open in Wireshark at home.
* Build images once; later starts are fast (`docker compose up -d` without `--build`).

## 10. Design decisions

These choices were made without asking, to keep the lab small and working:

1. **Core = services without a profile.** `docker compose up --build` therefore starts the core
   lab directly, and `--profile X` adds X on top. A `core` profile name would have made the
   plain command start nothing.
2. **Static IPs everywhere.** Edges, HAProxy and DNS zone files point at fixed IPs, so nothing
   depends on start order or on Docker DNS, and DNS answers can return real container IPs.
3. **Recursive resolver = Unbound, not CoreDNS.** CoreDNS can only *forward*; it has no built-in
   iterative recursion. Root, TLD and authoritative servers are CoreDNS as requested; the two
   resolvers are Unbound with root hints pointing at our private root.
4. **Geo DNS = two regional resolvers + CoreDNS `view` plugin.** The authoritative server sees the
   *resolver's* IP, not the viewer's (exactly the real-world problem). So each region has its own
   resolver (like an ISP resolver per city) and the authoritative server picks the zone file by
   that source IP. EDNS Client Subnet would be the real-world refinement (not implemented).
5. **Caddy listens on 8443, not 443.** Container port = host port, so the automatic `Alt-Svc:
   h3=":8443"` header is correct both inside Docker and from the host; no root port needed.
   TCP 8443 and UDP 8443 are both published.
6. **Chaos via `docker run --network container:<target>`.** nginx/caddy/haproxy images have no
   `tc`. A throw-away tools container joins the target's network namespace with NET_ADMIN and
   sets the qdisc there. Rules apply to the target's **egress** (outgoing) traffic.
7. **Benchmark from inside Docker with curl `--parallel`.** HTTP/1.1 uses 6 connections (browser
   limit), HTTP/2 and HTTP/3 multiplex 101 requests on one connection. HTTP/3 is measured only
   if the tools image's curl supports it (checked at runtime, never faked).
8. **30-second video, 4-second segments, 3 renditions (400k / 1000k / 2500k), preset veryfast.**
   video-prep skips encoding if the manifest already exists (`FORCE_VIDEO=1` to redo).
9. **Edge `/stats` via njs** (built into the nginx image) reading a second access log - no extra
   exporter container. Counters reset with `scripts/reset_edge_stats.sh`.
10. **Cache key = `$uri`.** Query strings are ignored so all viewers share entries.
11. **Rate limiting lives on the origin** (5 r/s per IP, burst 10, HTTP 429) and is switched by
    rewriting an included file + `nginx -s reload` (zero downtime).
12. **Mail: one custom image** (Debian + Postfix + Dovecot) for both domains; virtual users from
    `.env`; Postfix -> Dovecot via LMTP; Maildir storage; STARTTLS offered with a self-signed
    certificate; private networks may relay without login (**lab only**).
13. **Mail profile includes the DNS servers** (they carry two profiles) because Postfix needs MX
    records to deliver between domains.
14. **Dashboard runs the existing scripts** (no duplicated logic) with allow-listed inputs; long
    experiments run as background jobs.
15. **MPLS is documentation only** (`mpls/README.md`) - it needs kernel modules a Codespace does not allow.

## 11. Security note (Docker socket)

The dashboard mounts `/var/run/docker.sock`. **Anyone who can reach the dashboard can control
Docker, which is equivalent to root on the host.** This is acceptable only in a private lab.
Mitigations used: no authentication-free public exposure (Codespaces ports are private by
default - keep them private), input allow-lists, commands run without a shell. Never deploy
this dashboard on a public server. Other lab-only shortcuts: plain-text mail passwords,
open relay for private IPs, self-signed certificates.

## 12. Resume bullets (replace X/Y/Z with YOUR measured numbers from results/)

* Built **NetPlay**, a containerised streaming lab (20 Docker services: nginx CDN with 3 caching
  edges, HAProxy, FFmpeg/MPEG-DASH, CoreDNS + Unbound DNS hierarchy, Postfix/Dovecot, Caddy HTTP/3,
  FastAPI dashboard) to study performance and failure behaviour of each network layer.
* Designed an nginx edge cache (cache lock, stale-on-error, LRU limits) that served **X %** of
  segment requests from cache and cut median segment latency from **Y ms** (origin, 100 ms RTT) to **Z ms**.
* Measured load-balancer failover with automated chaos tests: an edge failure was detected in
  **X s** with **Y** failed requests out of **Z**; e-mail alerts via SMTP on every DOWN event.
* Benchmarked HTTP/1.1, HTTP/2 and HTTP/3 page loads under 0-5 % packet loss using tc netem;
  at 5 % loss HTTP/2 took **X ms** vs HTTP/1.1 **Y ms** (and HTTP/3 **Z ms** if measured).
* Showed origin rate limiting (nginx limit_req) reducing accepted flood traffic from **X** to **Y**
  req/s while legitimate cached traffic kept playing; quantified DNS TTL impact on failover
  (TTL 5 s -> switch after **X s**, TTL 60 s -> **Y s**).

## 13. Honesty notes

* `flood.py` on one machine is a **small demo**, not a distributed DDoS. Real attacks come from
  thousands of sources; defending them needs upstream filtering/anycast/scrubbing, not one nginx.
* NetPlay is a **simplified model** of a real streaming service. Netflix uses its own CDN (Open
  Connect appliances inside ISPs), steering via its control plane rather than plain geo-DNS,
  per-title encoding, DRM, many more renditions and codecs, and global telemetry.
* Everything runs on one host: "latency" between containers is microseconds unless tc adds it.
* Numbers in the resume bullets are **placeholders**. Use only values your scripts measured.

## 14. Not verified yet - test these first

This project was written on a machine **without Docker**, so no container has actually run yet.
Static checks were done (Python syntax, YAML parse, bash syntax). Test in this order:

1. `docker compose up --build` - image tags pulled OK, video-prep encodes, origin starts.
2. **Edge `/stats` (njs)**: `curl localhost:8081/stats` returns JSON.
3. **`tc netem` in Codespaces**: `bash scripts/set_loss.sh edge3 10` (kernel module `sch_netem` must exist).
4. **HTTP/3 support in the tools image's curl**: `docker exec netplay-chaos curl -V | grep -o HTTP3`.
   If missing, HTTP/3 rows are marked unsupported - use the Chrome DevTools method (TESTING.md).
5. **CoreDNS `view` plugin + Unbound walk**: `bash scripts/dns_trace.sh www.netplay.test a` and `b`.
6. **Mail delivery between domains** (Postfix MX lookup through Docker's DNS forwarding to Unbound):
   `bash scripts/mail_demo.sh`.
7. Dashboard buttons (Docker socket access, scripts inside the container).
8. HTTPS via Codespaces port forwarding to Caddy (port 8443 must be set to HTTPS in the Ports tab).
