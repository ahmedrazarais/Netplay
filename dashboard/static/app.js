// =============================================================================
// NetPlay dashboard frontend. No framework: fetch() + Chart.js.
// =============================================================================

// ---- Small helpers -----------------------------------------------------------
const val = (id) => document.getElementById(id).value;
const enc = encodeURIComponent;
const show = (id, data) => {
  document.getElementById(id).textContent =
    typeof data === 'string' ? data : (data.stdout !== undefined
      ? `$ ${data.cmd}\n(exit ${data.returncode}, ${data.seconds}s)\n\n${data.stdout}${data.stderr ? '\n[stderr]\n' + data.stderr : ''}`
      : JSON.stringify(data, null, 2));
};

async function post(url, body, outId) {
  show(outId, 'running ' + url + ' ...');
  const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const data = await r.json();
  show(outId, data);
  return data;
}

async function get(url, outId) {
  show(outId, 'running ' + url + ' ...');
  const data = await (await fetch(url)).json();
  show(outId, data);
  return data;
}

// Start a background job and poll it every 2 s until it is done.
async function job(url, body, outId, onDone) {
  const start = await post(url, body, outId);
  if (!start.job_id) return;
  const t0 = Date.now();
  const timer = setInterval(async () => {
    const j = await (await fetch('/api/jobs/' + start.job_id)).json();
    if (j.status === 'done') {
      clearInterval(timer);
      show(outId, j.result);
      if (onDone) onDone(j.result);
    } else {
      show(outId, `job ${j.name} running... ${Math.round((Date.now() - t0) / 1000)} s`);
    }
  }, 2000);
}

// ---- Tabs --------------------------------------------------------------------
let activeTab = 'protocols';
document.querySelectorAll('#nav button').forEach((b) => {
  b.onclick = () => {
    document.querySelectorAll('#nav button').forEach((x) => x.classList.remove('active'));
    document.querySelectorAll('.tab').forEach((x) => x.classList.remove('active'));
    b.classList.add('active');
    activeTab = b.dataset.tab;
    document.getElementById(activeTab).classList.add('active');
    if (activeTab === 'cdn') loadCdn();
    if (activeTab === 'system') loadStatus();
  };
});

// Player link: same host, port 8000 (works locally; in Codespaces use the Ports tab).
document.getElementById('playerLink').href = `${location.protocol}//${location.hostname}:8000/`;

// Mail user dropdowns.
['mFrom', 'mTo', 'mUser'].forEach((id, i) => {
  const users = ['alice@netplay.test', 'bob@netplay.test', 'carol@partner.test', 'dave@partner.test'];
  const sel = document.getElementById(id);
  users.forEach((u) => { const o = document.createElement('option'); o.textContent = u; sel.appendChild(o); });
  if (id === 'mTo' || id === 'mUser') sel.value = 'carol@partner.test';
});

// ---- Charts ----------------------------------------------------------------------
const hitChart = new Chart(document.getElementById('hitChart'), {
  type: 'bar',
  data: { labels: [], datasets: [
    { label: 'Hit ratio %', data: [], backgroundColor: '#188038', yAxisID: 'y' },
    { label: 'Requests', data: [], backgroundColor: '#999', yAxisID: 'y2' } ] },
  options: { scales: { y: { min: 0, max: 100 }, y2: { position: 'right', grid: { drawOnChartArea: false } } } }
});

const latChart = new Chart(document.getElementById('latChart'), {
  type: 'line',
  data: { labels: [], datasets: [{ label: 'Latency ms', data: [], borderColor: '#b20710', tension: 0.2 }] },
  options: { animation: false }
});

const benchChart = new Chart(document.getElementById('benchChart'), {
  type: 'bar', data: { labels: [], datasets: [] },
  options: { scales: { y: { title: { display: true, text: 'ms' } }, x: { title: { display: true, text: 'packet loss %' } } } }
});

const floodChart = new Chart(document.getElementById('floodChart'), {
  type: 'bar', data: { labels: ['p50', 'p95', 'p99'], datasets: [{ label: 'Latency ms', data: [], backgroundColor: '#b20710' }] }
});

const rlChart = new Chart(document.getElementById('rlChart'), {
  type: 'bar', data: { labels: ['Successful req/s', 'Rejected (429) req/s', 'p95 latency ms'], datasets: [] }
});

// ---- CDN tab -------------------------------------------------------------------
async function loadCdn() {
  const s = await (await fetch('/api/cdn/stats')).json();
  hitChart.data.labels = s.edges.map((e) => e.edge + (e.error ? ' (down)' : ''));
  hitChart.data.datasets[0].data = s.edges.map((e) => (e.hit_ratio || 0) * 100);
  hitChart.data.datasets[1].data = s.edges.map((e) => e.total || 0);
  hitChart.update();

  const lb = await (await fetch('/api/lb/stats')).json();
  const t = document.getElementById('lbTable');
  t.innerHTML = '<tr><th>Server</th><th>Status</th><th>Check</th><th>Total sessions</th></tr>' +
    (lb.servers || []).map((s) =>
      `<tr><td>${s.server}</td><td class="${String(s.status).startsWith('UP') ? 'up' : 'down'}">${s.status}</td>` +
      `<td>${s.check || ''}</td><td>${s.sessions_total}</td></tr>`).join('') +
    (lb.error ? `<tr><td colspan=4>${lb.error}</td></tr>` : '');
}

async function edgeAction(action) {
  await post('/api/edge/' + action, { edge: val('edgeSel') }, 'cdnOut');
  setTimeout(loadCdn, 1000);
}

// Live latency probe every 2 s while the CDN tab is open.
setInterval(async () => {
  if (activeTab !== 'cdn') return;
  const p = await (await fetch('/api/probe')).json();
  latChart.data.labels.push(p.ok ? (p.lb_server || '?') : 'ERR');
  latChart.data.datasets[0].data.push(p.ms);
  if (latChart.data.labels.length > 60) { latChart.data.labels.shift(); latChart.data.datasets[0].data.shift(); }
  latChart.update();
}, 2000);
setInterval(() => { if (activeTab === 'cdn') loadCdn(); }, 5000);

// ---- Chaos -----------------------------------------------------------------------
function chaos(kind) {
  const c = val('chTarget');
  const bodies = {
    loss: { container: c, percent: Number(val('chLoss')) },
    delay: { container: c, ms: Number(val('chDelay')), jitter_ms: Number(val('chJitter')) },
    bandwidth: { container: c, kbit: Number(val('chBw')) },
    clear: { container: c },
    show: { container: c }
  };
  post('/api/chaos/' + kind, bodies[kind], 'cdnOut');
}

async function allEdges(kind) {
  let text = '';
  for (const e of ['edge1', 'edge2', 'edge3']) {
    const body = kind === 'bandwidth' ? { container: e, kbit: Number(val('sBw')) } : { container: e };
    const r = await (await fetch('/api/chaos/' + kind, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })).json();
    text += `${e}: exit ${r.returncode}\n${r.stdout}\n${r.stderr || ''}\n`;
  }
  show('streamOut', text);
}

// ---- Attack tab ------------------------------------------------------------------
function runFlood() {
  job('/api/flood', { url: val('fUrl'), concurrency: Number(val('fConc')), duration: Number(val('fDur')) }, 'attackOut',
    async () => {
      const f = await (await fetch('/api/flood/latest')).json();
      if (f.latency_ms) {
        floodChart.data.datasets[0].data = [f.latency_ms.p50, f.latency_ms.p95, f.latency_ms.p99];
        floodChart.update();
      }
    });
}

function runRlCompare() {
  job('/api/ratelimit/compare', {}, 'attackOut', async () => {
    const c = await (await fetch('/api/ratelimit/latest')).json();
    if (!c.before) return;
    const row = (f) => [f.ok_rps, f.rejected_rps, f.latency_ms.p95];
    rlChart.data.datasets = [
      { label: 'Rate limit OFF', data: row(c.before), backgroundColor: '#999' },
      { label: 'Rate limit ON', data: row(c.after), backgroundColor: '#b20710' }
    ];
    rlChart.update();
  });
}

// ---- Protocols tab ---------------------------------------------------------------
function runBench() {
  job('/api/bench/protocols', { runs: Number(val('bRuns')), losses: val('bLoss') }, 'benchOut', loadBench);
}

async function loadBench() {
  const b = await (await fetch('/api/bench/latest')).json();
  if (!b.summary) { show('benchOut', 'No benchmark result yet.'); return; }
  const losses = [...new Set(b.summary.map((s) => s.loss_percent))];
  const protos = [...new Set(b.summary.map((s) => s.protocol))];
  const colors = { 'HTTP/1.1': '#999', 'HTTP/2': '#2196f3', 'HTTP/3': '#b20710' };
  benchChart.data.labels = losses.map((l) => l + '%');
  benchChart.data.datasets = protos.map((p) => ({
    label: p, backgroundColor: colors[p] || '#444',
    data: losses.map((l) => { const s = b.summary.find((x) => x.protocol === p && x.loss_percent === l); return s ? s.mean_ms : null; })
  }));
  benchChart.update();
  show('benchOut', JSON.stringify({ generated: b.generated, http3_supported: b.http3_supported, notes: b.notes, summary: b.summary }, null, 2));
}

// ---- System tab ------------------------------------------------------------------
async function loadStatus() {
  const s = await (await fetch('/api/status')).json();
  document.getElementById('statusTable').innerHTML = '<tr><th>Container</th><th>State</th><th>Status</th></tr>' +
    s.containers.map((c) => `<tr><td>${c.name}</td><td class="${c.state === 'running' ? 'up' : 'down'}">${c.state}</td><td>${c.status}</td></tr>`).join('');
}

async function loadResults() {
  const r = await (await fetch('/api/results')).json();
  document.getElementById('resultsList').innerHTML = '<ul>' +
    r.files.map((f) => `<li><a href="/results/${enc(f.name)}" target="_blank">${f.name}</a> <small>(${f.size} bytes)</small></li>`).join('') + '</ul>';
}

loadBench();
