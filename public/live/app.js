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
let events = [];
let signInLoading = false;
let googleScript;
function message(text) { $('#message').textContent = text; }
function loggedIn(value) { document.body.classList.toggle('signed-in', value); $('#site-nav').hidden = !value; $('#login').hidden = value; $('#workspace').hidden = !value; $('#logout').hidden = !value; if (!value) { revision++; $('#events').replaceChildren(); renderedEvents = ''; masterData = null; $('#master-summary').textContent = ''; $('#master-sources').replaceChildren(); $('#delete-dialog').close(); deleteTarget = null; } }
async function api(path, options) {
  const response = await fetch(`/api/live/${path}`, { cache: 'no-store', ...options });
  const body = response.status === 204 ? {} : await response.json();
  if (!response.ok) { if (response.status === 401) { loggedIn(false); prepareSignIn(); } const error = new Error(body.error || 'The workspace could not be reached.'); error.status = response.status; throw error; }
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
  const startedAtRevision = revision;
  masterBusy = true; $('#generate-master').disabled = true; $('#master-summary').textContent = 'Preparing your master report…';
  try { const data = await api('master', { method: 'POST' }); if(startedAtRevision === revision) renderMaster(data); }
  catch (error) { message(error.message); }
  finally { masterBusy = false; if (masterData) renderMaster(masterData); }
});
$('#download-master').addEventListener('click', () => {
  if (masterData?.status !== 'ready') return;
  downloadText(['ParcelSentinel master report', 'Latest saved videos, oldest to newest', masterData.summary,
    ...masterData.sources.map(s => `${s.timestamp} | ${s.camera} | ${s.summary ? 'Event report included' : 'Report unavailable'} | ${location.origin}/#event-${s.id}`),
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
    events = data.events;
    $('#saved-count').textContent = events.length;
    $('#nav-count').textContent = events.length;
    $('#report-count').textContent = events.filter(e => e.reportStatus === 'ready').length;
    $('#latest-event').textContent = events.length ? new Date(events[0].timestamp).toLocaleTimeString([], {hour:'numeric', minute:'2-digit'}) : 'Waiting';
    $('#budget').textContent = `${status.stored ?? data.events.length} ${(status.stored ?? data.events.length) === 1 ? 'video' : 'videos'} stored · ${status.accepted} of ${status.limit} pilot slots used · ${status.remaining} ${status.remaining === 1 ? 'slot' : 'slots'} remaining · Collection ${!status.remaining ? 'paused at the pilot limit' : status.ingestionEnabled ? 'enabled while the bridge is running' : 'paused'}`;
    if (!masterBusy) renderMaster(master);
    // Avoid resetting a playing video on automatic refresh.
    const playing = [...document.querySelectorAll('video')].some(v => !v.paused);
    const version = JSON.stringify(data.events);
    if (!quiet || (!playing && version !== renderedEvents)) {
      $('#events').replaceChildren(...data.events.map(render));
      renderedEvents = version;
      if (!data.events.length) { const empty = document.createElement('p'); empty.className = 'card'; empty.textContent = 'No camera events yet. New clips appear here when the camera bridge is running.'; $('#events').append(empty); }
    }
    applyView();
    message('');
  } catch (error) { if (!quiet || error.status !== 401) message(error.message); }
  finally { loading = false; $('#refresh').disabled = false; if (refreshAgain) { refreshAgain = false; await refresh(); } }
}
async function prepareSignIn() {
  if (signInLoading) return;
  signInLoading = true; $('#retry-signin').hidden = true;
  try {
    const response = await fetch('/api/auth/config', {cache:'no-store'});
    const config = await response.json();
    if (!response.ok) throw new Error(config.error);
    if (!googleScript) googleScript = new Promise((resolve,reject) => {
      const script = document.createElement('script'); script.src = 'https://accounts.google.com/gsi/client'; script.async = true;
      script.onload = resolve; script.onerror = () => { googleScript = null; script.remove(); reject(new Error('Google sign-in could not load. Check your connection and try again.')); }; document.head.append(script);
    });
    await googleScript;
    google.accounts.id.initialize({client_id:config.clientId, nonce:config.nonce, auto_select:false, callback:async result => {
      $('#signin-status').textContent = 'Signing you in…';
      try {
        const response = await fetch('/api/auth/google', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({credential:result.credential})});
        const data = await response.json();
        if (!response.ok) throw new Error(data.error);
        $('#signin-status').textContent = ''; await refresh();
      } catch(error) { $('#signin-status').textContent = error.message; $('#retry-signin').hidden = false; }
    }});
    $('#google-signin').replaceChildren();
    google.accounts.id.renderButton($('#google-signin'), {theme:'outline',size:'large',shape:'pill',text:'continue_with',width:280});
    $('#signin-status').textContent = '';
  } catch(error) { $('#signin-status').textContent = error.message; $('#retry-signin').hidden = false; }
  finally { signInLoading = false; }
}
function applyView() {
  const hash = location.hash;
  const view = hash === '#master' ? 'master' : hash === '#videos' || hash.startsWith('#event-') ? 'videos' : 'overview';
  const titles = {overview:['Every event, in view.','Your latest clips and the story they tell.'],videos:['Your video library.','Original clips, with a concise report for each event.'],master:['The bigger picture.','A summary across your five latest saved events.']};
  $('#page-title').textContent = titles[view][0]; $('#page-subtitle').textContent = titles[view][1];
  $('#stats').hidden = view !== 'overview'; $('#master-panel').hidden = view === 'videos'; $('#library').hidden = view === 'master';
  $('#library-title').textContent = view === 'overview' ? 'Recent events' : 'All events';
  $('.search-label').hidden = view !== 'videos';
  document.querySelectorAll('[data-view]').forEach(link => { link.classList.toggle('active',link.dataset.view===view); if(link.dataset.view===view) link.setAttribute('aria-current','page'); else link.removeAttribute('aria-current'); });
  const query = view === 'videos' ? $('#event-search').value.toLowerCase().trim() : '';
  let shown = 0;
  for(const event of events) {
    const card = document.getElementById(`event-${event.id}`); if(!card) continue;
    const match = `${event.camera} ${event.report?.summary || ''} ${new Date(event.timestamp).toLocaleString()}`.toLowerCase().includes(query);
    card.hidden = !match || (view === 'overview' && shown >= 2);
    if(!card.hidden) shown++;
  }
  $('#no-results').hidden = !query || shown > 0;
}
$('#retry-signin').addEventListener('click', prepareSignIn);
$('#event-search').addEventListener('input', applyView);
window.addEventListener('hashchange', () => { $('#event-search').value=''; applyView(); if(location.hash.startsWith('#event-')) document.getElementById(location.hash.slice(1))?.scrollIntoView({block:'start'}); else window.scrollTo(0,0); });
$('#logout').addEventListener('click', async () => {
  try { const response = await fetch('/api/auth/logout',{method:'POST'}); if(!response.ok) throw new Error('Could not sign out. Please try again.'); window.google?.accounts?.id?.disableAutoSelect(); loggedIn(false); events=[]; await prepareSignIn(); message('Signed out.'); }
  catch(error) { message(error.message); }
});
$('#refresh').addEventListener('click', () => refresh());
setInterval(() => { if (!document.hidden && !$('#workspace').hidden) refresh(true); }, 30000);
(async () => {
  try { const response = await fetch('/api/auth/me',{cache:'no-store'}); if(response.ok) await refresh(); else await prepareSignIn(); }
  catch { $('#signin-status').textContent = 'Could not reach the website. Please try again.'; $('#retry-signin').hidden=false; }
})();
