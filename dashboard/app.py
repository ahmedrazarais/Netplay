"""
NetPlay dashboard backend (FastAPI).

Design: the dashboard does NOT re-implement experiments. Every button calls an
endpoint that runs one of the existing scripts in /netplay/scripts (the repo is
mounted at /netplay) and returns its output as JSON. Long experiments run as
background "jobs" that the page polls.

Security: this container has the Docker socket mounted, which is equivalent to
root on the host. Inputs are therefore validated against allow-lists and
scripts are run with argument lists (never through a shell string).
"""
import csv
import io
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

# ---- Paths and addresses (set in docker-compose.yml) ------------------------
ROOT = Path(os.environ.get("NETPLAY_ROOT", "/netplay"))
SCRIPTS = ROOT / "scripts"
RESULTS = ROOT / "results"
LB_URL = os.environ.get("LB_URL", "http://haproxy:8000")
HAPROXY_STATS_URL = os.environ.get("HAPROXY_STATS_URL", "http://haproxy:8404/stats;csv")

# Allow-lists: the only values a browser may pass to the scripts.
EDGES = ["edge1", "edge2", "edge3"]
CHAOS_TARGETS = {"edge1", "edge2", "edge3", "origin", "caddy", "haproxy", "player"}
REGIONS = {"a", "b"}
MAIL_USERS = {"alice@netplay.test", "bob@netplay.test", "carol@partner.test", "dave@partner.test"}

RESULTS.mkdir(parents=True, exist_ok=True)
app = FastAPI(title="NetPlay dashboard")


# ---- Helpers -----------------------------------------------------------------
def run(cmd: list, timeout: int = 120, env_extra: Optional[dict] = None) -> dict:
    """Run a command (list form, no shell) and return its output as a dict."""
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    started = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=str(ROOT), env=env)
        rc, out, err = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        rc, out, err = -1, (e.stdout or "") if isinstance(e.stdout, str) else "", f"timeout after {timeout}s"
    return {
        "cmd": " ".join(str(c) for c in cmd),
        "returncode": rc,
        "ok": rc == 0,
        "seconds": round(time.time() - started, 2),
        # Keep the response small.
        "stdout": out[-20000:],
        "stderr": err[-5000:],
    }


def bash(script: str, *args, timeout: int = 120) -> dict:
    return run(["bash", str(SCRIPTS / script), *[str(a) for a in args]], timeout=timeout)


def py(script: str, *args, timeout: int = 120) -> dict:
    return run(["python3", str(SCRIPTS / script), *[str(a) for a in args]], timeout=timeout)


def http_get(url: str, timeout: float = 3.0, method: str = "GET"):
    """Small HTTP helper: returns (status, headers dict, body bytes, ms)."""
    req = urllib.request.Request(url, method=method, headers={"Cache-Control": "no-cache"})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
            return r.status, dict(r.headers), body, (time.perf_counter() - t0) * 1000
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), b"", (time.perf_counter() - t0) * 1000


# ---- Background jobs (long experiments) --------------------------------------
JOBS: dict = {}


def start_job(name: str, cmd: list, timeout: int) -> dict:
    job_id = uuid.uuid4().hex[:8]
    JOBS[job_id] = {"id": job_id, "name": name, "status": "running", "started": time.time(), "result": None}

    def worker():
        JOBS[job_id]["result"] = run(cmd, timeout=timeout)
        JOBS[job_id]["status"] = "done"

    threading.Thread(target=worker, daemon=True).start()
    return {"job_id": job_id, "status": "running"}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(404, "unknown job")
    return JOBS[job_id]


# ---- Request bodies (pydantic validates types and ranges) -------------------
class LossReq(BaseModel):
    container: str
    percent: float = Field(ge=0, le=100)


class DelayReq(BaseModel):
    container: str
    ms: int = Field(ge=0, le=5000)
    jitter_ms: int = Field(default=0, ge=0, le=2000)


class BandwidthReq(BaseModel):
    container: str
    kbit: int = Field(ge=8, le=1_000_000)


class TargetReq(BaseModel):
    container: str


class EdgeReq(BaseModel):
    edge: str


class FloodReq(BaseModel):
    url: str = "http://haproxy:8000/dash/manifest.mpd"
    concurrency: int = Field(default=50, ge=1, le=500)
    duration: int = Field(default=10, ge=1, le=120)


class RateLimitReq(BaseModel):
    state: str  # "on" or "off"


class DnsReq(BaseModel):
    name: str = "www.netplay.test"
    region: str = "a"


class MailSendReq(BaseModel):
    sender: str = "alice@netplay.test"
    to: str = "carol@partner.test"
    subject: str = "Hello from the NetPlay dashboard"
    body: str = "This message was sent with SMTP."


class BenchReq(BaseModel):
    runs: int = Field(default=3, ge=1, le=10)
    losses: str = "0,1,3,5"


def check_target(name: str) -> str:
    if name not in CHAOS_TARGETS:
        raise HTTPException(400, f"container must be one of {sorted(CHAOS_TARGETS)}")
    return name


# ---- Status --------------------------------------------------------------------
@app.get("/api/status")
def status():
    """All netplay-* containers and their state."""
    r = run(["docker", "ps", "-a", "--filter", "name=netplay-", "--format", "{{json .}}"], timeout=20)
    containers = []
    for line in r["stdout"].splitlines():
        try:
            c = json.loads(line)
            containers.append({"name": c.get("Names"), "state": c.get("State"), "status": c.get("Status")})
        except json.JSONDecodeError:
            pass
    return {"containers": sorted(containers, key=lambda c: c["name"] or ""), "error": r["stderr"] if not r["ok"] else ""}


# ---- Chaos (tc netem / tbf) --------------------------------------------------
@app.post("/api/chaos/loss")
def chaos_loss(req: LossReq):
    return bash("set_loss.sh", check_target(req.container), req.percent)


@app.post("/api/chaos/delay")
def chaos_delay(req: DelayReq):
    return bash("set_delay.sh", check_target(req.container), req.ms, req.jitter_ms)


@app.post("/api/chaos/bandwidth")
def chaos_bandwidth(req: BandwidthReq):
    return bash("set_bandwidth.sh", check_target(req.container), f"{req.kbit}kbit")


@app.post("/api/chaos/clear")
def chaos_clear(req: TargetReq):
    return bash("clear_netem.sh", check_target(req.container))


@app.post("/api/chaos/show")
def chaos_show(req: TargetReq):
    return bash("show_netem.sh", check_target(req.container))


# ---- CDN / load balancer -----------------------------------------------------
@app.post("/api/edge/kill")
def edge_kill(req: EdgeReq):
    if req.edge not in EDGES:
        raise HTTPException(400, "unknown edge")
    return bash("kill_edge.sh", req.edge)


@app.post("/api/edge/revive")
def edge_revive(req: EdgeReq):
    if req.edge not in EDGES:
        raise HTTPException(400, "unknown edge")
    return bash("revive_edge.sh", req.edge)


@app.get("/api/cdn/stats")
def cdn_stats():
    """Hit/miss counters from each edge's /stats endpoint."""
    out = []
    for e in EDGES:
        try:
            code, _, body, _ = http_get(f"http://{e}/stats", timeout=2)
            out.append(json.loads(body) if code == 200 else {"edge": e, "error": f"HTTP {code}"})
        except Exception as ex:  # edge stopped, etc.
            out.append({"edge": e, "error": str(ex)})
    return {"edges": out}


@app.post("/api/cdn/reset")
def cdn_reset():
    return bash("reset_edge_stats.sh")


@app.post("/api/cdn/warm")
def cdn_warm():
    """Request every DASH file once through the LB (fills caches)."""
    return bash("cache_demo.sh", timeout=120)


@app.get("/api/lb/stats")
def lb_stats():
    """HAProxy CSV stats -> list of servers with status and counters."""
    try:
        code, _, body, _ = http_get(HAPROXY_STATS_URL, timeout=2)
    except Exception as ex:
        return {"error": str(ex), "servers": []}
    text = body.decode("utf-8", "replace").lstrip("# ")
    rows = list(csv.DictReader(io.StringIO(text)))
    servers = [
        {"backend": r["pxname"], "server": r["svname"], "status": r["status"],
         "sessions_total": r.get("stot"), "current_sessions": r.get("scur"),
         "bytes_out": r.get("bout"), "check": r.get("check_status")}
        for r in rows if r.get("pxname") == "be_edges"
    ]
    return {"servers": servers}


@app.get("/api/probe")
def probe():
    """One request through the LB: latency + which edge + cache status."""
    try:
        code, h, _, ms = http_get(f"{LB_URL}/dash/manifest.mpd", timeout=5)
        return {"ok": code == 200, "status": code, "ms": round(ms, 1),
                "lb_server": h.get("X-LB-Server"), "edge": h.get("X-Served-By"),
                "cache": h.get("X-Cache-Status"), "t": time.time()}
    except Exception as ex:
        return {"ok": False, "status": 0, "ms": None, "error": str(ex), "t": time.time()}


@app.post("/api/lb/failover-test")
def failover_test():
    return start_job("failover", ["python3", str(SCRIPTS / "failover_measure.py"), "--edge", "edge1"], timeout=180)


# ---- Attack demos --------------------------------------------------------------
@app.post("/api/flood")
def flood(req: FloodReq):
    if not (req.url.startswith("http://") or req.url.startswith("https://")):
        raise HTTPException(400, "url must start with http:// or https://")
    out_file = str(RESULTS / "flood_dashboard_latest.json")
    cmd = ["python3", str(SCRIPTS / "flood.py"), "--url", req.url, "--concurrency", str(req.concurrency),
           "--duration", str(req.duration), "--name", "dashboard", "--out-file", out_file]
    return start_job("flood", cmd, timeout=req.duration + 60)


@app.get("/api/flood/latest")
def flood_latest():
    p = RESULTS / "flood_dashboard_latest.json"
    return json.loads(p.read_text()) if p.exists() else {}


@app.post("/api/ratelimit")
def ratelimit(req: RateLimitReq):
    if req.state not in ("on", "off", "status"):
        raise HTTPException(400, "state must be on/off/status")
    return bash("toggle_ratelimit.sh", req.state)


@app.post("/api/ratelimit/compare")
def ratelimit_compare():
    return start_job("ratelimit_compare", ["bash", str(SCRIPTS / "ratelimit_compare.sh")], timeout=180)


@app.get("/api/ratelimit/latest")
def ratelimit_latest():
    p = RESULTS / "ratelimit_compare_latest.json"
    return json.loads(p.read_text()) if p.exists() else {}


# ---- DNS -----------------------------------------------------------------------
@app.post("/api/dns/trace")
def dns_trace(req: DnsReq):
    allowed = all(c.isalnum() or c in ".-" for c in req.name)
    if not allowed or req.region not in REGIONS:
        raise HTTPException(400, "bad name or region")
    return bash("dns_trace.sh", req.name, req.region, timeout=60)


# ---- Mail ------------------------------------------------------------------------
@app.post("/api/mail/send")
def mail_send(req: MailSendReq):
    if req.sender not in MAIL_USERS or req.to not in MAIL_USERS:
        raise HTTPException(400, f"sender/to must be one of {sorted(MAIL_USERS)}")
    return py("send_mail.py", "--from", req.sender, "--to", req.to, "--subject", req.subject, "--body", req.body)


@app.get("/api/mail/read")
def mail_read(user: str, proto: str = "imap", keep: bool = False):
    if user not in MAIL_USERS or proto not in ("imap", "pop3"):
        raise HTTPException(400, "bad user or proto")
    if proto == "imap":
        return py("read_imap.py", "--user", user)
    args = ["--user", user] + (["--keep"] if keep else [])
    return py("read_pop3.py", *args)


@app.post("/api/mail/alert-check")
def alert_check():
    return py("alert_edge_down.py", "--once")


# ---- Protocol benchmark --------------------------------------------------------
@app.post("/api/bench/protocols")
def bench(req: BenchReq):
    losses = [x.strip() for x in req.losses.split(",") if x.strip()]
    if not all(x.replace(".", "", 1).isdigit() and float(x) <= 30 for x in losses):
        raise HTTPException(400, "losses must be numbers <= 30, comma separated")
    cmd = ["python3", str(SCRIPTS / "benchmark_protocols.py"), "--runs", str(req.runs), "--losses", ",".join(losses)]
    return start_job("benchmark", cmd, timeout=1800)


@app.get("/api/bench/latest")
def bench_latest():
    p = RESULTS / "protocol_benchmark_latest.json"
    return json.loads(p.read_text()) if p.exists() else {}


# ---- Full test suite -----------------------------------------------------------
@app.post("/api/tests/run")
def tests_run():
    return start_job("test_all", ["bash", str(SCRIPTS / "test_all.sh")], timeout=600)


# ---- Results files -------------------------------------------------------------
@app.get("/api/results")
def results_list():
    files = [
        {"name": p.name, "size": p.stat().st_size, "modified": p.stat().st_mtime}
        for p in sorted(RESULTS.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)
        if p.is_file() and not p.name.startswith(".")
    ]
    return {"files": files[:200]}


# Raw result files (csv/json/png/pcap) are downloadable at /results/<name>.
app.mount("/results", StaticFiles(directory=str(RESULTS), check_dir=False), name="results")

# The single-page frontend.
STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")
