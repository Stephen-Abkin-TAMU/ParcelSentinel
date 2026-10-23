'use strict';
const $ = selector => document.querySelector(selector);
let loading = false;
let refreshAgain = false;
let revision = 0;
let renderedEvents = '';
let masterData = null;
let masterBusy = false;
let deleteTarget = null;
let deleting = false;
function message(text) { $('#message').textContent = text; }
function loggedIn(value) { $('#login').hidden = value; $('#workspace').hidden = !value; $('#logout').hidden = !value; if (!value) { revision++; $('#events').replaceChildren(); renderedEvents = ''; masterData = null; $('#master-summary').textContent = ''; $('#master-sources').replaceChildren(); $('#delete-dialog').close(); deleteTarget = null; } }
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
  get('.event').id = `event-${event.id}`;
  get('.delete').setAttribute('aria-label', `Delete clip from ${event.camera}, ${get('.time').textContent}`);
  get('.delete').addEventListener('click', () => {
    deleteTarget = event.id; $('#delete-target').textContent = `${event.camera} · ${new Date(event.timestamp).toLocaleString()}`;
    $('#delete-error').textContent = ''; $('#delete-dialog').showModal();
  });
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
      const content = [`ParcelSentinel camera event`, `${event.camera} | ${event.timestamp}`, `Camera detector: ${event.detection}`, `Original clip: ${event.durationSeconds}s`, `AI interpretation (${report.model}; not reviewed)`, ...(report.revisionSource ? [report.revisionSource] : []), report.summary, ...report.observations.map(o => `${o.atSeconds}s: ${o.description}`), 'Limitations:', ...report.uncertainties, `Sampled frames: ${event.frameSeconds.join(', ')}s. No audio, sensor, or access evidence supplied.`].join('\n\n');
      downloadText(content, `camera-event-${event.id.slice(0, 12)}.txt`);
    });
  }
  return fragment;
}
function downloadText(content, filename) {
  const url = URL.createObjectURL(new Blob([content], { type: 'text/plain;charset=utf-8' }));
  const link = document.createElement('a'); link.href = url; link.download = filename; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function renderMaster(data) {
  masterData = data;
  const ready = data.sources.filter(s => s.summary).length;
  $('#master-coverage').textContent = `${data.sources.length} of up to 5 latest saved videos · ${ready} event ${ready === 1 ? 'report' : 'reports'} available`;
  const states = { empty: 'No saved videos yet. The master report will summarize up to five when they arrive.', stale: 'Generate an overview of the latest saved videos.', pending: 'Preparing your master report…', failed: data.error || 'The master report could not be generated.' };
  $('#master-summary').textContent = data.status === 'ready' ? data.summary : states[data.status];
  $('#master-sources').replaceChildren(...data.sources.map(source => {
    const item = document.createElement('li'); const link = document.createElement('a');
    link.href = `#event-${source.id}`;
    link.textContent = `${new Date(source.timestamp).toLocaleString()} · ${source.camera}${source.summary ? '' : ' · report unavailable'}`;
    item.append(link); return item;
  }));
  const button = $('#generate-master');
  button.textContent = data.status === 'ready' ? 'Master report up to date' : data.status === 'pending' ? 'Generating…' : 'Generate master report';
  button.disabled = masterBusy || !data.enabled || !ready || !data.remaining || ['ready', 'pending', 'failed'].includes(data.status);
  $('#download-master').hidden = data.status !== 'ready';
  $('#master-provenance').textContent = data.status === 'ready' ? `${data.provenance} · AI synthesis, not yet reviewed · Generated ${new Date(data.generatedAt).toLocaleString()}` : !data.enabled ? 'AI reporting is paused.' : !data.remaining ? 'The pilot master-report limit has been reached.' : '';
}
$('#generate-master').addEventListener('click', async () => {
  masterBusy = true; $('#generate-master').disabled = true; $('#master-summary').textContent = 'Preparing your master report…';
  try { renderMaster(await api('master', { method: 'POST' })); }
  catch (error) { message(error.message); }
  finally { masterBusy = false; if (masterData) renderMaster(masterData); }
});
$('#download-master').addEventListener('click', () => {
  if (masterData?.status !== 'ready') return;
  downloadText(['ParcelSentinel master report', 'Latest saved videos, oldest to newest', masterData.summary,
    ...masterData.sources.map(s => `${s.timestamp} | ${s.camera} | ${s.summary ? 'Event report included' : 'Report unavailable'} | ${location.origin}/live/#event-${s.id}`),
    `AI synthesis of existing sampled-frame reports (${masterData.model}); not reviewed. Full videos were not reanalyzed. No audio, sensor, lock, or access evidence supplied.`].join('\n\n'), 'camera-master-report.txt');
});
$('#cancel-delete').addEventListener('click', () => { if (!deleting) $('#delete-dialog').close(); });
$('#delete-dialog').addEventListener('cancel', event => { if (deleting) event.preventDefault(); });
$('#confirm-delete').addEventListener('click', async () => {
  if (!deleteTarget || deleting) return;
  deleting = true; $('#confirm-delete').disabled = true; $('#cancel-delete').disabled = true;
  try {
    await api(`events/${deleteTarget}`, { method: 'DELETE' });
    revision++; document.getElementById(`event-${deleteTarget}`)?.remove(); renderedEvents = '';
    $('#delete-dialog').close(); deleteTarget = null;
    // Clear locally cached text immediately, before the follow-up network refresh.
    masterData = null; $('#master-summary').textContent = 'The clip was deleted. Generate an updated master report.';
    $('#master-sources').replaceChildren(); $('#master-provenance').textContent = ''; $('#download-master').hidden = true;
    await refresh(); message('Clip and website report deleted. Gmail and Mac copies are unchanged.');
  } catch (error) { $('#delete-error').textContent = error.message; }
  finally { deleting = false; $('#confirm-delete').disabled = false; $('#cancel-delete').disabled = false; }
});
async function refresh(quiet = false) {
  if (quiet && $('#delete-dialog').open) return;
  if (loading) { if (!quiet) refreshAgain = true; return; }
  const startedAtRevision = revision;
  loading = true; $('#refresh').disabled = true;
  try {
    const [status, data, master] = await Promise.all([api('status'), api('events'), api('master')]);
    if (startedAtRevision !== revision) return;
    loggedIn(true);
    $('#budget').textContent = `${status.stored ?? data.events.length} ${(status.stored ?? data.events.length) === 1 ? 'video' : 'videos'} stored · ${status.accepted} of ${status.limit} pilot slots used · ${status.remaining} ${status.remaining === 1 ? 'slot' : 'slots'} remaining · Ingestion ${status.ingestionEnabled ? 'enabled' : 'paused'} · AI ${status.aiEnabled ? 'enabled' : 'paused'}`;
    if (!masterBusy) renderMaster(master);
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
  finally { loading = false; $('#refresh').disabled = false; if (refreshAgain) { refreshAgain = false; await refresh(); } }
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
