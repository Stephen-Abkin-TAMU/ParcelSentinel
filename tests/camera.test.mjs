import test from 'node:test';
import assert from 'node:assert/strict';
import { CameraEvents, cameraRoute, parseReport, normalizeMaster, validateMetadata, LIMITS, REPORT_STYLE, conciseActivity } from '../src/camera.js';
import worker from '../src/index.js';
import { issueSession, ALLOWED_EMAIL } from '../src/auth.js';

class MemoryStorage {
  map = new Map(); tail = Promise.resolve();
  async get(key) { return structuredClone(Array.isArray(key) ? new Map(key.map(k => [k, this.map.get(k)])) : this.map.get(key)); }
  async delete(key) { for (const k of Array.isArray(key) ? key : [key]) this.map.delete(k); }
  async put(key, value) { this.map.set(key, structuredClone(value)); }
  async list({ prefix, limit, startAfter }) { return new Map([...this.map].filter(([k]) => k.startsWith(prefix) && (!startAfter || k > startAfter)).sort(([a],[b]) => a.localeCompare(b)).slice(0, limit)); }
  transaction(fn) { const result = this.tail.then(() => fn(this)); this.tail = result.catch(() => {}); return result; }
}
const base = 'https://camera.example';
const metadata = { camera: 'Front Door', timestamp: '2026-10-23T17:26:17-05:00', detection: 'Person Detected', durationSeconds: 25, frameSeconds: [0, 2, 4, 6, 8, 9.8] };
const report = { summary: 'A person is visible near a desk in the sampled frames.', observations: [{ atSeconds: 2, description: 'A person is seated beside the desk.' }], uncertainties: ['The frames do not establish what happened between samples.'] };
function setup(overrides = {}) {
  const storage = new MemoryStorage(); let calls = 0;
  const env = { SESSION_SECRET: 'test-session-key-'.repeat(4), GOOGLE_CLIENT_ID: '123-test.apps.googleusercontent.com', CAMERA_INGEST_KEY: 'test-bridge-key-'.repeat(4), CAMERA_INGEST_ENABLED: 'true', CAMERA_AI_ENABLED: 'true', AI: { async run() { calls++; return { response: JSON.stringify(report) }; } }, ...overrides };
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
  const cookie = await issueSession({email:ALLOWED_EMAIL,sub:'test-user'},env,base);
  assert.match(cookie, /HttpOnly; Secure; SameSite=Lax/);
  return cookie.split(';')[0];
}

test('existing Worker behavior remains intact and secrets stay private', async () => {
  for (const env of [{}, { TEST_SECRET: 'secret-never-returned' }]) {
    const configured = setup(env).env;
    const cookie = await signIn(configured);
    const response = await worker.fetch(new Request(base + '/api/secret-check', {headers:{Cookie:cookie}}), configured);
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
  assert.equal((await cameraRoute(crossSite, env)).status, 410);
});
test('bridge credentials cannot view clips and viewer cookies cannot upload', async () => {
  const { env, calls } = setup();
  const cookie = await signIn(env);
  const req = upload(env); req.headers.delete('Authorization'); req.headers.set('Cookie', cookie);
  assert.equal((await cameraRoute(req, env)).status, 401);
  assert.equal((await cameraRoute(new Request(base + '/api/live/events', { headers: { Authorization: `Bearer ${env.CAMERA_INGEST_KEY}` } }), env)).status, 401);
  env.CAMERA_INGEST_ENABLED = 'false'; assert.equal((await cameraRoute(upload(env), env)).status, 503); assert.equal(calls(), 0);
});
test('more than five concurrent uploads are retained; duplicate bytes never trigger another AI call', async () => {
  const { env, calls, storage } = setup();
  const responses = await Promise.all(Array.from({ length: 8 }, (_, n) => cameraRoute(upload(env, n), env)));
  assert.equal(responses.filter(r => r.status === 201).length, 8);
  assert.equal(calls(), 8); assert.equal(await storage.get('count'), 8);
  const duplicate = await cameraRoute(upload(env, 0, { ...metadata, timestamp: '2026-10-24T00:00:00Z' }), env);
  assert.equal(duplicate.status, 200); assert.equal((await duplicate.json()).duplicate, true); assert.equal(calls(), 8);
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
test('watch-mode ingest exposes playable media before the report worker finishes', async () => {
  let beginModel, finishModel;
  const callingModel = new Promise(resolve => { beginModel = resolve; });
  const { env } = setup({ AI: { run() { beginModel(); return new Promise(resolve => { finishModel = resolve; }); } } });
  const request = upload(env);
  request.headers.set('Prefer', 'respond-async');
  const saved = await cameraRoute(request, env);
  assert.equal(saved.status, 201);
  const { id, reportStatus } = await saved.json();
  assert.equal(reportStatus, 'queued');

  const cookie = await signIn(env);
  const process = cameraRoute(new Request(base + '/api/live/reports/process', {
    method: 'POST', headers: { Authorization: `Bearer ${env.CAMERA_INGEST_KEY}` }
  }), env);
  await callingModel;
  const media = await cameraRoute(getPrivate(`events/${id}/video`, cookie), env);
  assert.equal((await media.arrayBuffer()).byteLength, 600000);
  const pending = await (await cameraRoute(getPrivate('events', cookie), env)).json();
  assert.equal(pending.events[0].reportStatus, 'pending');

  finishModel({ response: JSON.stringify(report) });
  assert.equal((await (await process).json()).reportStatus, 'ready');
  const ready = await (await cameraRoute(getPrivate('events', cookie), env)).json();
  assert.ok(Date.parse(ready.events[0].reportFinishedAt) >= Date.parse(ready.events[0].receivedAt));
});
test('failed AI calls consume one slot and are not retried by duplicate uploads', async () => {
  let calls = 0; const { env, storage } = setup({ AI: { async run() { calls++; throw new Error('provider credential should never leak'); } } });
  const result = await (await cameraRoute(upload(env), env)).json(); assert.equal(result.reportStatus, 'failed');
  await cameraRoute(upload(env), env); assert.equal(calls, 1); assert.equal(await storage.get('count'), 1);
  assert.ok(!JSON.stringify(await storage.get(`event:${result.id}`)).includes('provider credential'));
});
test('invalid evidence is rejected before storage or inference', async () => {
  const { env, storage, calls } = setup();
  for (const meta of [{ ...metadata, timestamp: 'no timezone' }, { ...metadata, frameSeconds: [0, 31] }, { ...metadata, detection: 'Motion' }]) {
    assert.equal((await cameraRoute(upload(env, 0, meta), env)).status, 400);
  }
  assert.equal(calls(), 0); assert.equal(await storage.get('count'), undefined);
  assert.throws(() => parseReport(JSON.stringify({ ...report, observations: [{ atSeconds: 20, description: 'Unseen' }] }), metadata.frameSeconds));
  assert.throws(() => parseReport('not json', metadata.frameSeconds));
  assert.equal(validateMetadata({ ...metadata, sensorState: 'Locked' }).sensorState, 'Unavailable');
  assert.equal(parseReport(JSON.stringify(report), metadata.frameSeconds).reviewed, false);
  assert.equal(LIMITS.events, undefined);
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
  assert.throws(() => parseReport('x'.repeat(1601), metadata.frameSeconds));
  assert.throws(() => parseReport('{broken JSON}', metadata.frameSeconds));
});

const mutate = (path, cookie, method = 'POST', origin = base) => new Request(base + '/api/live/' + path, { method, headers: { Cookie: cookie, Origin: origin } });
const getPrivate = (path, cookie) => new Request(base + '/api/live/' + path, { headers: { Cookie: cookie } });
test('deletion requires viewer + same origin, removes media and master, preserves dedup and budget', async () => {
  const { env, storage, calls } = setup(); const cookie = await signIn(env);
  const { id } = await (await cameraRoute(upload(env), env)).json();
  await storage.put('master', { summary: 'Old aggregate report' });
  assert.equal((await cameraRoute(mutate(`events/${id}`, '', 'DELETE'), env)).status, 401);
  assert.equal((await cameraRoute(new Request(`${base}/api/live/events/${id}`, { method: 'DELETE', headers: { Authorization: `Bearer ${env.CAMERA_INGEST_KEY}`, Origin: base } }), env)).status, 401);
  assert.equal((await cameraRoute(mutate(`events/${id}`, cookie, 'DELETE', 'https://other.example'), env)).status, 403);
  assert.equal((await cameraRoute(mutate(`events/${id}`, cookie, 'DELETE'), env)).status, 204);
  for (const key of [`event:${id}`, `frames:${id}`, `video:${id}:0`, `video:${id}:1`, `video:${id}:2`, 'master']) assert.equal(await storage.get(key), undefined);
  assert.equal(await storage.get('count'), 1); assert.equal(await storage.get(`deleted:${id}`), true);
  assert.equal((await cameraRoute(getPrivate(`events/${id}/video`, cookie), env)).status, 404);
  assert.equal((await cameraRoute(getPrivate(`events/${id}/frames`, cookie), env)).status, 404);
  assert.equal((await (await cameraRoute(upload(env), env)).json()).deleted, true); assert.equal(calls(), 1);
  const status = await (await cameraRoute(getPrivate('status', cookie), env)).json(); assert.equal(status.stored, 0); assert.equal(status.aiRemaining, LIMITS.eventCalls - 1); assert.equal(status.storageBytes, 0);
  assert.equal((await cameraRoute(mutate(`events/${id}`, cookie, 'DELETE'), env)).status, 204);
});
test('deletion during event inference cannot resurrect the event', async () => {
  let release, started; const begun = new Promise(r => { started = r; });
  const { env, storage } = setup({ AI: { async run() { started(); await new Promise(r => { release = r; }); return { response: JSON.stringify(report) }; } } });
  const pending = cameraRoute(upload(env), env); await begun;
  const [event] = [...(await storage.list({ prefix: 'event:' })).values()]; const cookie = await signIn(env);
  await cameraRoute(mutate(`events/${event.id}`, cookie, 'DELETE'), env);
  release(); await pending;
  assert.equal(await storage.get(`event:${event.id}`), undefined); assert.equal(await storage.get(`frames:${event.id}`), undefined);
});
test('master summarizes latest five chronologically, authenticates, caches, and limits concurrent inference', async () => {
  let modelCalls = 0;
  const { env, storage } = setup({ AI: { async run(model, input) { modelCalls++; assert.equal(input.max_tokens, 240); assert.ok(!input.image); return { response: 'Across the available reports, people are described near a desk. The clips do not establish a continuous interaction.' }; } } });
  for (let n = 0; n < 6; n++) await storage.put(`event:${String(n).repeat(64)}`, { ...metadata, id: String(n).repeat(64), timestamp: `2026-10-23T${10+n}:00:00Z`, reportStatus: n === 5 ? 'failed' : 'ready', report });
  const cookie = await signIn(env);
  assert.equal((await cameraRoute(mutate('master', '', 'POST'), env)).status, 401);
  assert.equal((await cameraRoute(mutate('master', cookie, 'POST', 'https://other.example'), env)).status, 403);
  assert.equal((await cameraRoute(getPrivate('master', ''), env)).status, 401);
  const before = await (await cameraRoute(getPrivate('master', cookie), env)).json();
  assert.equal(before.sources.length, 5); assert.equal(before.sources[0].timestamp, '2026-10-23T11:00:00Z'); assert.equal(before.sources.at(-1).summary, ''); assert.equal(modelCalls, 0);
  await Promise.all([cameraRoute(mutate('master', cookie), env), cameraRoute(mutate('master', cookie), env)]);
  const data = await (await cameraRoute(getPrivate('master', cookie), env)).json(); assert.equal(data.status, 'ready'); assert.equal(modelCalls, 1);
  await cameraRoute(mutate('master', cookie), env); assert.equal(modelCalls, 1);
  assert.equal((await storage.get('master-budget')).used, 1);
});
test('master failure is not retried and the daily master budget cannot be exceeded', async () => {
  let calls = 0; const { env, storage } = setup({ AI: { async run() { calls++; throw new Error('secret-provider-error'); } } });
  const cookie = await signIn(env);
  await storage.put(`event:${'a'.repeat(64)}`, { ...metadata, id: 'a'.repeat(64), reportStatus: 'ready', report });
  const data = await (await cameraRoute(mutate('master', cookie), env)).json(); assert.equal(data.status, 'failed'); assert.ok(!JSON.stringify(data).includes('secret-provider-error'));
  await cameraRoute(mutate('master', cookie), env); assert.equal(calls, 1);
  await storage.delete('master'); await storage.put('master-budget', {day:new Date().toISOString().slice(0,10),used:LIMITS.masterCalls});
  assert.equal((await cameraRoute(mutate('master', cookie), env)).status, 429); assert.equal(calls, 1);
});
test('deleting a source while master inference runs discards its output', async () => {
  let release, started; const begun = new Promise(r => { started = r; });
  const { env, storage } = setup({ AI: { async run() { started(); await new Promise(r => { release = r; }); return { response: 'A summary containing a source that has since been deleted.' }; } } });
  const id = 'a'.repeat(64); await storage.put(`event:${id}`, { ...metadata, id, chunkCount: 0, reportStatus: 'ready', report });
  const cookie = await signIn(env); const pending = cameraRoute(mutate('master', cookie), env); await begun;
  await cameraRoute(mutate(`events/${id}`, cookie, 'DELETE'), env); release();
  assert.equal((await pending).status, 409); assert.equal(await storage.get('master'), undefined);
  const data = await (await cameraRoute(getPrivate('master', cookie), env)).json(); assert.equal(data.status, 'empty'); assert.equal(data.summary, undefined);
});

test('master formatting removes repeated sentences and truncated tails without new model calls', async () => {
  const raw = 'Here is a concise paragraph summarizing the provided summaries: People appear near a desk. The clips do not establish a continuous interaction. The clips do not establish a continuous interaction. The clips do not establish a';
  assert.equal(normalizeMaster(raw), 'People appear near a desk. The clips do not establish a continuous interaction.');
  assert.throws(() => normalizeMaster('An incomplete response without punctuation'));
  assert.equal(normalizeMaster('1. A person stands near a desk. 2. Another person sits at a table.\n3. Someone reaches for a cup.'), 'A person stands near a desk. Another person sits at a table. Someone reaches for a cup.');
  const detailed = Array.from({length: 6}, (_, i) => `During event ${i + 1}, a person approaches the table, reaches toward an object, and places it beside the chair before stepping away.`).join(' ');
  assert.equal(normalizeMaster(detailed), detailed.match(/[^.!?]+[.!?]+/g).slice(0, 3).map(s => s.trim()).join(' '));
  assert.equal(normalizeMaster('People sit at a desk. A person holds a phone. Someone stands behind a counter. No parcel interaction is apparent. People sit and stand.'), 'People sit at a desk. A person holds a phone. Someone stands behind a counter.');
  assert.equal(normalizeMaster('A person sits at a desk. Note: The log uses plain prose. It follows the instructions.'), 'A person sits at a desk.');
  const { env, storage, calls } = setup(); const cookie = await signIn(env);
  await storage.put('master', { status: 'ready', summary: raw, fingerprint: await env.CAMERA_EVENTS.get().fingerprint([]) });
  const data = await (await cameraRoute(getPrivate('master', cookie), env)).json();
  assert.equal(data.summary, normalizeMaster(raw)); assert.equal(calls(), 0);
});

const editRequest = (id, cookie, summary, expectedSummary = report.summary, origin = base) => new Request(`${base}/api/live/events/${id}/report`, { method: 'PATCH', headers: { Cookie: cookie, Origin: origin }, body: JSON.stringify({ summary, expectedSummary }) });
test('editorial revisions require viewer authorization, preserve provenance, and clear the master without inference', async () => {
  const { env, storage, calls } = setup(); const id = 'c'.repeat(64), cookie = await signIn(env);
  await storage.put(`event:${id}`, { ...metadata, reportStatus: 'ready', report }); await storage.put('master', { summary: 'Old synthesis' });
  const summary = 'A person sits at a desk.';
  assert.equal((await cameraRoute(editRequest(id, '', summary), env)).status, 401);
  assert.equal((await cameraRoute(editRequest(id, cookie, summary, report.summary, 'https://other.example'), env)).status, 403);
  assert.equal((await cameraRoute(editRequest(id, cookie, summary), env)).status, 200);
  const saved = (await storage.get(`event:${id}`)).report;
  assert.equal(saved.summary, summary); assert.equal(saved.previousSummary, report.summary); assert.match(saved.provenance, /edited for clarity/);
  assert.equal(saved.reviewed, undefined); assert.equal(await storage.get('master'), undefined); assert.equal(calls(), 0);
});
test('invalid and stale report edits cannot overwrite the saved report', async () => {
  const { env, storage } = setup(); const id = 'd'.repeat(64), cookie = await signIn(env);
  await storage.put(`event:${id}`, { ...metadata, reportStatus: 'ready', report });
  assert.equal((await cameraRoute(editRequest(id, cookie, 'Too short'), env)).status, 400);
  assert.equal((await cameraRoute(editRequest(id, cookie, 'A person sits at a desk.', 'Outdated source'), env)).status, 409);
  assert.equal((await storage.get(`event:${id}`)).report.summary, report.summary);
});
test('editing a deleted event cannot restore it or consume inference budget', async () => {
  const { env, storage, calls } = setup(); const id = 'e'.repeat(64), cookie = await signIn(env);
  await storage.put(`event:${id}`, { ...metadata, chunkCount: 0, reportStatus: 'ready', report });
  await cameraRoute(mutate(`events/${id}`, cookie, 'DELETE'), env);
  assert.equal((await cameraRoute(editRequest(id, cookie, 'A person sits at a desk.'), env)).status, 404);
  assert.equal(await storage.get(`event:${id}`), undefined); assert.equal(calls(), 0);
});


test('archive pagination retains all clips while master sources use only the latest five', async () => {
  const {env,storage}=setup();
  for(let n=0;n<123;n++) {
    const id=n.toString(16).padStart(64,'0');
    await storage.put(`event:${id}`,{...metadata,id,timestamp:new Date(Date.UTC(2026,9,23,0,n)).toISOString(),reportStatus:'ready',report,reportDraft:'private diagnostic'});
  }
  const cookie=await signIn(env); const seen=[]; let cursor=null;
  do {
    const page=await (await cameraRoute(getPrivate('events'+(cursor?'?cursor='+encodeURIComponent(cursor):''),cookie),env)).json();
    assert.ok(page.events.length<=50); assert.ok(page.events.every(e=>!('reportDraft' in e)));
    seen.push(...page.events); cursor=page.nextCursor;
  } while(cursor);
  assert.equal(seen.length,123); assert.equal(new Set(seen.map(e=>e.id)).size,123);
  assert.ok(seen.every((e,n)=>!n||e.timestamp<=seen[n-1].timestamp));
  const master=await (await cameraRoute(getPrivate('master',cookie),env)).json();
  assert.deepEqual(master.sources.map(e=>e.id),seen.slice(0,5).reverse().map(e=>e.id));
  const status=await (await cameraRoute(getPrivate('status',cookie),env)).json(); assert.equal(status.stored,123);
});
test('daily AI allowance queues reports without blocking storage and resumes after reset', async () => {
  const {env,storage,calls}=setup();
  await storage.put('event-budget',{day:new Date().toISOString().slice(0,10),used:LIMITS.eventCalls-2});
  const responses=await Promise.all(Array.from({length:7},(_,n)=>cameraRoute(upload(env,n),env)));
  assert.ok(responses.every(r=>r.status===201)); assert.equal(calls(),2);
  const cookie=await signIn(env);
  let status=await (await cameraRoute(getPrivate('status',cookie),env)).json();
  assert.equal(status.stored,7); assert.equal(status.queued,5); assert.equal(status.aiRemaining,0);
  const process=()=>cameraRoute(new Request(base+'/api/live/reports/process',{method:'POST',headers:{Authorization:`Bearer ${env.CAMERA_INGEST_KEY}`}}),env);
  assert.equal((await (await process()).json()).processed,false); assert.equal(calls(),2);
  await storage.put('event-budget',{day:'2000-01-01',used:LIMITS.eventCalls});
  await Promise.all([process(),process(),process()]);
  status=await (await cameraRoute(getPrivate('status',cookie),env)).json();
  assert.ok(status.aiUsed >= 1 && status.aiUsed <= 3); assert.equal(status.queued,5-status.aiUsed); assert.equal(status.reports,2+status.aiUsed); assert.equal(calls(),2+status.aiUsed);
  assert.equal((await cameraRoute(mutate('reports/process',cookie),env)).status,401);
});
test('storage exhaustion never evicts clips and deletion releases the reserved bytes', async () => {
  const {env,storage,calls}=setup(); const cookie=await signIn(env);
  const {id}=await (await cameraRoute(upload(env),env)).json();
  const archive=await storage.get('archive'); const originalBytes=archive.bytes;
  await storage.put('archive',{...archive,bytes:LIMITS.storageBytes});
  const denied=await cameraRoute(upload(env,2),env);
  assert.equal(denied.status,507); assert.equal((await denied.json()).code,'storage_full'); assert.equal(calls(),1);
  assert.ok(await storage.get(`event:${id}`));
  await cameraRoute(mutate(`events/${id}`,cookie,'DELETE'),env);
  assert.equal((await storage.get('archive')).bytes,LIMITS.storageBytes-originalBytes);
  assert.equal((await cameraRoute(upload(env,2),env)).status,201);
  assert.equal((await (await cameraRoute(upload(env),env)).json()).deleted,true);
});

const reanalyze = async (env, n = 0, meta = metadata) => {
  const original = upload(env, n, meta);
  return new Request(base + '/api/live/reports/reanalyze', { method: 'POST', headers: original.headers, body: await original.blob() });
};
test('concise actions retain gestures and setting, remove boilerplate, and reject sample narration', () => {
  assert.equal(conciseActivity('The image shows a person raising one hand in a room with tables and chairs.\n\nNote: This was captured by a camera.'), 'A person is raising one hand in a room with tables and chairs.');
  assert.equal(conciseActivity('A person raises one hand near a table. A person raises one hand near a table. Another person remains seated. An unfinished'), 'A person raises one hand near a table. Another person remains seated.');
  assert.throws(() => conciseActivity('In the first sample, a person picks up a parcel. In the second sample, they leave.'));
  assert.throws(() => conciseActivity('words '.repeat(100)));
  assert.equal(conciseActivity('A series of security footage frames, capturing a person sitting at a desk.'), 'A person is sitting at a desk.');
  assert.equal(conciseActivity('A series of security footage stills taken from inside what appears to be an office building, with no discernible actions taking place.'), 'No clear action is visible inside what appears to be an office building.');
});
test('event inference carries exact image bytes and applies the cabinet context only at the front door', async () => {
  const inputs = [];
  const {env} = setup({AI: {async run(model, input) {
    assert.equal(input.image, 'data:image/jpeg;base64,/9j/2Q==');
    assert.ok(input.messages.every(m => typeof m.content === 'string'));
    inputs.push(input.messages.map(message => message.content).join(' '));
    return {response: inputs.length === 1 ? 'A delivery person places a package inside ParcelSentinel.' : report.summary};
  }}});
  assert.equal((await (await cameraRoute(upload(env),env)).json()).reportStatus, 'ready');
  assert.equal((await (await cameraRoute(upload(env, 1, { ...metadata, camera: 'Side Yard' }),env)).json()).reportStatus, 'ready');
  assert.match(inputs[0], /Front Door camera/);
  assert.match(inputs[0], /wooden cabinet is ParcelSentinel and its keypad is on top/);
  assert.match(inputs[0], /Follow the person's hands and any package/);
  assert.match(inputs[0], /a delivery, removal, or other motion as observed/);
  assert.match(inputs[0], /walk-by with no contact/);
  assert.match(inputs[0], /while the visible keypad stays untouched/);
  assert.match(inputs[1], /action or gesture/);
  assert.doesNotMatch(inputs[1], /ParcelSentinel|Front Door/);
});
test('front-door alerts require supported tampering or three minutes of denied keypad attempts', async () => {
  let response = '**Passerby:** A person walks past ParcelSentinel and continues down the path.';
  let modelCalls = 0;
  let records = [];
  const {env, object} = setup({ DEVICE_INGEST_KEY: 'd'.repeat(32), AI: {
    async run() { modelCalls++; return {response}; }
  } });
  env.CAMERA_EVENTS = { idFromName: name => name, get: name =>
    name === 'device-events-v1' ? { fetch: () => Response.json({events: records}) } : object };
  const cookie = await signIn(env);
  const reportFor = async id => {
    const {events} = await (await cameraRoute(getPrivate('events',cookie),env)).json();
    return events.find(event => event.id === id).report;
  };
  async function generate(text, n) {
    response = text;
    const {id, reportStatus} = await (await cameraRoute(upload(env,n),env)).json();
    assert.equal(reportStatus, 'ready');
    return id;
  }

  const passerby = await generate(response, 0);
  assert.match((await reportFor(passerby)).summary, /^Passerby:/);
  const tampering = await generate('Tampering [2, 8]: A person repeatedly pulls on the cabinet handle.', 1);
  assert.match((await reportFor(tampering)).summary, /^THIEF! Possible tampering[.]/);
  const unsupported = await generate('Tampering [2, 3]: A person reaches toward the cabinet handle.', 2);
  assert.match((await reportFor(unsupported)).summary, /^Cabinet interaction:/);
  const rawAlert = await generate('THIEF! A person stands beside ParcelSentinel and looks at the door.', 3);
  assert.doesNotMatch((await reportFor(rawAlert)).summary, /^THIEF!/);

  const keypad = await generate('Keypad activity: A person presses buttons on the top keypad.', 4);
  const origin = Date.parse(metadata.timestamp);
  const denial = (seconds, kind = 'access_denied') => ({
    occurred_at: new Date(origin + seconds * 1000).toISOString(), kind, boot_id: 'test-boot', sequence: seconds
  });
  records = [0, 60, 120, 179].map(seconds => denial(seconds));
  assert.match((await reportFor(keypad)).summary, /^Keypad activity:/);
  records = [0, 60, 120, 180].map(seconds => denial(seconds)).concat(denial(150, 'access_granted'));
  assert.match((await reportFor(keypad)).summary, /^Keypad activity:/);
  records = [0, 60, 120, 180].map(seconds => denial(seconds));
  assert.match((await reportFor(keypad)).summary, /^THIEF! Possible tampering[.]/);
  assert.match((await reportFor(keypad)).alertEvidence, /180 seconds/);
  assert.equal(modelCalls, 5);

  const delivery = await generate('A delivery person opens ParcelSentinel and places a package inside.', 5);
  assert.equal((await reportFor(delivery)).summary, response);
});
test('reanalysis requires ingestion auth, preserves video, and runs once per version', async () => {
  const {env,storage,calls} = setup(); const cookie = await signIn(env);
  const {id} = await (await cameraRoute(upload(env),env)).json();
  const old = await storage.get(`event:${id}`); old.analysisVersion = 'old'; await storage.put(`event:${id}`,old);
  const bad = await reanalyze(env); bad.headers.delete('Authorization'); bad.headers.set('Cookie',cookie);
  assert.equal((await cameraRoute(bad,env)).status,401);
  const original = await storage.get(`video:${id}:0`);
  await Promise.all([cameraRoute(await reanalyze(env),env),cameraRoute(await reanalyze(env),env)]);
  assert.equal(calls(),2); assert.equal(await storage.get('count'),1);
  assert.deepEqual(await storage.get(`video:${id}:0`),original);
  assert.equal((await storage.get(`event:${id}`)).analysisVersion,REPORT_STYLE);
  const archive=await storage.get('archive'); assert.equal(archive.stored,1); assert.equal(archive.ready,1); assert.equal(archive.queued,0);
  await cameraRoute(mutate(`events/${id}`,cookie,'DELETE'),env);
  assert.equal((await (await cameraRoute(await reanalyze(env),env)).json()).deleted,true);
  assert.equal((await (await cameraRoute(await reanalyze(env,99),env)).json()).missing,true);
  assert.equal(calls(),2); assert.equal((await storage.get('archive')).stored,0);
});
test('an ingestion-authorized recovery can retry a failed Front Door report once', async () => {
  let attempts = 0;
  const {env} = setup({AI: {async run(model, input) {
    attempts++;
    if (attempts === 1) return {response: 'No complete evidence in this response'};
    assert.match(input.messages[1].content, /What clear physical action is visible/);
    return {response: 'No clear cabinet activity is visible.'};
  }}});
  const first = await (await cameraRoute(upload(env),env)).json();
  assert.equal(first.reportStatus, 'failed');
  const retry = async () => {
    const request = await reanalyze(env);
    request.headers.set('Prefer', 'retry-failed-report');
    return (await cameraRoute(request,env)).json();
  };
  assert.equal((await retry()).reportStatus, 'ready');
  assert.equal((await retry()).duplicate, true);
  assert.equal(attempts, 2);
});
test('failed recovery saves an explicitly inconclusive camera report', async () => {
  const {env} = setup({AI: {async run() { return {response: 'incomplete'}; }}});
  const first = await (await cameraRoute(upload(env),env)).json();
  assert.equal(first.reportStatus, 'failed');
  const retry = await reanalyze(env);
  retry.headers.set('Prefer', 'retry-failed-report');
  const result = await (await cameraRoute(retry,env)).json();
  assert.equal(result.reportStatus, 'ready');
  assert.equal(result.inconclusive, true);
  const cookie = await signIn(env);
  const {events} = await (await cameraRoute(getPrivate('events',cookie),env)).json();
  assert.equal(events[0].report.format, 'inconclusive');
  assert.doesNotMatch(events[0].report.summary, /THIEF/);
});
test('reanalysis respects daily budget and deletion while inference runs', async () => {
  const {env,storage} = setup(); const cookie = await signIn(env);
  const {id} = await (await cameraRoute(upload(env),env)).json();
  const old=await storage.get(`event:${id}`); old.analysisVersion='old'; await storage.put(`event:${id}`,old);
  await storage.put('event-budget',{day:new Date().toISOString().slice(0,10),used:LIMITS.eventCalls});
  await cameraRoute(await reanalyze(env),env);
  assert.equal((await storage.get(`event:${id}`)).reportStatus,'queued');
  assert.equal((await storage.get('archive')).ready,0); assert.equal((await storage.get('archive')).queued,1);
  let release,started; const begun=new Promise(r=>started=r);
  env.AI={async run(){started();await new Promise(r=>release=r);return {response:report.summary};}};
  await storage.put('event-budget',{day:new Date().toISOString().slice(0,10),used:0});
  const pending=env.CAMERA_EVENTS.get().generateEvent(id); await begun;
  await cameraRoute(mutate(`events/${id}`,cookie,'DELETE'),env); release(); await pending;
  assert.equal(await storage.get(`event:${id}`),undefined); assert.equal((await storage.get('archive')).ready,0);
});
