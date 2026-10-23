import test from 'node:test';
import assert from 'node:assert/strict';
import { CameraEvents, cameraRoute, parseReport, validateMetadata, LIMITS } from '../src/camera.js';
import worker from '../src/index.js';

class MemoryStorage {
  map = new Map(); tail = Promise.resolve();
  async get(key) { return structuredClone(Array.isArray(key) ? new Map(key.map(k => [k, this.map.get(k)])) : this.map.get(key)); }
  async put(key, value) { this.map.set(key, structuredClone(value)); }
  async list({ prefix, limit }) { return new Map([...this.map].filter(([k]) => k.startsWith(prefix)).slice(0, limit)); }
  transaction(fn) { const result = this.tail.then(() => fn(this)); this.tail = result.catch(() => {}); return result; }
}
const base = 'https://camera.example';
const metadata = { camera: 'Front Door', timestamp: '2026-10-23T17:26:17-05:00', detection: 'Person Detected', durationSeconds: 25, frameSeconds: [0, 2, 4, 6, 8, 9.8] };
const report = { summary: 'A person is visible near a desk in the sampled frames.', observations: [{ atSeconds: 2, description: 'A person is seated beside the desk.' }], uncertainties: ['The frames do not establish what happened between samples.'] };
function setup(overrides = {}) {
  const storage = new MemoryStorage(); let calls = 0;
  const env = { CAMERA_VIEW_KEY: 'test-viewer-key-'.repeat(4), CAMERA_INGEST_KEY: 'test-bridge-key-'.repeat(4), CAMERA_INGEST_ENABLED: 'true', CAMERA_AI_ENABLED: 'true', AI: { async run() { calls++; return { response: JSON.stringify(report) }; } }, ...overrides };
  const object = new CameraEvents({ storage }, env);
  env.CAMERA_EVENTS = { idFromName: () => 'pilot', get: () => object };
  return { storage, object, env, calls: () => calls };
}
function upload(env, n = 0, meta = metadata) {
  const data = new FormData();
  const video = new Uint8Array(600_000); video.set(new TextEncoder().encode('ftyp'), 4); video[10] = n;
  data.set('metadata', JSON.stringify(meta)); data.set('video', new Blob([video], { type: 'video/mp4' }), 'event.mp4');
  data.set('frames', new Blob([new Uint8Array([255, 216, 255, 217])], { type: 'image/jpeg' }), 'frames.jpg');
  return new Request(base + '/api/live/ingest', { method: 'POST', headers: { Authorization: `Bearer ${env.CAMERA_INGEST_KEY}` }, body: data });
}
async function signIn(env) {
  const response = await cameraRoute(new Request(base + '/api/live/session', { method: 'POST', headers: { Origin: base }, body: JSON.stringify({ key: env.CAMERA_VIEW_KEY }) }), env);
  assert.equal(response.status, 200);
  const cookie = response.headers.get('set-cookie');
  assert.match(cookie, /HttpOnly; SameSite=Strict; Secure/);
  return cookie.split(';')[0];
}

test('existing Worker behavior remains intact and secrets stay private', async () => {
  for (const env of [{}, { TEST_SECRET: 'secret-never-returned' }]) {
    const response = await worker.fetch(new Request(base + '/api/secret-check'), env);
    const data = await response.json(); assert.equal(data.configured, !!env.TEST_SECRET); assert.ok(!JSON.stringify(data).includes('secret-never-returned'));
  }
  assert.equal(await (await worker.fetch(new Request(base), { ASSETS: { fetch: () => new Response('asset') } })).text(), 'asset');
});
test('all live data fails closed without configuration or viewer authentication', async () => {
  const { env } = setup();
  assert.equal((await cameraRoute(new Request(base + '/api/live/events'), {})).status, 503);
  for (const path of ['status', 'events', `events/${'a'.repeat(64)}/video`, `events/${'a'.repeat(64)}/frames`]) {
    assert.equal((await cameraRoute(new Request(`${base}/api/live/${path}`), env)).status, 401);
    assert.equal((await cameraRoute(new Request(`${base}/api/live/${path}`, { headers: { Cookie: `parcel_camera=${Date.now() + 1000}.${'0'.repeat(64)}` } }), env)).status, 401);
  }
  const cookie = await signIn(env);
  assert.equal((await cameraRoute(new Request(base + '/api/live/events', { headers: { Cookie: cookie } }), env)).status, 200);
  const crossSite = new Request(base + '/api/live/session', { method: 'POST', headers: { Origin: 'https://evil.example' }, body: JSON.stringify({ key: env.CAMERA_VIEW_KEY }) });
  assert.equal((await cameraRoute(crossSite, env)).status, 403);
});
test('bridge credentials cannot view clips and viewer cookies cannot upload', async () => {
  const { env, calls } = setup();
  const cookie = await signIn(env);
  const req = upload(env); req.headers.delete('Authorization'); req.headers.set('Cookie', cookie);
  assert.equal((await cameraRoute(req, env)).status, 401);
  assert.equal((await cameraRoute(new Request(base + '/api/live/events', { headers: { Authorization: `Bearer ${env.CAMERA_INGEST_KEY}` } }), env)).status, 401);
  env.CAMERA_INGEST_ENABLED = 'false'; assert.equal((await cameraRoute(upload(env), env)).status, 503); assert.equal(calls(), 0);
});
test('concurrent uploads honor the five-event cap; duplicate bytes never trigger another AI call', async () => {
  const { env, calls, storage } = setup();
  const responses = await Promise.all(Array.from({ length: 8 }, (_, n) => cameraRoute(upload(env, n), env)));
  assert.equal(responses.filter(r => r.status === 201).length, 5); assert.equal(responses.filter(r => r.status === 429).length, 3);
  assert.equal(calls(), 5); assert.equal(await storage.get('count'), 5);
  const duplicate = await cameraRoute(upload(env, 0, { ...metadata, timestamp: '2026-10-24T00:00:00Z' }), env);
  assert.equal(duplicate.status, 200); assert.equal((await duplicate.json()).duplicate, true); assert.equal(calls(), 5);
});
test('private media supports byte ranges across stored chunks, suffixes, and HEAD', async () => {
  const { env } = setup();
  const { id } = await (await cameraRoute(upload(env), env)).json(); const cookie = await signIn(env);
  const get = (range, method = 'GET') => cameraRoute(new Request(`${base}/api/live/events/${id}/video`, { method, headers: { Cookie: cookie, ...(range ? { Range: range } : {}) } }), env);
  const full = await get(); assert.equal(full.headers.get('cache-control'), 'private, no-store'); assert.equal((await full.arrayBuffer()).byteLength, 600000);
  const partial = await get('bytes=262140-262150'); assert.equal(partial.status, 206); assert.equal((await partial.arrayBuffer()).byteLength, 11);
  const suffix = await get('bytes=-20'); assert.equal(suffix.headers.get('content-range'), 'bytes 599980-599999/600000');
  assert.equal((await get('bytes=600000-')).status, 416); assert.equal((await get('bytes=0-2,5-8')).status, 416);
  const head = await get('bytes=0-9', 'HEAD'); assert.equal(head.status, 206); assert.equal(head.headers.get('content-length'), '10'); assert.equal(await head.text(), '');
});
test('failed AI calls consume one slot and are not retried by duplicate uploads', async () => {
  let calls = 0; const { env, storage } = setup({ AI: { async run() { calls++; throw new Error('provider credential should never leak'); } } });
  const result = await (await cameraRoute(upload(env), env)).json(); assert.equal(result.reportStatus, 'failed');
  await cameraRoute(upload(env), env); assert.equal(calls, 1); assert.equal(await storage.get('count'), 1);
  assert.ok(!JSON.stringify(await storage.get(`event:${result.id}`)).includes('provider credential'));
});
test('invalid evidence is rejected before storage or inference', async () => {
  const { env, storage, calls } = setup();
  for (const meta of [{ ...metadata, timestamp: 'no timezone' }, { ...metadata, frameSeconds: [0, 11] }, { ...metadata, detection: 'Motion' }]) {
    assert.equal((await cameraRoute(upload(env, 0, meta), env)).status, 400);
  }
  assert.equal(calls(), 0); assert.equal(await storage.get('count'), undefined);
  assert.throws(() => parseReport(JSON.stringify({ ...report, observations: [{ atSeconds: 20, description: 'Unseen' }] }), metadata.frameSeconds));
  assert.throws(() => parseReport('not json', metadata.frameSeconds));
  assert.equal(validateMetadata({ ...metadata, sensorState: 'Locked' }).sensorState, 'Unavailable');
  assert.equal(parseReport(JSON.stringify(report), metadata.frameSeconds).reviewed, false);
  assert.equal(LIMITS.events, 5);
});
test('prose summaries are bounded; recovery preserves the budget and makes no new AI call', async () => {
  const { env, storage, calls } = setup();
  const draft = '**Summary:**\nA person in a blue shirt is seated beside a desk.\n\n**Observations:**\n* Frame 5: unsupported claim';
  await storage.put('count', 1);
  await storage.put(`event:${'b'.repeat(64)}`, { ...metadata, id: 'b'.repeat(64), reportStatus: 'failed', reportDraft: draft });
  const cookie = await signIn(env);
  const response = await cameraRoute(new Request(base + '/api/live/events', { headers: { Cookie: cookie } }), env);
  const event = (await response.json()).events[0];
  assert.equal(event.reportStatus, 'ready'); assert.equal(event.report.format, 'summary_only'); assert.deepEqual(event.report.observations, []);
  assert.ok(!event.report.summary.includes('unsupported')); assert.equal(event.reportDraft, undefined);
  assert.equal(await storage.get('count'), 1); assert.equal(calls(), 0);
  assert.throws(() => parseReport('x'.repeat(1100), metadata.frameSeconds));
  assert.throws(() => parseReport('{broken JSON}', metadata.frameSeconds));
});
