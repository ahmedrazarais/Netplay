# Stage 9 - MPLS (theory only, NOT implemented in this build)

This low-resource build (GitHub Codespaces, 2 cores / 8 GB) does **not** run an MPLS lab.
There are no MPLS containers. This page explains what MPLS would add and how a lab could
be built later, so you can still discuss it in interviews.

## Where MPLS fits in the NetPlay story

Everything in NetPlay happens at the "edge" of the Internet: DNS, CDN caches, load balancing,
HTTP. Between a CDN's data centres, and inside the ISPs that carry the video to viewers,
traffic crosses a **backbone**. Large backbones often use MPLS so operators can control
*which path* traffic takes, not only *where* it ends up.

## What MPLS is

**MPLS (Multiprotocol Label Switching)** forwards packets using a short fixed-length
**label** instead of looking up the destination IP address at every router.

* The first router of the MPLS network (the **ingress LER**, Label Edge Router) classifies the
  packet into a **FEC** (Forwarding Equivalence Class, e.g. "all traffic to prefix X" or
  "all video traffic for customer Y") and **pushes** a label onto it.
* Core routers (**LSRs**, Label Switching Routers) look only at the label: they **swap** it
  for a new label and send the packet out of the interface given in their label table (LFIB).
* The last router (the **egress LER**), or the one before it (penultimate hop popping),
  **pops** the label and the packet continues as normal IP.
* The path that labelled packets follow is an **LSP** (Label Switched Path).

The label sits in a 32-bit "shim" header between the layer 2 and layer 3 headers:
20-bit label, 3-bit traffic class (QoS), 1-bit bottom-of-stack, 8-bit TTL.
Labels can be **stacked** (outer label = transport path, inner label = VPN).

## How routers agree on labels

* **LDP** (Label Distribution Protocol): each router assigns a local label to each IGP prefix
  (learned from OSPF/IS-IS) and tells its neighbours. Result: LSPs that follow the IGP's
  shortest paths automatically.
* **RSVP-TE**: reserves bandwidth along an explicitly chosen path; used for traffic engineering.
* **Segment Routing (SR-MPLS)**: the modern alternative; labels are advertised inside the IGP
  itself, no LDP/RSVP needed, the ingress router puts a stack of "segments" (labels) that
  describe the path.

## Why operators use MPLS

1. **Traffic engineering**: send video traffic over a longer but empty path instead of the
   congested shortest path (the IGP alone always picks the shortest).
2. **Fast reroute**: pre-computed backup LSPs switch in about 50 ms when a link fails.
3. **MPLS L3VPN (RFC 4364)**: many customers with overlapping private IP ranges share one
   backbone; the inner VPN label plus VRFs (separate routing tables) keep them apart.
   BGP carries VPN routes between PE (provider edge) routers.
4. **L2VPN / VPLS / EVPN**: stretch Ethernet across the backbone.
5. **QoS**: the traffic class bits let the core prioritise e.g. live video over bulk backup.

## How a lab would be built later (not done here)

Tools: **Containerlab** (starts router containers and wires them with virtual links) and
**FRRouting** (open-source router: OSPF, LDP, BGP, MPLS on the Linux kernel).

Sketch of a 4-router topology:

```
  CE-A --- PE1 ---- P1 ---- PE2 --- CE-B
              \            /
               ----- P2 ---
```

1. Host kernel needs the MPLS modules: `modprobe mpls_router mpls_iptunnel`, and
   `sysctl net.mpls.platform_labels=100000`, `net.mpls.conf.<if>.input=1` per interface.
   (This is the main reason it is not part of the Codespaces build: you usually cannot load
   kernel modules there.)
2. Containerlab topology file with `kind: linux`, image `frrouting/frr`, links between nodes.
3. FRR config on each router: OSPF for reachability, `mpls ldp` with `router-id`,
   `discovery transport-address`, and the interfaces to enable LDP on.
4. Verify: `show mpls ldp neighbor`, `show mpls table`, `ip -M route` on Linux,
   `traceroute` showing labels, and Wireshark showing the MPLS shim header.
5. Experiments: shut a P1 link and measure reconvergence; add an L3VPN between PE1 and PE2
   with overlapping customer subnets (BGP VPNv4 + VRFs).

Estimated resources: about 4-6 FRR containers at ~50-100 MB each - feasible on a laptop with
Docker and root access, but it needs kernel MPLS support on the host.

## Interview-ready summary

"MPLS forwards on labels instead of IP lookups. The ingress router pushes a label, core
routers swap it, the egress pops it. LDP distributes labels along IGP paths; RSVP-TE or
Segment Routing let operators steer traffic onto chosen paths. ISPs use it for traffic
engineering, fast reroute and VPNs. In NetPlay I documented it but did not implement it,
because it needs kernel MPLS modules that a Codespace does not allow; the plan is
Containerlab + FRRouting."
