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
