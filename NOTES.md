# NetPlay - Lab notebook (fill this in yourself)

Write down what really happened. These notes become your interview stories
("hardest bug", "what I measured"). Paste exact error messages and commands.
Copy numbers ONLY from files in `results/`.

Environment: (e.g. GitHub Codespaces 2-core/8 GB, Docker version ..., date ...)

---

## Stage 0 - First start-up

* Command(s) run:
* What broke:
* Why (root cause):
* How I fixed it:
* Time spent:

## Stage 1 - CDN (origin + edges)

* MISS time with origin delay 100 ms: ______ ms   HIT time: ______ ms   (results/... )
* Edge hit ratio after playing the video for 2 minutes: edge1 ___ edge2 ___ edge3 ___
* Cache lock test: origin requests for 20 parallel clients: ______
* What broke:
* Why:
* How I fixed it:

## Stage 2 - DASH streaming

* Qualities seen in the player at normal speed:
* Bandwidth limit used: ______ -> quality dropped to ______ after ______ s
* Stalls (yes/no, how long):
* What broke / why / fix:

## Stage 3 - Load balancer

* failover_measure.py: marked DOWN after ______ s, UP after ______ s,
  failed requests ______ / ______, max latency ______ ms   (results/failover_....json)
* roundrobin vs leastconn observation:
* What broke / why / fix:

## Stage 4 - Chaos and attacks

* Loss set ___ %, ping measured ___ %
* Flood without rate limit: ______ req/s, p95 ______ ms
* Flood with rate limit: ok ______ req/s, rejected ______ req/s, p95 ______ ms
* What broke / why / fix:

## Stage 5 - HTTP/1.1 vs 2 vs 3

* Client curl supports HTTP/3? (yes/no):
* Mean page load (ms):

| loss | HTTP/1.1 | HTTP/2 | HTTP/3 |
|---|---|---|---|
| 0 % | | | |
| 1 % | | | |
| 3 % | | | |
| 5 % | | | |

* Chrome DevTools result (if done):
* What broke / why / fix:

## Stage 6 - DNS

* Region A got: ______   Region B got: ______
* TTL 5 s -> switched after ______ s;  TTL 60 s -> switched after ______ s
* What broke / why / fix:

## Stage 7 - Mail

* Cross-domain delivery time (send -> visible in IMAP): ______ s
* POP3 vs IMAP observation:
* What I could read in Wireshark without / with STARTTLS:
* What broke / why / fix:

## Stage 8 - Dashboard

* What broke / why / fix:

## Hardest bug of the project (interview story)

* Symptom:
* How I investigated (commands, logs):
* Root cause:
* Fix:
* What I learned:

## What I would change next
