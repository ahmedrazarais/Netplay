# NetPlay Architecture

## Mermaid diagram

GitHub renders this automatically. Elsewhere, paste it into https://mermaid.live.

```mermaid
flowchart LR
    subgraph Clients
        U[Browser / curl on host]
        CA[client-a<br/>region A<br/>172.31.1.101]
        CB[client-b<br/>region B<br/>172.31.2.101]
    end

    subgraph DNS["DNS hierarchy (profile dns)"]
        RA[resolver-a<br/>Unbound<br/>172.31.0.21]
        RB[resolver-b<br/>Unbound<br/>172.31.0.22]
        ROOT[dns-root<br/>CoreDNS .<br/>172.31.0.10]
        TLD[dns-tld<br/>CoreDNS test.<br/>172.31.0.11]
        AUTH[dns-auth<br/>CoreDNS netplay.test<br/>partner.test<br/>172.31.0.12]
    end

    subgraph CDN["CDN (core)"]
        LB[HAProxy<br/>:8000 / stats :8404<br/>172.30.0.20]
        PL[player<br/>nginx + dash.js<br/>172.30.0.21]
        E1[edge1 nginx cache<br/>172.30.0.11]
        E2[edge2 nginx cache<br/>172.30.0.12]
        E3[edge3 nginx cache<br/>172.30.0.13]
        O[origin nginx<br/>172.30.0.10]
        VP[(media volume<br/>DASH files)]
        FF[video-prep<br/>FFmpeg one-shot]
    end

    subgraph WEB["HTTP lab (profile web)"]
        CADDY[Caddy h1/h2/h3<br/>:8443 tcp+udp<br/>172.30.0.30]
    end

    subgraph MAIL["Mail (profile mail)"]
        MN[mail-netplay<br/>Postfix+Dovecot<br/>172.31.0.25]
        MP[mail-partner<br/>Postfix+Dovecot<br/>172.31.0.26]
    end

    CH[chaos tools<br/>tc / curl / flood.py<br/>172.30.0.50]
    DB[dashboard FastAPI<br/>:8080<br/>docker.sock]

    CA --> RA
    CB --> RB
    RA --> ROOT
    RA --> TLD
    RA --> AUTH
    RB --> ROOT
    RB --> TLD
    RB --> AUTH
    CA -->|www = edge1| E1
    CB -->|www = edge2| E2

    U -->|HTTP :8000| LB
    LB -->|/| PL
    LB -->|/dash/ health-checked| E1
    LB --> E2
    LB --> E3
    E1 -->|MISS| O
    E2 -->|MISS| O
    E3 -->|MISS| O
    FF --> VP
    VP --> O

    CH -.->|netem loss / delay / tbf| E1
    CH -.-> CADDY
    CH -->|h1 / h2 / h3 benchmark| CADDY

    MN <-->|SMTP via MX lookup| MP
    MN --> RA
    DB -.->|runs scripts| CH
    DB -.->|reads stats| LB
    DB -.->|alert mail| MN
```

## ASCII diagram

```
                         +------------------------- profile "dns" ---------------------------+
                         |                                                                   |
  client-a (region A) ---+--> resolver-a (Unbound) --+--> dns-root  (.)          172.31.0.10 |
  172.31.1.101           |    172.31.0.21            +--> dns-tld   (test.)      172.31.0.11 |
                         |                           +--> dns-auth  (netplay.test,           |
  client-b (region B) ---+--> resolver-b (Unbound) --+               partner.test)172.31.0.12|
  172.31.2.101           |    172.31.0.22               geo view: A->edge1, B->edge2         |
                         +-------------------------------------------------------------------+

  Browser (host / Codespaces forwarded port)
        |
        | HTTP :8000                                   +----------------- core -------------+
        v                                              |                                    |
  +-------------+    /            +---------+          |   video-prep (FFmpeg, one-shot)    |
  |  HAProxy    |---------------->| player  |          |        |                           |
  | 172.30.0.20 |                 | nginx   |          |        v                           |
  | stats :8404 |                 +---------+          |   [ media volume: manifest.mpd,    |
  +-------------+                                      |     init-*.m4s, chunk-*.m4s ]      |
     | /dash/ (roundrobin|leastconn, health checks)    |        |                           |
     +--------------+---------------+                  |        v                           |
     v              v               v                  |   +----------+                     |
 +--------+     +--------+      +--------+   MISS      |   | origin   |  rate limit toggle  |
 | edge1  |     | edge2  |      | edge3  |------------>|   | nginx    |  (limit_req)        |
 | cache  |     | cache  |      | cache  |             |   |172.30.0.10                     |
 +--------+     +--------+      +--------+             |   +----------+                     |
     ^  X-Cache-Status HIT/MISS, X-Served-By            +------------------------------------+
     |
     |  tc netem (loss/delay) / tbf (bandwidth) applied from a throw-away tools container
  +-----------------+                 +------------------------- profile "web" -----+
  | chaos           |---- h1/h2/h3 -->| Caddy  https :8443 (TCP + UDP/QUIC)          |
  | 172.30.0.50     |                 | 100 images + index.html     172.30.0.30      |
  | curl, flood.py  |                 +----------------------------------------------+
  +-----------------+
                                      +------------------------- profile "mail" ----+
                                      | mail-netplay  Postfix+Dovecot  172.31.0.25   |
                                      |      |  SMTP relay after MX lookup           |
                                      |      v                                       |
                                      | mail-partner  Postfix+Dovecot  172.31.0.26   |
                                      +----------------------------------------------+

  dashboard (FastAPI :8080, profile "dashboard") -- docker.sock --> runs scripts/*.sh|*.py
```

## Networks

| Docker network | Subnet | Members |
|---|---|---|
| netplay_cdn | 172.30.0.0/24 | origin .10, edge1-3 .11-.13, haproxy .20, player .21, caddy .30, dashboard .40, chaos .50, client-a .101, client-b .102 |
| netplay_dns | 172.31.0.0/24 | dns-root .10, dns-tld .11, dns-auth .12, resolver-a .21, resolver-b .22, mail-netplay .25, mail-partner .26, dashboard .40, client-a .101, client-b .102 |
| netplay_region_a | 172.31.1.0/24 | resolver-a .53, client-a .101 |
| netplay_region_b | 172.31.2.0/24 | resolver-b .53, client-b .101 |

## One request journey

1. A viewer types `www.netplay.test`. Their resolver (resolver-a in region A) asks the root,
   which refers it to the `.test` TLD, which refers it to the authoritative server.
2. The authoritative server sees the query comes from region A's resolver and answers
   `www = 172.30.0.11` (edge1). Region B would get edge2. The resolver caches it for the TTL (30 s).
3. The browser connects with HTTP/1.1, HTTP/2 or HTTP/3 (over TLS in the Caddy lab; the CDN
   path uses plain HTTP inside Docker to keep it simple).
4. The edge looks up the segment URI in its cache: HIT = served from disk immediately;
   MISS = fetched from the origin, stored, then served (`X-Cache-Status`).
5. dash.js measures download speed and buffer level and picks 240p, 480p or 720p for the
   next segment (adaptive bitrate).
6. If an edge dies, HAProxy's health checks fail 3 times (~6 s), it marks the edge DOWN,
   and sends traffic to the others. `alert_edge_down.py` sees the DOWN state in HAProxy's
   stats and sends an alert e-mail via SMTP.
