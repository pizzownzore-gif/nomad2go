#!/usr/bin/env node
/*
 * N.O.M.A.D. 2 Go backend.
 *
 * A NOMAD-style service dashboard for Termux / proot-distro Debian.
 * No Docker, no systemd, no npm dependencies — services run as plain
 * processes managed through pidfiles.
 *
 * Binds 127.0.0.1:8080 by default (local-only). Started with
 * NOMAD_SHARED=1 (the app's "Start in shared mode"), it binds 0.0.0.0
 * so other devices on the network can use the services; control
 * actions (install/start/stop/share) stay local-only either way, and
 * each service has its own share toggle (notes default to unshared).
 */
'use strict';

const http = require('http');
const fs = require('fs');
const path = require('path');
const os = require('os');
const { spawn, execFile } = require('child_process');

const BASE_DIR = __dirname;
const SHARED = process.env.NOMAD_SHARED === '1';
const HOST = SHARED ? '0.0.0.0' : '127.0.0.1';
const PORT = parseInt(process.env.POCKET_PORT || '8080', 10);
const CATALOG_PATH = process.env.POCKET_CATALOG || path.join(BASE_DIR, 'catalog.json');
const INDEX_PATH = path.join(BASE_DIR, 'public', 'index.html');
const STATE_PATH = path.join(BASE_DIR, 'state.json');
const APPS_DIR = path.join(BASE_DIR, 'apps');
const DATA_DIR = path.join(BASE_DIR, 'data');
const LOGS_DIR = path.join(BASE_DIR, 'logs');
const RUN_DIR = path.join(BASE_DIR, 'run');

for (const dir of [APPS_DIR, DATA_DIR, LOGS_DIR, RUN_DIR]) {
  fs.mkdirSync(dir, { recursive: true });
}

// ---------------------------------------------------------------- catalog

let catalog = [];
try {
  const parsed = JSON.parse(fs.readFileSync(CATALOG_PATH, 'utf8'));
  catalog = Array.isArray(parsed) ? parsed : parsed.services || [];
} catch (err) {
  console.error(`N.O.M.A.D. 2 Go: cannot load catalog at ${CATALOG_PATH}: ${err.message}`);
  process.exit(1);
}
const servicesById = new Map(catalog.map((svc) => [svc.id, svc]));

// ---------------------------------------------------------------- state

let state = { services: {} };
try {
  const parsed = JSON.parse(fs.readFileSync(STATE_PATH, 'utf8'));
  if (parsed && typeof parsed === 'object' && parsed.services) state = parsed;
} catch (_) {
  /* first run: no state file yet */
}

function saveState() {
  const tmp = STATE_PATH + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(state, null, 2) + '\n');
  fs.renameSync(tmp, STATE_PATH);
}

function svcState(id) {
  if (!state.services[id]) {
    const svc = servicesById.get(id);
    state.services[id] = { installed: !!(svc && svc.preinstalled), installedAt: null, lastError: null, startedAt: null };
  }
  return state.services[id];
}

// ---------------------------------------------------------------- helpers

function appDir(id) { return path.join(APPS_DIR, id); }
function dataDir(id) { return path.join(DATA_DIR, id); }
function pidFile(id) { return path.join(RUN_DIR, id + '.pid'); }
function logFile(id) { return path.join(LOGS_DIR, id + '.log'); }
function installLogFile(id) { return path.join(LOGS_DIR, id + '-install.log'); }

function serviceShared(svc) {
  const st = svcState(svc.id);
  if (typeof st.share === 'boolean') return st.share;
  return svc.id !== 'flatnotes'; // notes have no auth: unshared unless opted in
}

function serviceHost(svc) {
  return SHARED && serviceShared(svc) ? '0.0.0.0' : '127.0.0.1';
}

function substitute(template, svc) {
  return String(template)
    .replaceAll('{appDir}', appDir(svc.id))
    .replaceAll('{dataDir}', dataDir(svc.id))
    .replaceAll('{port}', String(svc.port))
    .replaceAll('{host}', serviceHost(svc))
    .replaceAll('{baseDir}', BASE_DIR);
}

function lanAddresses() {
  const out = [];
  for (const ifaces of Object.values(os.networkInterfaces())) {
    for (const iface of ifaces || []) {
      if (iface.family === 'IPv4' && !iface.internal) out.push(iface.address);
    }
  }
  return out;
}

function pidAlive(pid) {
  if (!pid || !Number.isInteger(pid) || pid <= 0) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch (err) {
    return err.code === 'EPERM';
  }
}

/* Returns the live pid for a service, or null. Removes stale pidfiles. */
function runningPid(id) {
  let raw;
  try {
    raw = fs.readFileSync(pidFile(id), 'utf8').trim();
  } catch (_) {
    return null;
  }
  const pid = parseInt(raw, 10);
  if (pidAlive(pid)) return pid;
  try { fs.unlinkSync(pidFile(id)); } catch (_) { /* already gone */ }
  const st = svcState(id);
  if (st.startedAt) {
    st.startedAt = null;
    saveState();
  }
  return null;
}

function tailLines(file, count) {
  let fd;
  try {
    fd = fs.openSync(file, 'r');
  } catch (_) {
    return [];
  }
  try {
    const size = fs.fstatSync(fd).size;
    const readSize = Math.min(size, 256 * 1024);
    const buf = Buffer.alloc(readSize);
    fs.readSync(fd, buf, 0, readSize, size - readSize);
    let lines = buf.toString('utf8').split('\n');
    if (lines.length && lines[lines.length - 1] === '') lines.pop();
    if (readSize < size && lines.length) lines.shift(); // partial first line
    return lines.slice(-count);
  } finally {
    fs.closeSync(fd);
  }
}

function parseTail(url) {
  const raw = parseInt(url.searchParams.get('tail') || '100', 10);
  if (!Number.isFinite(raw)) return 100;
  return Math.min(Math.max(raw, 1), 1000);
}

// ------------------------------------------------------------- health/du

const healthCache = new Map(); // id -> { at, healthy }
const duCache = new Map();     // id -> { at, bytes }

function checkHealth(svc) {
  const cached = healthCache.get(svc.id);
  if (cached && Date.now() - cached.at < 2000) {
    return Promise.resolve(cached.healthy);
  }
  return new Promise((resolve) => {
    const req = http.get(
      { host: '127.0.0.1', port: svc.port, path: svc.healthPath || '/', timeout: 2000 },
      (res) => {
        res.resume();
        const healthy = res.statusCode < 500;
        healthCache.set(svc.id, { at: Date.now(), healthy });
        resolve(healthy);
      }
    );
    req.on('timeout', () => {
      req.destroy();
      healthCache.set(svc.id, { at: Date.now(), healthy: false });
      resolve(false);
    });
    req.on('error', () => {
      healthCache.set(svc.id, { at: Date.now(), healthy: false });
      resolve(false);
    });
  });
}

function dataBytes(id) {
  const cached = duCache.get(id);
  if (cached && Date.now() - cached.at < 30000) {
    return Promise.resolve(cached.bytes);
  }
  return new Promise((resolve) => {
    execFile('du', ['-sb', dataDir(id)], { timeout: 5000 }, (err, stdout) => {
      let bytes = 0;
      if (!err) {
        const parsed = parseInt(String(stdout).split(/\s+/)[0], 10);
        if (Number.isFinite(parsed)) bytes = parsed;
      }
      duCache.set(id, { at: Date.now(), bytes });
      resolve(bytes);
    });
  });
}

// ------------------------------------------------------------ install jobs

const installJobs = new Map(); // id -> { running, exitCode }

function startInstall(svc, option) {
  fs.mkdirSync(appDir(svc.id), { recursive: true });
  fs.mkdirSync(dataDir(svc.id), { recursive: true });
  const recipePath = path.join(BASE_DIR, svc.recipe);
  const logFd = fs.openSync(installLogFile(svc.id), 'a');
  fs.writeSync(logFd, `\n===== install ${svc.id} started ${new Date().toISOString()} =====\n`);
  if (option) fs.writeSync(logFd, `option: ${option.id} (${option.label})\n`);
  const child = spawn('bash', [recipePath], {
    cwd: BASE_DIR,
    env: {
      ...process.env,
      APP_DIR: appDir(svc.id),
      DATA_DIR: dataDir(svc.id),
      POCKET_HOME: BASE_DIR,
      ...(option && option.env ? option.env : {}),
    },
    stdio: ['ignore', logFd, logFd],
  });
  fs.closeSync(logFd);
  const job = { running: true, exitCode: null };
  installJobs.set(svc.id, job);
  child.on('error', (err) => {
    job.running = false;
    job.exitCode = -1;
    const st = svcState(svc.id);
    st.lastError = `install failed to start: ${err.message}`;
    saveState();
  });
  child.on('exit', (code) => {
    job.running = false;
    job.exitCode = code;
    const st = svcState(svc.id);
    if (code === 0) {
      st.installed = true;
      st.installedAt = new Date().toISOString();
      st.lastError = null;
      if (option) st.installOption = option.id;
    } else {
      st.lastError = `install exited with code ${code} — see install log`;
    }
    duCache.delete(svc.id);
    saveState();
  });
}

// ------------------------------------------------------------- model pull
// For services with pullOptions (Ollama): download a model through the
// service's own HTTP API so the user never needs a terminal. Progress is
// tracked in memory and polled by the dashboard.

const pullJobs = new Map(); // id -> { running, model, status, percent, error }
const modelsCache = new Map(); // id -> { at, models }

function httpJson(port, method, pathName, bodyObj, timeoutMs) {
  return new Promise((resolve, reject) => {
    const payload = bodyObj ? JSON.stringify(bodyObj) : null;
    const req = http.request(
      {
        host: '127.0.0.1', port, path: pathName, method,
        timeout: timeoutMs || 5000,
        headers: payload
          ? { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(payload) }
          : {},
      },
      (res) => {
        const chunks = [];
        res.on('data', (c) => chunks.push(c));
        res.on('end', () => {
          const text = Buffer.concat(chunks).toString('utf8');
          let parsed = null;
          try { parsed = JSON.parse(text); } catch (_) { /* non-JSON */ }
          resolve({ status: res.statusCode, body: parsed, text });
        });
      }
    );
    req.on('timeout', () => { req.destroy(); reject(new Error('request timed out')); });
    req.on('error', reject);
    if (payload) req.write(payload);
    req.end();
  });
}

async function installedModels(svc) {
  if (!svc.pullOptions) return null;
  const cached = modelsCache.get(svc.id);
  if (cached && Date.now() - cached.at < 5000) return cached.models;
  let models = null;
  try {
    const res = await httpJson(svc.port, 'GET', '/api/tags', null, 2000);
    if (res.status === 200 && res.body && Array.isArray(res.body.models)) {
      models = res.body.models.map((m) => ({ name: m.name, size: m.size || 0 }));
    }
  } catch (_) { /* service not up */ }
  modelsCache.set(svc.id, { at: Date.now(), models });
  return models;
}

async function startPull(svc, option) {
  const job = { running: true, model: option.id, status: 'starting…', percent: 0, error: null };
  pullJobs.set(svc.id, job);
  try {
    if (!runningPid(svc.id)) {
      job.status = 'starting service…';
      startService(svc);
    }
    // Wait for the API to answer.
    let up = false;
    for (let i = 0; i < 40 && !up; i++) {
      healthCache.delete(svc.id);
      up = await checkHealth(svc);
      if (!up) await sleep(500);
    }
    if (!up) throw new Error('service did not come up — check its logs');

    job.status = 'downloading…';
    await new Promise((resolve, reject) => {
      const payload = JSON.stringify({ model: option.id, stream: true });
      const req = http.request(
        {
          host: '127.0.0.1', port: svc.port, path: '/api/pull', method: 'POST',
          headers: { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(payload) },
        },
        (res) => {
          if (res.statusCode !== 200) {
            res.resume();
            reject(new Error(`pull request failed: HTTP ${res.statusCode}`));
            return;
          }
          let buffer = '';
          res.on('data', (chunk) => {
            buffer += chunk.toString('utf8');
            let idx;
            while ((idx = buffer.indexOf('\n')) >= 0) {
              const line = buffer.slice(0, idx).trim();
              buffer = buffer.slice(idx + 1);
              if (!line) continue;
              let evt;
              try { evt = JSON.parse(line); } catch (_) { continue; }
              if (evt.error) { reject(new Error(evt.error)); return; }
              if (evt.status) job.status = evt.status;
              if (evt.total && evt.completed != null) {
                job.percent = Math.min(100, Math.round((evt.completed / evt.total) * 100));
              }
              if (evt.status === 'success') job.percent = 100;
            }
          });
          res.on('end', resolve);
          res.on('error', reject);
        }
      );
      req.on('error', reject);
      req.write(payload);
      req.end();
    });
    job.status = 'done';
    job.percent = 100;
    modelsCache.delete(svc.id);
    duCache.delete(svc.id);
  } catch (err) {
    job.error = err.message;
    job.status = 'failed';
  } finally {
    job.running = false;
  }
}

// ------------------------------------------------------------- start/stop

function startService(svc) {
  // Self-heal: clear any orphaned instance still holding the port from a
  // previous run whose pidfile is gone.
  sweepOrphans(svc);
  fs.mkdirSync(appDir(svc.id), { recursive: true });
  fs.mkdirSync(dataDir(svc.id), { recursive: true });
  const command = substitute(svc.startCommand, svc);
  const env = { ...process.env };
  for (const [key, value] of Object.entries(svc.env || {})) {
    env[key] = substitute(value, svc);
  }
  const logFd = fs.openSync(logFile(svc.id), 'a');
  fs.writeSync(logFd, `\n===== ${svc.id} started ${new Date().toISOString()} =====\n`);
  const child = spawn('bash', ['-c', command], {
    cwd: appDir(svc.id),
    env,
    detached: true,
    stdio: ['ignore', logFd, logFd],
  });
  fs.closeSync(logFd);
  fs.writeFileSync(pidFile(svc.id), String(child.pid) + '\n');
  const st = svcState(svc.id);
  st.startedAt = Date.now();
  saveState();
  healthCache.delete(svc.id);
  child.on('exit', () => {
    // Clean up only if the pidfile still points at this process.
    try {
      const current = parseInt(fs.readFileSync(pidFile(svc.id), 'utf8').trim(), 10);
      if (current === child.pid) fs.unlinkSync(pidFile(svc.id));
    } catch (_) { /* pidfile already gone */ }
    const s = svcState(svc.id);
    if (s.startedAt && !runningPid(svc.id)) {
      s.startedAt = null;
      saveState();
    }
  });
  child.unref();
  return child.pid;
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function groupAlive(pgid) {
  try { process.kill(-pgid, 0); return true; }
  catch (e) { return e.code === 'EPERM'; }
}

/* Kill leftover processes for a service that escaped its process group
 * (e.g. the shell died on SIGTERM but the daemon child survived and is
 * still holding the port). Matches on the service's app dir appearing in
 * the command line, which every catalog start command contains. */
function sweepOrphans(svc) {
  const needle = appDir(svc.id);
  let killed = 0;
  let entries;
  try { entries = fs.readdirSync('/proc'); } catch (_) { return 0; }
  for (const entry of entries) {
    if (!/^\d+$/.test(entry)) continue;
    const pid = parseInt(entry, 10);
    if (pid === process.pid) continue;
    let cmdline;
    try { cmdline = fs.readFileSync(`/proc/${pid}/cmdline`, 'utf8'); }
    catch (_) { continue; }
    if (cmdline.includes(needle)) {
      try { process.kill(pid, 'SIGKILL'); killed++; } catch (_) { /* gone */ }
    }
  }
  return killed;
}

async function stopService(svc) {
  const pid = runningPid(svc.id);
  if (pid) {
    try { process.kill(-pid, 'SIGTERM'); } catch (_) {
      try { process.kill(pid, 'SIGTERM'); } catch (_) { /* already dead */ }
    }
    // Wait for the whole group, not just the leader: the shell can die
    // while the daemon child lives on holding the port.
    for (let i = 0; i < 25 && groupAlive(pid); i++) {
      await sleep(200);
    }
    if (groupAlive(pid)) {
      try { process.kill(-pid, 'SIGKILL'); } catch (_) {
        try { process.kill(pid, 'SIGKILL'); } catch (_) { /* already dead */ }
      }
      for (let i = 0; i < 25 && groupAlive(pid); i++) {
        await sleep(200);
      }
    }
  }
  sweepOrphans(svc);
  try { fs.unlinkSync(pidFile(svc.id)); } catch (_) { /* already gone */ }
  const st = svcState(svc.id);
  st.startedAt = null;
  saveState();
  healthCache.delete(svc.id);
  return true;
}

// ------------------------------------------------------------------- API

async function serviceStatus(svc, reqHost) {
  const st = svcState(svc.id);
  const pid = runningPid(svc.id);
  const job = installJobs.get(svc.id);
  const [healthy, bytes, models] = await Promise.all([
    pid ? checkHealth(svc) : Promise.resolve(false),
    dataBytes(svc.id),
    pid ? installedModels(svc) : Promise.resolve(null),
  ]);
  return {
    id: svc.id,
    name: svc.name,
    tagline: svc.tagline || '',
    port: svc.port,
    url: `http://${reqHost || '127.0.0.1'}:${svc.port}/`,
    share: serviceShared(svc),
    sharedNow: SHARED && serviceShared(svc),
    installed: !!st.installed,
    running: !!pid,
    healthy,
    installing: !!(job && job.running),
    pid: pid || null,
    uptimeSec: pid && st.startedAt ? Math.max(0, Math.floor((Date.now() - st.startedAt) / 1000)) : 0,
    dataBytes: bytes,
    hint: svc.hint || '',
    lastError: st.lastError || null,
    installOption: st.installOption || null,
    pickerStyle: svc.pickerStyle || null,
    installGroups: svc.installGroups || null,
    installOptions: (svc.installOptions || []).map((o) => ({
      id: o.id,
      label: o.label,
      size: o.size || '',
      description: o.description || '',
      isDefault: !!o.default,
      group: o.group || null,
    })),
    pullLabel: svc.pullLabel || null,
    externalLink: svc.externalLink || null,
    pullOptions: (svc.pullOptions || []).map((o) => ({
      id: o.id,
      label: o.label,
      size: o.size || '',
      description: o.description || '',
      isDefault: !!o.default,
    })),
    pull: pullJobs.get(svc.id) || null,
    models,
  };
}

function systemInfo() {
  let diskTotal = 0;
  let diskFree = 0;
  try {
    const stats = fs.statfsSync(BASE_DIR);
    diskTotal = stats.blocks * stats.bsize;
    diskFree = stats.bavail * stats.bsize;
  } catch (_) { /* statfs unavailable: report zeros */ }
  return {
    arch: os.arch(),
    hostname: os.hostname(),
    uptimeSec: Math.floor(os.uptime()),
    memTotalBytes: os.totalmem(),
    memFreeBytes: os.freemem(),
    diskTotalBytes: diskTotal,
    diskFreeBytes: diskFree,
    nodeVersion: process.version,
    shared: SHARED,
    lanAddresses: lanAddresses(),
    port: PORT,
  };
}

function sendJson(res, status, body) {
  const payload = JSON.stringify(body);
  res.writeHead(status, {
    'Content-Type': 'application/json',
    'Content-Length': Buffer.byteLength(payload),
    'Cache-Control': 'no-store',
  });
  res.end(payload);
}

async function handle(req, res) {
  const remote = req.socket.remoteAddress || '';
  const isLocal = remote === '127.0.0.1' || remote === '::1' || remote === '::ffff:127.0.0.1';
  const url = new URL(req.url, 'http://127.0.0.1');
  const pathname = url.pathname;
  // Read the (tiny) JSON body, if any. Only install takes one: { option }.
  let body = {};
  if (req.method === 'POST') {
    const chunks = [];
    let total = 0;
    for await (const chunk of req) {
      total += chunk.length;
      if (total > 16384) { sendJson(res, 413, { error: 'body too large' }); return; }
      chunks.push(chunk);
    }
    const raw = Buffer.concat(chunks).toString('utf8').trim();
    if (raw) {
      try { body = JSON.parse(raw); }
      catch (_) { sendJson(res, 400, { error: 'invalid JSON body' }); return; }
    }
  } else {
    req.resume();
  }

  if (req.method === 'GET' && pathname === '/') {
    try {
      const html = fs.readFileSync(INDEX_PATH);
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' });
      res.end(html);
    } catch (_) {
      sendJson(res, 500, { error: 'public/index.html not found' });
    }
    return;
  }

  // Static pdf.js viewer files.
  if (req.method === 'GET' && pathname.startsWith('/pdfjs/')) {
    const rel = decodeURIComponent(pathname.slice('/pdfjs/'.length));
    const file = path.join(__dirname, 'public', 'pdfjs', rel);
    if (!file.startsWith(path.join(__dirname, 'public', 'pdfjs')) || !fs.existsSync(file)) {
      sendJson(res, 404, { error: 'not found' }); return;
    }
    const types = { '.html':'text/html', '.js':'text/javascript', '.mjs':'text/javascript',
      '.css':'text/css', '.json':'application/json', '.svg':'image/svg+xml',
      '.png':'image/png', '.gif':'image/gif', '.properties':'text/plain',
      '.bcmap':'application/octet-stream', '.pfb':'application/octet-stream',
      '.ttf':'font/ttf', '.woff':'font/woff', '.woff2':'font/woff2' };
    res.writeHead(200, { 'Content-Type': types[path.extname(file)] || 'application/octet-stream' });
    fs.createReadStream(file).pipe(res);
    return;
  }

  // Same-origin PDF proxy for the viewer (pdf.js blocks cross-origin files).
  if (req.method === 'GET' && pathname === '/pdfproxy') {
    const target = url.searchParams.get('url') || '';
    if (!/^http:\/\/127\.0\.0\.1:\d+\//.test(target)) {
      sendJson(res, 400, { error: 'local urls only' }); return;
    }
    http.get(target, (up) => {
      res.writeHead(up.statusCode, {
        'Content-Type': up.headers['content-type'] || 'application/pdf',
        'Content-Length': up.headers['content-length'] || undefined,
        'Accept-Ranges': 'none',
      });
      up.pipe(res);
    }).on('error', () => sendJson(res, 502, { error: 'fetch failed' }));
    return;
  }

  if (req.method === 'GET' && pathname === '/api/services') {
    const reqHost = (req.headers.host || '127.0.0.1').split(':')[0];
    const list = await Promise.all(catalog.map((svc) => serviceStatus(svc, reqHost)));
    sendJson(res, 200, list);
    return;
  }

  if (req.method === 'POST' && pathname === '/api/shutdown') {
    if (!isLocal) { sendJson(res, 403, { error: 'controls are local-only' }); return; }
    // Full shutdown: stop every running service, then exit the backend.
    sendJson(res, 200, { shuttingDown: true });
    setTimeout(async () => {
      for (const svc of catalog) {
        if (runningPid(svc.id)) { try { await stopService(svc); } catch (e) {} }
      }
      process.exit(0);
    }, 300);
    return;
  }

  if (req.method === 'GET' && pathname === '/api/system') {
    sendJson(res, 200, { ...systemInfo(), local: isLocal });
    return;
  }

  const match = pathname.match(/^\/api\/services\/([^/]+)\/(install|install-log|start|stop|restart|logs|pull|share)$/);
  if (match) {
    // The id is only ever looked up in the catalog — never used as a path
    // or command directly, so there is no traversal/injection surface.
    const svc = servicesById.get(match[1]);
    const action = match[2];
    if (!svc) {
      sendJson(res, 404, { error: `unknown service: ${match[1]}` });
      return;
    }

    if (!isLocal && (req.method === 'POST' || action === 'logs' || action === 'install-log')) {
      sendJson(res, 403, { error: 'controls are local-only — use the phone to change things' });
      return;
    }

    if (req.method === 'POST' && action === 'share') {
      const st = svcState(svc.id);
      st.share = !!(body && body.shared);
      saveState();
      let restarted = false;
      if (runningPid(svc.id)) {
        await stopService(svc);
        startService(svc);
        restarted = true;
      }
      sendJson(res, 200, { ok: true, share: st.share, sharedNow: SHARED && st.share, restarted });
      return;
    }

    if (req.method === 'POST' && action === 'install') {
      const job = installJobs.get(svc.id);
      if (job && job.running) {
        sendJson(res, 409, { error: `${svc.id} is already installing` });
        return;
      }
      let option = null;
      const options = svc.installOptions || [];
      if (options.length) {
        const wanted = body && body.option;
        option = options.find((o) => o.id === wanted)
          || options.find((o) => o.default)
          || options[0];
        if (wanted && option.id !== wanted) {
          sendJson(res, 400, { error: `unknown install option: ${wanted}` });
          return;
        }
      }
      startInstall(svc, option);
      sendJson(res, 202, { ok: true, installing: true, option: option ? option.id : null });
      return;
    }

    if (req.method === 'GET' && action === 'install-log') {
      const job = installJobs.get(svc.id);
      sendJson(res, 200, {
        installing: !!(job && job.running),
        exitCode: job ? job.exitCode : null,
        lines: tailLines(installLogFile(svc.id), parseTail(url)),
      });
      return;
    }

    if (req.method === 'GET' && action === 'logs') {
      sendJson(res, 200, { lines: tailLines(logFile(svc.id), parseTail(url)) });
      return;
    }

    if (req.method === 'POST' && action === 'pull') {
      if (!svc.pullOptions || !svc.pullOptions.length) {
        sendJson(res, 400, { error: `${svc.id} has no downloadable models` });
        return;
      }
      if (!svcState(svc.id).installed) {
        sendJson(res, 409, { error: `${svc.id} is not installed` });
        return;
      }
      const existing = pullJobs.get(svc.id);
      if (existing && existing.running) {
        sendJson(res, 409, { error: `already downloading ${existing.model}` });
        return;
      }
      const wanted = body && body.option;
      const option = svc.pullOptions.find((o) => o.id === wanted)
        || svc.pullOptions.find((o) => o.default)
        || svc.pullOptions[0];
      if (wanted && option.id !== wanted) {
        sendJson(res, 400, { error: `unknown model option: ${wanted}` });
        return;
      }
      startPull(svc, option); // async; progress via /api/services
      sendJson(res, 202, { ok: true, pulling: true, model: option.id });
      return;
    }

    if (req.method === 'POST' && action === 'start') {
      if (!svcState(svc.id).installed) {
        sendJson(res, 409, { error: `${svc.id} is not installed` });
        return;
      }
      const existing = runningPid(svc.id);
      if (existing) {
        sendJson(res, 200, { ok: true, running: true, pid: existing, alreadyRunning: true });
        return;
      }
      const pid = startService(svc);
      sendJson(res, 200, { ok: true, running: true, pid });
      return;
    }

    if (req.method === 'POST' && action === 'stop') {
      const stopped = await stopService(svc);
      sendJson(res, 200, { ok: true, running: false, stopped });
      return;
    }

    if (req.method === 'POST' && action === 'restart') {
      if (!svcState(svc.id).installed) {
        sendJson(res, 409, { error: `${svc.id} is not installed` });
        return;
      }
      await stopService(svc);
      const pid = startService(svc);
      sendJson(res, 200, { ok: true, running: true, pid });
      return;
    }

    sendJson(res, 405, { error: `method ${req.method} not allowed for ${action}` });
    return;
  }

  sendJson(res, 404, { error: 'not found' });
}

// Reconcile stale pidfiles from a previous backend run.
for (const svc of catalog) runningPid(svc.id);

const server = http.createServer((req, res) => {
  handle(req, res).catch((err) => {
    console.error('N.O.M.A.D. 2 Go request error:', err);
    if (!res.headersSent) sendJson(res, 500, { error: String(err && err.message || err) });
    else res.end();
  });
});

server.on('error', (err) => {
  if (err.code === 'EADDRINUSE') {
    console.error(`Port ${PORT} is already in use — the dashboard is probably already running.`);
    console.error(`Open http://${HOST}:${PORT}/ in your browser, or stop the old one first:`);
    console.error('  pkill -f "node server.js"');
    process.exit(1);
  }
  throw err;
});

// Bundle a PDF viewer (pdf.js) so Kiwix PDFs open in-app.
(function ensurePdfViewer() {
  const dir = path.join(__dirname, 'public', 'pdfjs');
  if (fs.existsSync(path.join(dir, '.legacy'))) return;
  const zip = path.join(__dirname, 'pdfjs.zip');
  const url = 'https://github.com/mozilla/pdf.js/releases/download/v6.5.438/pdfjs-6.5.438-legacy-dist.zip';
  const { execFile } = require('child_process');
  console.log('Downloading PDF viewer...');
  execFile('curl', ['-fsSL', '-o', zip, url], (err) => {
    if (err) { console.log('PDF viewer download failed:', err.message); return; }
    fs.mkdirSync(dir, { recursive: true });
    execFile('python3', ['-m', 'zipfile', '-e', zip, dir], (err2) => {
      if (err2) { console.log('PDF viewer extract failed:', err2.message); return; }
      try { fs.unlinkSync(zip); fs.writeFileSync(path.join(dir, '.legacy'), '1'); } catch (e) {}
      console.log('PDF viewer ready.');
    });
  });
})();

server.listen(PORT, HOST, () => {
  console.log(`N.O.M.A.D. 2 Go listening on http://${HOST}:${PORT}/`);
  console.log(`Catalog: ${catalog.map((s) => s.id).join(', ') || '(empty)'}`);
  // Autostart services (e.g. preloaded Survival Guides) so the card is
  // ready to Open with no Start tap.
  for (const svc of catalog) {
    if (svc.autostart && svcState(svc.id).installed && !runningPid(svc.id)) {
      try { startService(svc); console.log(`Autostarted ${svc.id}`); }
      catch (e) { console.log(`Autostart ${svc.id} failed: ${e.message}`); }
    }
  }
});
