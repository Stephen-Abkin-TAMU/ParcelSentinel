import test from 'node:test';
import assert from 'node:assert/strict';
import { deviceRoute, deviceStorage, validateEvent } from '../src/device.js';
import { issueSession, ALLOWED_EMAIL } from '../src/auth.js';
const url = 'https://box.example/api/device/events';
const event = { event_id: 'a'.repeat(32), boot_id: 'b'.repeat(32), schema_version: 1,
  sequence: 1, monotonic_s: 1, occurred_at: '2026-11-16T12:00:00+00:00', kind: 'door_opened', data: {} };
class Storage {
  map = new Map(); tail = Promise.resolve();
  async get(k) { return structuredClone(this.map.get(k)); }
  async put(k,v) { this.map.set(k, structuredClone(v)); }
  async list({prefix,limit}) { return new Map([...this.map].filter(([k]) => k.startsWith(prefix)).sort(([a],[b]) => a.localeCompare(b)).slice(0,limit)); }
  transaction(fn) { const p = this.tail.then(() => fn(this)); this.tail = p.catch(() => {}); return p; }
}
const post = events => new Request(url, {method:'POST',body:JSON.stringify({events})});
test('device API separates viewer and device credentials; no control routes', async () => {
  const env = { DEVICE_INGEST_KEY: 'd'.repeat(40), SESSION_SECRET: 's'.repeat(40), GOOGLE_CLIENT_ID:'123-test.apps.googleusercontent.com',
    CAMERA_EVENTS: { idFromName: () => 'device', get: () => ({fetch: () => new Response('{}')}) } };
  assert.equal((await deviceRoute(post([event]),env)).status,401);
  const req = post([event]); req.headers.set('Authorization',`Bearer ${env.DEVICE_INGEST_KEY}`);
  assert.equal((await deviceRoute(req,env)).status,200);
  assert.equal((await deviceRoute(new Request(url,{headers:req.headers}),env)).status,401);
  const cookie = (await issueSession({email:ALLOWED_EMAIL,sub:'test'},env,'https://box.example')).split(';')[0];
  assert.equal((await deviceRoute(new Request(url,{headers:{Cookie:cookie}}),env)).status,200);
  const viewerPost = post([event]); viewerPost.headers.set('Cookie',cookie);
  assert.equal((await deviceRoute(viewerPost,env)).status,401);
  assert.equal((await deviceRoute(new Request('https://box.example/api/device/unlock',{method:'POST'}),env)).status,404);
});
test('concurrent retries are deduplicated and conflicting IDs rejected', async () => {
  const storage = new Storage();
  await Promise.all([deviceStorage(post([event]),storage),deviceStorage(post([event]),storage)]);
  assert.equal(await storage.get('device-count'),1);
  const conflict = {...event,kind:'door_closed'};
  assert.equal((await deviceStorage(post([conflict]),storage)).status,409);
  const result = await (await deviceStorage(new Request(url),storage)).json();
  assert.equal(result.events.length,1); assert.equal(result.events[0].kind,'door_opened');
});
test('rejects PINs, unknown fields, oversized batches and invalid measurements', async () => {
  assert.throws(() => validateEvent({...event,data:{pin:'123456'}}));
  assert.throws(() => validateEvent({...event,kind:'pin_entered'}));
  assert.throws(() => validateEvent({...event,kind:'unlock_result',data:{confirmed:true,duration_s:-1}}));
  const storage = new Storage();
  assert.equal((await deviceStorage(post(Array(51).fill(event)),storage)).status,400);
  assert.equal((await deviceStorage(new Request(url,{method:'POST',body:'x'.repeat(65537)}),storage)).status,400);
});
test('archive full preserves history; retries of stored records still succeed', async () => {
  const storage = new Storage(); await deviceStorage(post([event]),storage);
  await storage.put('device-count',100000);
  assert.equal((await deviceStorage(post([{...event,event_id:'c'.repeat(32)}]),storage)).status,507);
  assert.equal((await deviceStorage(post([event]),storage)).status,200);
});
test('empty heartbeat does not create an event', async () => {
  const storage = new Storage(); await deviceStorage(post([]),storage);
  assert.equal(await storage.get('device-count'),0);
  assert.ok(await storage.get('device-last-upload'));
});
test('closed-door coverage is strictly observed and preserves gaps between windows', async () => {
  const storage = new Storage();
  const send = (from, through) => deviceStorage(new Request(url, {
    method: 'POST', body: JSON.stringify({ events: [], door_closed_window: {
      from: new Date(from).toISOString(), through: new Date(through).toISOString()
    } })
  }), storage);
  const now = Date.now();
  assert.equal((await send(now - 5000, now + 30_000)).status,400);
  assert.equal((await send(now - 500, now - 1000)).status,400);
  assert.equal((await send(now - 120_000, now - 80_000)).status,200);
  assert.equal((await send(now - 120_000, now - 75_000)).status,200);
  assert.equal((await send(now - 60_000, now - 1000)).status,200);
  assert.deepEqual(await storage.get('device-closed-door-windows'), [
    { from: now - 60_000, through: now - 1000 },
    { from: now - 120_000, through: now - 75_000 },
  ]);
  assert.equal(await storage.get('device-count'),0);
});
test('cabinet readings remain separate from event history and stale retries cannot replace them', async () => {
  const storage = new Storage();
  const read = async () => (await deviceStorage(new Request(url), storage)).json();
  const postLoad = load => deviceStorage(new Request(url, {
    method: 'POST', body: JSON.stringify({ events: [], load }),
  }), storage);
  assert.equal((await read()).load, null);
  const reading = { measured_at: new Date(Date.now() - 1000).toISOString(),
    package_present: true, package_weight_g: 550, total_load_g: 870 };
  assert.equal((await postLoad(reading)).status, 200);
  assert.deepEqual((await read()).load, { ...reading, stale: false });
  assert.equal((await read()).stored, 0);
  assert.equal((await postLoad({ ...reading, measured_at: '2025-01-01T00:00:00Z', total_load_g: 0 })).status, 200);
  assert.equal((await read()).load.total_load_g, 870);
  assert.equal((await postLoad({ ...reading, package_present: false })).status, 400);
  const empty = { measured_at: new Date().toISOString(), package_present: false, total_load_g: 0 };
  assert.equal((await postLoad(empty)).status, 200);
  assert.deepEqual((await read()).load, { ...empty, package_weight_g: null, stale: false });
  const disconnected = new Storage();
  await disconnected.put('device-load-snapshot', { ...empty, measured_at: '2025-01-01T00:00:00Z' });
  await deviceStorage(post([]), disconnected);
  assert.equal((await (await deviceStorage(new Request(url), disconnected)).json()).load.stale, true);
});
test('cabinet presence follows device event time and survives activity feed rollover', async () => {
  const storage = new Storage();
  const read = async () => (await deviceStorage(new Request(url), storage)).json();
  const occurred_at = new Date().toISOString();
  const placed = { ...event, occurred_at, kind: 'package_placed' };
  const removed = { ...placed, event_id: 'c'.repeat(32), sequence: 2, kind: 'package_removed' };
  await deviceStorage(post([removed]), storage);
  await deviceStorage(post([placed]), storage);
  await deviceStorage(post(Array.from({ length: 50 }, (_, i) => ({
    ...event, event_id: i.toString(16).padStart(32, '0'), sequence: i + 3, occurred_at
  }))), storage);
  const data = await read();
  assert.equal(data.events.some(row => row.kind.startsWith('package_')), false);
  assert.deepEqual(data.packageSignal, { kind: 'package_removed', occurred_at });
  await deviceStorage(post([{ ...placed, event_id: 'd'.repeat(32), sequence: 53, kind: 'link_lost' }]), storage);
  assert.equal((await read()).packageSignal.kind, 'link_lost');
});
test('device route rejects unknown subpaths with 404', async () => {
  const storage = new Storage();
  const env = { DEVICE_INGEST_KEY: 'd'.repeat(40), SESSION_SECRET: 's'.repeat(40), GOOGLE_CLIENT_ID: '123-test.apps.googleusercontent.com',
    CAMERA_EVENTS: { idFromName: () => 'device', get: () => ({ fetch: request => deviceStorage(request, storage) }) } };
  const origin = new URL(url).origin;
  const cookie = (await issueSession({ email: ALLOWED_EMAIL, sub: 'test' }, env, origin)).split(';')[0];
  const res = await deviceRoute(new Request(new URL('/api/device/unknown', origin), {
    method: 'PUT', headers: { Cookie: cookie, Origin: origin }, body: JSON.stringify({ state: 'present' })
  }), env);
  assert.equal(res.status, 404);
});
