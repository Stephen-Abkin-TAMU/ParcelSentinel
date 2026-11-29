import { createServer } from 'node:http';
import { readFile, writeFile, mkdir, access } from 'node:fs/promises';
import { resolve, extname, sep } from 'node:path';
import { spawn } from 'node:child_process';
import assert from 'node:assert/strict';
import worker from '../src/index.js';
import { issueSession, ALLOWED_EMAIL } from '../src/auth.js';

const root = process.cwd();
const output = resolve(root, '.wrangler/demo-qa', `run-${Date.now()}`);
await mkdir(output, { recursive: true });
const candidates = [process.env.CHROME_PATH, '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', 'C:/Program Files/Google/Chrome/Application/chrome.exe', 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].filter(Boolean);
let chromePath;
for (const candidate of candidates) { try { await access(candidate); chromePath = candidate; break; } catch {} }
if (!chromePath) throw new Error('Chrome or Edge is required for this local QA run.');
for (const configured of [false, true]) {
  const env = {SESSION_SECRET:'fictional-session-key-'.repeat(3), GOOGLE_CLIENT_ID:'123-test.apps.googleusercontent.com', ...(configured ? {TEST_SECRET:'fictional-test-value'} : {})};
  const cookie = (await issueSession({email:ALLOWED_EMAIL,sub:'fixture'},env,'http://local')).split(';')[0];
  const response = await worker.fetch(new Request('http://local/api/secret-check',{headers:{Cookie:cookie}}),env);
  const result = await response.json();
  assert.equal(result.configured, configured);
  assert.ok(!JSON.stringify(result).includes('fictional-test-value'));
}
const fallback = await worker.fetch(new Request('http://local/'), { ASSETS: { fetch: () => new Response('static-fallback') } });
assert.equal(await fallback.text(), 'static-fallback');
console.log('PASS: existing Worker secret-check and static fallback');
const publicPath = resolve(root, 'public');
const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml' };
const server = createServer(async (req, res) => {
  try {
    const pathname = decodeURIComponent(new URL(req.url, 'http://local').pathname);
    // UI-only fixture server. Real Google verification is covered by test:auth and production checks.
    if(pathname === '/api/auth/logout' && req.method === 'POST') { res.writeHead(204); res.end(); return; }
    if(pathname.startsWith('/api/')) { res.writeHead(503,{'Content-Type':'application/json'}); res.end(JSON.stringify({error:'Local UI fixture: Google sign-in is not configured.'})); return; }
    const file = resolve(publicPath, '.' + (pathname.endsWith('/') ? pathname + 'index.html' : pathname));
    if (!file.startsWith(publicPath + sep)) { res.writeHead(403); res.end(); return; }
    res.writeHead(200, { 'Content-Type': types[extname(file)] || 'application/octet-stream' });
    res.end(await readFile(file));
  } catch { res.writeHead(404); res.end('Not found'); }
});
await new Promise(done => server.listen(0, '127.0.0.1', done));
const port = server.address().port;
const chrome = spawn(chromePath, ['--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check', '--remote-debugging-port=0', `--user-data-dir=${resolve(output, `profile-${Date.now()}`)}`, 'about:blank'], { windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'] });
let ws;
try {
  const endpoint = await new Promise((done, reject) => {
    let stderr = '';
    const timeout = setTimeout(() => reject(new Error('Chrome startup timed out')), 15000);
    chrome.stderr.on('data', chunk => {
      stderr += chunk.toString();
      const match = stderr.match(/DevTools listening on (ws:\/\/[^\s]+)/);
      if (match) { clearTimeout(timeout); done(match[1]); }
    });
    chrome.on('error', reject);
  });
  ws = new WebSocket(endpoint);
  await new Promise((done, reject) => { ws.addEventListener('open', done); ws.addEventListener('error', reject); });
  let nextId = 0;
  const pending = new Map();
  const errors = [];
  ws.addEventListener('message', event => {
    const message = JSON.parse(event.data);
    if (message.method === 'Runtime.exceptionThrown') errors.push(message.params.exceptionDetails);
    if (pending.has(message.id)) {
      const call = pending.get(message.id); pending.delete(message.id); clearTimeout(call.timeout);
      if (message.error) call.reject(new Error(JSON.stringify(message.error))); else call.done(message.result);
    }
  });
  function send(method, params = {}, sessionId) {
    return new Promise((done, reject) => {
      const id = ++nextId;
      const timeout = setTimeout(() => { pending.delete(id); reject(new Error(`CDP timed out: ${method}`)); }, 15000);
      pending.set(id, { done, reject, timeout });
      ws.send(JSON.stringify({ id, method, params, ...(sessionId ? {sessionId} : {}) }));
    });
  }
  const { targetId } = await send('Target.createTarget', { url: 'about:blank' });
  const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true });
  const call = (method, params) => send(method, params, sessionId);
  await call('Page.enable'); await call('Runtime.enable');
  async function evaluate(expression) {
    const result = await call('Runtime.evaluate', { expression: `(() => { return eval(${JSON.stringify(expression)}); })()`, returnByValue: true, awaitPromise: true, userGesture: true });
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.text + ' ' + JSON.stringify(result.exceptionDetails.exception));
    return result.result.value;
  }
  const sleep = ms => new Promise(done => setTimeout(done, ms));
  async function waitFor(expression) {
    for (let attempt = 0; attempt < 40; attempt++) { if (await evaluate(expression)) return; await sleep(100); }
    throw new Error(`Condition timed out: ${expression}`);
  }
  async function screenshot(name) {
    await sleep(150);
    const { data } = await call('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false });
    await writeFile(resolve(output, `${name}.png`), Buffer.from(data, 'base64'));
  }
  await call('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1024, deviceScaleFactor: 1, mobile: false });
  await call('Page.navigate', { url: `http://127.0.0.1:${port}/demo/` });
  await waitFor('Boolean(document.querySelector(".status-grid"))');
  assert.equal(await evaluate('document.querySelectorAll(".clip-card").length'), 4);
  assert.ok(await evaluate('document.querySelector(".status-grid").textContent.includes("Collected")'));
  await screenshot('02-overview');
  await call('Page.reload');
  await waitFor('Boolean(document.querySelector(".status-grid"))');
  console.log('PASS: protected walkthrough UI, overview, reload (authentication tested separately)');
  await send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: output });
  for (const id of ['EVT-001','EVT-002','EVT-003','EVT-004']) {
    await evaluate(`document.querySelector('[data-event="${id}"]').click()`);
    assert.ok(await evaluate('document.querySelector("dialog").open'));
    assert.ok(await evaluate(`document.querySelector('.dialog-header').textContent.includes('${id}')`));
    await evaluate('document.querySelectorAll("[data-seek]")[2].click()');
    if (id === 'EVT-001') assert.equal(await evaluate('document.querySelector("#sensor-package").textContent'), 'Present');
    if (id === 'EVT-003') {
      assert.equal(await evaluate('document.querySelector("#sensor-lock").textContent'), 'locked');
      await screenshot('03-event-report');
    }
    if (id === 'EVT-004') assert.equal(await evaluate('document.querySelector("#sensor-package").textContent'), 'Empty');
    await evaluate('document.querySelector("#player-play").click()'); await sleep(1100);
    assert.equal(await evaluate('document.querySelector("#player-play").getAttribute("aria-label")'), 'Pause simulated clip');
    await evaluate('document.querySelector("#player-play").click(); const range=document.querySelector("#player-seek"); range.value=range.max; range.dispatchEvent(new Event("input"))');
    assert.equal(await evaluate('document.querySelector(".evidence-step.active").textContent.includes("0:")'), true);
    await evaluate('document.querySelector("[data-action=close-dialog]").click()');
    await sleep(30);
    assert.equal(await evaluate('document.querySelector("dialog").open'), false);
  }
  console.log('PASS: all four reports, playback, pause, seeking, package transitions, denied access');
  await evaluate('location.hash="#videos"');
  await waitFor('Boolean(document.querySelector("#event-filter"))');
  await evaluate('const select=document.querySelector("#event-filter"); select.value="suspicious"; select.dispatchEvent(new Event("change"))');
  assert.equal(await evaluate('document.querySelectorAll(".clip-card").length'), 1);
  await evaluate('const search=document.querySelector("#event-search"); search.value="not-a-real-event"; search.dispatchEvent(new Event("input"))');
  assert.ok(await evaluate('Boolean(document.querySelector(".empty-state"))'));
  await evaluate('document.querySelector("[data-action=clear-filters]").click()');
  assert.equal(await evaluate('document.querySelectorAll(".clip-card").length'), 4);
  console.log('PASS: video library filters, search, empty state, clear filters');
  await evaluate('location.hash="#master"');
  await waitFor('Boolean(document.querySelector(".master-summary"))');
  assert.equal(await evaluate('document.querySelectorAll(".timeline-item").length'), 4);
  assert.equal(await evaluate('document.querySelectorAll(".insight").length'), 3);
  await screenshot('04-master-report');
  await evaluate('document.querySelector(".reference").click()');
  assert.ok(await evaluate('document.querySelector("dialog").open'));
  await evaluate('document.querySelector("[data-action=download-event]").click()');
  await evaluate('document.querySelector("[data-action=close-dialog]").click()');
  await evaluate('document.querySelector("[data-action=download-master]").click()');
  await sleep(900);
  const masterFile = await readFile(resolve(output, 'ParcelSentinel-master-report-2026-10-12.txt'), 'utf8');
  assert.ok(masterFile.includes('EVT-004') && masterFile.includes('CROSS-EVENT INSIGHTS'));
  const eventFile = await readFile(resolve(output, 'ParcelSentinel-EVT-001-2026-10-12.txt'), 'utf8');
  assert.ok(eventFile.includes('ORDERED EVIDENCE'));
  console.log('PASS: master timeline, cross-event references, event and master downloads');
  for (const width of [390, 768, 1440]) {
    await call('Emulation.setDeviceMetricsOverride', { width, height: 844, deviceScaleFactor: 1, mobile: width === 390 });
    for (const route of ['overview', 'videos', 'master']) {
      await evaluate(`location.hash="#${route}"`); await sleep(100);
      assert.ok(await evaluate('document.documentElement.scrollWidth <= innerWidth'), `${route} overflows at ${width}px`);
    }
  }
  await call('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
  await evaluate('location.hash="#overview"'); await sleep(100);
  await screenshot('05-mobile-overview');
  await evaluate('document.querySelector("[data-action=menu]").click()');
  assert.ok(await evaluate('Boolean(document.querySelector(".menu-open"))'));
  await evaluate('document.querySelector("[data-action=menu-close]").click()');
  assert.ok(await evaluate('!document.querySelector(".menu-open")'));
  await evaluate('document.querySelector("[data-event=EVT-001]").click()');
  assert.ok(await evaluate('document.querySelector("dialog").scrollWidth <= document.querySelector("dialog").clientWidth'));
  await screenshot('06-mobile-event');
  await call('Input.dispatchKeyEvent', { type:'keyDown', key:'Escape', code:'Escape', windowsVirtualKeyCode:27 });
  await call('Input.dispatchKeyEvent', { type:'keyUp', key:'Escape', code:'Escape', windowsVirtualKeyCode:27 });
  await waitFor('!document.querySelector("dialog").open');
  await evaluate('document.querySelector("[data-action=logout]").click()');
  await waitFor('Boolean(document.querySelector("#google-signin"))');
  await screenshot('07-mobile-login');
  await evaluate('location.hash="#master"'); await sleep(100);
  assert.ok(await evaluate('Boolean(document.querySelector("#google-signin"))'));
  assert.equal(errors.length, 0, JSON.stringify(errors));
  console.log('PASS: responsive layouts (390/768/1440), mobile menu/dialog, Escape, sign-out navigation to Google login UI, no browser exceptions');
  // Explicit fixtures exercise the read-only device feed without production data.
  await call('Page.addScriptToEvaluateOnNewDocument', { source: `
    window.deviceFixture = { events: [], lastUpload: null, stored: 0, capacity: 100000 };
    window.deviceRequests = 0;
    window.fetch = async (url) => {
      if (url === '/api/device/events') {
        window.deviceRequests++;
        return Response.json(window.deviceFixture, { status: window.deviceFailure ? 503 : 200 });
      }
      return Response.json({error:'Offline browser fixture'}, {status:401});
    };
  ` });
  await call('Page.navigate', { url: `http://127.0.0.1:${port}/` });
  await waitFor('typeof refreshDevice === "function"');
  await evaluate('loggedIn(true); applyView(); refreshDevice()');
  assert.ok(await evaluate('document.querySelector("#cabinet-load").hidden'));
  assert.equal(await evaluate('window.deviceRequests'), 0);
  await evaluate('location.hash="#cabinet"');
  await waitFor('window.deviceRequests > 0 && !deviceLoading');

  const cabinetText = 'document.querySelector("#workspace").innerText.trim()';
  const packageIconVisible = 'document.querySelector(".cabinet-package-icon").getClientRects().length > 0';
  assert.equal(await evaluate(cabinetText), 'Package not there');
  assert.equal(await evaluate(packageIconVisible), false);
  assert.ok(await evaluate('document.querySelector("#message").hidden'));

  await evaluate(`deviceFixture.load = {measured_at: new Date().toISOString(), package_present: true,
    package_weight_g: 550, total_load_g: 870, stale: false}; refreshDevice()`);
  assert.equal(await evaluate(cabinetText), 'Package there');
  assert.equal(await evaluate(packageIconVisible), true);
  for (const width of [390, 768, 1440]) {
    await call('Emulation.setDeviceMetricsOverride', {width, height: 844, deviceScaleFactor: 1, mobile: width === 390});
    assert.ok(await evaluate('document.documentElement.scrollWidth <= innerWidth'), `Cabinet overflows at ${width}px`);
  }
  await screenshot('08-cabinet-present-fixture');

  await evaluate('deviceFixture.load.stale = true; refreshDevice()');
  assert.equal(await evaluate(cabinetText), 'Package not there');
  await evaluate(`deviceFixture.packageSignal = {kind:'package_placed', occurred_at:new Date().toISOString()};
    deviceFixture.load = null; refreshDevice()`);
  assert.equal(await evaluate(cabinetText), 'Package there');
  await evaluate('window.deviceFailure = true; refreshDevice()');
  assert.equal(await evaluate(cabinetText), 'Package not there');
  await evaluate('loggedIn(false)');
  assert.ok(await evaluate('document.querySelector("#workspace").hidden'));
  assert.equal(errors.length, 0, JSON.stringify(errors));
  console.log('PASS: Cabinet displays package presence from live load snapshots and Pi package events (fixtures)');
  console.log(`Screenshots and downloaded reports: ${output}`);
} finally {
  ws?.close(); chrome.kill(); await new Promise(done => server.close(done));
}
