'use strict';
const $ = selector => document.querySelector(selector);
let loading = false;
let renderedEvents = '';
function message(text) { $('#message').textContent = text; }
function loggedIn(value) { $('#login').hidden = value; $('#workspace').hidden = !value; $('#logout').hidden = !value; if (!value) { $('#events').replaceChildren(); renderedEvents = ''; } }
async function api(path, options) {
  const response = await fetch(`/api/live/${path}`, { cache: 'no-store', ...options });
  const body = response.status === 204 ? {} : await response.json();
  if (!response.ok) { if (response.status === 401) loggedIn(false); const error = new Error(body.error || 'The workspace could not be reached.'); error.status = response.status; throw error; }
  return body;
}
function render(event) {
  const fragment = $('#event-template').content.cloneNode(true);
  const get = selector => fragment.querySelector(selector);
  get('.camera').textContent = event.camera;
  get('.time').textContent = new Date(event.timestamp).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'medium' });
  // IDs originate from a server digest; do not let arbitrary data form a media URL.
  if (!/^[a-f0-9]{64}$/.test(event.id)) return document.createDocumentFragment();
  get('video').src = `/api/live/events/${event.id}/video`;
  get('.frames').src = `/api/live/events/${event.id}/frames`;
  get('.duration').textContent = `Original clip · ${event.durationSeconds.toFixed(1)} seconds · ${(event.bytes / 1024 / 1024).toFixed(1)} MB`;
  const statuses = { pending: 'The clip is saved. Its report is being prepared.', not_configured: 'The clip is saved. AI reporting was disabled when it arrived.', failed: event.reportError || 'The clip is saved, but its report could not be generated.' };
  const report = event.reportStatus === 'ready' ? event.report : null;
  get('.summary').textContent = report?.summary || statuses[event.reportStatus] || 'Report unavailable.';
  if (report) {
    for (const observation of report.observations) {
      const item = document.createElement('li');
      item.textContent = `${observation.atSeconds}s — ${observation.description}`;
      get('.observations').append(item);
    }
    for (const uncertainty of report.uncertainties) { const item = document.createElement('li'); item.textContent = uncertainty; get('.uncertainties').append(item); }
    get('.provenance').textContent = `${report.provenance} · AI interpretation, not yet reviewed · Sample times: ${event.frameSeconds.join(', ')}s. No audio, sensor, or access evidence supplied.`;
    const download = get('.download'); download.hidden = false;
    download.addEventListener('click', () => {
      const content = [`ParcelSentinel camera event`, `${event.camera} | ${event.timestamp}`, `Camera detector: ${event.detection}`, `Original clip: ${event.durationSeconds}s`, `AI interpretation (${report.model}; not reviewed)`, report.summary, ...report.observations.map(o => `${o.atSeconds}s: ${o.description}`), 'Limitations:', ...report.uncertainties, `Sampled frames: ${event.frameSeconds.join(', ')}s. No audio, sensor, or access evidence supplied.`].join('\n\n');
      const url = URL.createObjectURL(new Blob([content], { type: 'text/plain;charset=utf-8' }));
      const link = document.createElement('a'); link.href = url; link.download = `camera-event-${event.id.slice(0, 12)}.txt`; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
  }
  return fragment;
}
async function refresh(quiet = false) {
  if (loading) return;
  loading = true; $('#refresh').disabled = true;
  try {
    const [status, data] = await Promise.all([api('status'), api('events')]);
    loggedIn(true);
    $('#budget').textContent = `${status.accepted} of ${status.limit} pilot events saved · ${status.remaining} ${status.remaining === 1 ? 'slot' : 'slots'} remaining · Ingestion ${status.ingestionEnabled ? 'enabled' : 'paused'} · AI ${status.aiEnabled ? 'enabled' : 'paused'}`;
    // Avoid resetting a playing video on automatic refresh.
    const playing = [...document.querySelectorAll('video')].some(v => !v.paused);
    const version = JSON.stringify(data.events);
    if (!quiet || (!playing && version !== renderedEvents)) {
      $('#events').replaceChildren(...data.events.map(render));
      renderedEvents = version;
      if (!data.events.length) { const empty = document.createElement('p'); empty.className = 'card'; empty.textContent = 'No camera events yet. New clips appear here when the camera bridge is running.'; $('#events').append(empty); }
    }
    message('');
  } catch (error) { if (!quiet || error.status !== 401) message(error.message); }
  finally { loading = false; $('#refresh').disabled = false; }
}
$('#login-form').addEventListener('submit', async event => {
  event.preventDefault(); const button = event.submitter; button.disabled = true;
  try { await api('session', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ key: $('#key').value }) }); $('#key').value = ''; await refresh(); }
  catch (error) { message(error.message); }
  finally { button.disabled = false; }
});
$('#logout').addEventListener('click', async () => { try { await api('session', { method: 'DELETE' }); loggedIn(false); message('Signed out.'); } catch (error) { message(error.message); } });
$('#refresh').addEventListener('click', () => refresh());
setInterval(() => { if (!document.hidden && !$('#workspace').hidden) refresh(true); }, 30000);
refresh(true);
