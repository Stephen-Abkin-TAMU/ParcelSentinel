import { session } from './auth.js';
import { readLimited, sameSecret } from './http.js';

const json = (body, status = 200) => Response.json(body, { status, headers: { 'Cache-Control': 'no-store' } });
const id = value => typeof value === 'string' && /^[a-f0-9]{32}$/.test(value);
const SNAPSHOT_AGE_MS = 75_000;
const DOOR_WINDOWS_LIMIT = 32;
const DEVICE_EVENTS_PATH = '/api/device/events';
const PACKAGE_SIGNAL_KEY = 'device-package-signal';
// Device telemetry lives in its own Durable Object instance on the camera binding.
export const deviceObject = env => env.CAMERA_EVENTS.get(env.CAMERA_EVENTS.idFromName('device-events-v1'));
const packageSignals = new Set(['package_placed', 'package_removed', 'link_lost', 'link_restored']);
const TIMESTAMP = /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/;
const fields = {
  access_granted: ['purpose'], access_denied: ['reason'], unlock_result: ['confirmed', 'duration_s'],
  door_opened: [], door_closed: [], package_placed: ['weight_g'], package_removed: ['weight_g'],
  latch_unlocked: [], latch_locked: [], tamper_detected: [], tamper_cleared: [], link_lost: [], link_restored: [],
};
export function validateEvent(e) {
  if (!e || !id(e.event_id) || !id(e.boot_id) || e.schema_version !== 1 ||
      !Number.isSafeInteger(e.sequence) || e.sequence < 1 || !Number.isFinite(e.monotonic_s) || e.monotonic_s < 0 ||
      typeof e.occurred_at !== 'string' || !/T.*(?:Z|[+-]\d\d:\d\d)$/.test(e.occurred_at) ||
      !Number.isFinite(Date.parse(e.occurred_at)) || !Object.hasOwn(fields, e.kind) ||
      !e.data || typeof e.data !== 'object' || Array.isArray(e.data)) throw new Error('Invalid device event');
  if (Object.keys(e).some(k => !['event_id','boot_id','schema_version','sequence','monotonic_s','occurred_at','kind','data'].includes(k)) ||
      Object.keys(e.data).some(k => !fields[e.kind].includes(k))) throw new Error('Unexpected fields');
  const data = {};
  for (const key of fields[e.kind]) {
    const value = e.data[key];
    if (value === undefined && key === 'weight_g') continue;
    if (key === 'purpose' && !['delivery', 'retrieval'].includes(value)) throw new Error('Invalid purpose');
    if (key === 'reason' && !['locked_out','bad_format','unknown','revoked','used_up','expired','wrong_state'].includes(value)) throw new Error('Invalid reason');
    if (key === 'confirmed' && typeof value !== 'boolean') throw new Error('Invalid confirmation');
    if (['weight_g', 'duration_s'].includes(key) && (!Number.isFinite(value) || Math.abs(value) > 1e7 || (key === 'duration_s' && (value < 0 || value > 10)))) throw new Error('Invalid measurement');
    data[key] = value;
  }
  return { event_id: e.event_id, boot_id: e.boot_id, schema_version: 1, sequence: e.sequence,
    monotonic_s: e.monotonic_s, occurred_at: e.occurred_at, kind: e.kind, data };
}

function validateSnapshot(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value) ||
      Object.keys(value).some(key => !['measured_at', 'package_present', 'total_load_g', 'package_weight_g'].includes(key))) {
    throw new Error('Invalid load snapshot');
  }
  const { measured_at, package_present, total_load_g, package_weight_g = null } = value;
  const measured = typeof measured_at === 'string' && TIMESTAMP.test(measured_at) ? Date.parse(measured_at) : NaN;
  if (!Number.isFinite(measured) || measured > Date.now() + 30_000 || typeof package_present !== 'boolean' ||
      !Number.isFinite(total_load_g) || Math.abs(total_load_g) > 1e7 ||
      (package_weight_g !== null && (!package_present || !Number.isFinite(package_weight_g) || package_weight_g < 0 || package_weight_g > 1e7))) {
    throw new Error('Invalid load reading');
  }
  return { measured_at: new Date(measured).toISOString(), package_present, total_load_g, package_weight_g };
}
function validateClosedWindow(value) {
  if (!value || typeof value !== 'object' || Object.keys(value).length !== 2 ||
      ![value.from, value.through].every(time => typeof time === 'string' && TIMESTAMP.test(time))) {
    throw new Error('Invalid closed-door window');
  }
  const from = Date.parse(value.from), through = Date.parse(value.through);
  if (!Number.isFinite(from) || !Number.isFinite(through) || from > through || through > Date.now()) {
    throw new Error('Closed-door coverage must describe an observed interval');
  }
  return { from, through };
}

function latestPackageSignal(events, latest) {
  for (const event of events) {
    if (!packageSignals.has(event.kind)) continue;
    if (!latest) {
      latest = event;
      continue;
    }
    const order = Date.parse(event.occurred_at) - Date.parse(latest.occurred_at);
    const tie = event.boot_id.localeCompare(latest.boot_id) || event.sequence - latest.sequence ||
      event.event_id.localeCompare(latest.event_id);
    if (order > 0 || (order === 0 && tie > 0)) latest = event;
  }
  return latest;
}

export async function deviceRoute(request, env) {
  const url = new URL(request.url);
  if (!url.pathname.startsWith('/api/device/')) return null;
  if (url.pathname !== DEVICE_EVENTS_PATH) return json({ error: 'Not found' }, 404);
  if (!['GET', 'POST'].includes(request.method)) return json({ error: 'Method not allowed' }, 405);
  if (request.method === 'POST') {
    if (typeof env.DEVICE_INGEST_KEY !== 'string' || env.DEVICE_INGEST_KEY.length < 32) return json({ error: 'Device uploads are not configured' }, 503);
    const supplied = request.headers.get('Authorization') || '';
    if (!await sameSecret(supplied, `Bearer ${env.DEVICE_INGEST_KEY}`)) return json({ error: 'Device credential required' }, 401);
  } else if (!await session(request, env)) return json({ error: 'Sign in required' }, 401);
  if (!env.CAMERA_EVENTS) return json({ error: 'Storage unavailable' }, 503);
  return deviceObject(env).fetch(request);
}

export async function deviceStorage(request, storage) {
  if (request.method === 'GET') {
    const [entries, snapshot, previousSignal, lastUpload, stored] = await Promise.all([
      storage.list({ prefix: 'device-index:', limit: 50 }), storage.get('device-load-snapshot'),
      storage.get(PACKAGE_SIGNAL_KEY),
      storage.get('device-last-upload'), storage.get('device-count')
    ]);
    const events = [...entries.values()];
    const signal = latestPackageSignal(events, previousSignal);
    return json({ events, lastUpload: lastUpload || null, stored: stored || 0, capacity: 100000,
      packageSignal: signal ? { kind: signal.kind, occurred_at: signal.occurred_at } : null,
      load: snapshot
        ? { ...snapshot, stale: Date.now() - Date.parse(snapshot.measured_at) >= SNAPSHOT_AGE_MS }
        : null });
  }
  let events, snapshot, closedWindow;
  try {
    const batch = JSON.parse(await (await readLimited(request, 65536)).text());
    if (!Array.isArray(batch?.events) || batch.events.length > 50 || Object.keys(batch).some(k => !['events', 'load', 'door_closed_window'].includes(k))) throw new Error('Invalid batch');
    events = batch.events.map(validateEvent);
    if (Object.hasOwn(batch, 'load')) snapshot = validateSnapshot(batch.load);
    if (Object.hasOwn(batch, 'door_closed_window')) closedWindow = validateClosedWindow(batch.door_closed_window);
    if (new Set(events.map(e => e.event_id)).size !== events.length) throw new Error('Repeated event ID in batch');
  } catch (error) { return json({ error: error.message }, 400); }
  return storage.transaction(async tx => {
    let count = await tx.get('device-count') || 0;
    const fresh = [];
    for (const event of events) {
      const previous = await tx.get(`device-id:${event.event_id}`);
      if (previous && previous !== JSON.stringify(event)) return json({ error: 'Conflicting event ID' }, 409);
      if (!previous) fresh.push(event);
    }
    if (count + fresh.length > 100000) return json({ error: 'Device archive full; uploads paused' }, 507);
    if (fresh.length) {
      const saved = await tx.get(PACKAGE_SIGNAL_KEY);
      const previous = saved ||
        latestPackageSignal((await tx.list({ prefix: 'device-index:', limit: 50 })).values());
      const latest = latestPackageSignal(fresh, previous);
      if (latest && latest !== saved) await tx.put(PACKAGE_SIGNAL_KEY, latest);
    }
    for (const event of fresh) {
      count++;
      await tx.put(`device-id:${event.event_id}`, JSON.stringify(event));
      await tx.put(`device-index:${String(1000000000 - count).padStart(10, '0')}`, { ...event, received_at: new Date().toISOString() });
    }
    if (snapshot) {
      const previous = await tx.get('device-load-snapshot');
      if (!previous || snapshot.measured_at > previous.measured_at) await tx.put('device-load-snapshot', snapshot);
    }
    if (closedWindow) {
      const windows = await tx.get('device-closed-door-windows') || [];
      const previous = windows.find(window => window.from === closedWindow.from);
      if (previous) previous.through = Math.max(previous.through, closedWindow.through);
      else windows.push(closedWindow);
      windows.sort((a, b) => b.through - a.through);
      await tx.put('device-closed-door-windows', windows.slice(0, DOOR_WINDOWS_LIMIT));
    }
    await tx.put('device-count', count);
    await tx.put('device-last-upload', new Date().toISOString());
    return json({ accepted: events.map(e => e.event_id) });
  });
}
