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
let nextCursor = null;
let totalStored = 0;
let deviceLoading = false;
function message(text) { $('#message').textContent = text; }
function loggedIn(value) { if (!value) { $('#device-events').replaceChildren(); $('#device-status').textContent = ''; renderCabinet(null); } document.body.classList.toggle('signed-in', value); $('#site-nav').hidden = !value; $('#login').hidden = value; $('#workspace').hidden = !value; $('#logout').hidden = !value; if (!value) { revision++; $('#events').replaceChildren(); renderedEvents = ''; masterData = null; $('#master-summary').textContent = ''; $('#master-sources').replaceChildren(); $('#delete-dialog').close(); deleteTarget = null; } }
async function api(path, options) {
  const response = await fetch(`/api/live/${path}`, { cache: 'no-store', ...options });
  const body = response.status === 204 ? {} : await response.json();
  if (!response.ok) { if (response.status === 401) { loggedIn(false); prepareSignIn(); } const error = new Error(body.error || 'The workspace could not be reached.'); error.status = response.status; throw error; }
  return body;
}
function setVideoPreview(video, framesUrl, rotation = 0) {
  // Existing private contact sheets also cover clips imported before thumbnails.
  // Each bridge tile is 480 x 332: 300 image pixels and a 32px timestamp strip.
  const image = new Image();
  image.onload = () => {
    const width = image.naturalWidth / 3;
    const height = width * 300 / 480;
    const canvas = document.createElement('canvas');
    canvas.width = width; canvas.height = height;
    const context = canvas.getContext('2d');
    if (!context) { video.poster = framesUrl; return; }
    context.drawImage(image, 0, 0, width, height, 0, 0, width, height);
    // Remove the bridge's green letterboxing before undoing its analysis rotation.
    const pixels = context.getImageData(0, 0, width, height).data;
    let left = width, top = height, right = -1, bottom = -1;
    for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
      const at = (y * width + x) * 4;
      if (Math.max(Math.abs(pixels[at] - 21), Math.abs(pixels[at + 1] - 42), Math.abs(pixels[at + 2] - 36)) <= 24) continue;
      left = Math.min(left, x); right = Math.max(right, x); top = Math.min(top, y); bottom = Math.max(bottom, y);
    }
    if (right < left) { left = 0; top = 0; right = width - 1; bottom = height - 1; }
    const cropWidth = right - left + 1, cropHeight = bottom - top + 1;
    const poster = document.createElement('canvas');
    const sideways = rotation === 90 || rotation === 270;
    poster.width = sideways ? cropHeight : cropWidth;
    poster.height = sideways ? cropWidth : cropHeight;
    const drawing = poster.getContext('2d');
    if (!drawing) { video.poster = canvas.toDataURL('image/jpeg', 0.9); return; }
    drawing.translate(poster.width / 2, poster.height / 2);
    drawing.rotate(-rotation * Math.PI / 180);
    drawing.drawImage(canvas, left, top, cropWidth, cropHeight, -cropWidth / 2, -cropHeight / 2, cropWidth, cropHeight);
    video.poster = poster.toDataURL('image/jpeg', 0.9);
  };
  // If preview loading fails, native playback remains available.
  image.src = framesUrl;
}
function render(event) {
  const fragment = $('#event-template').content.cloneNode(true);
  const get = selector => fragment.querySelector(selector);
  get('.camera').textContent = event.camera;
  get('.time').textContent = new Date(event.timestamp).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', second: '2-digit' });
  // IDs originate from a server digest; do not let arbitrary data form a media URL.
  if (!/^[a-f0-9]{64}$/.test(event.id)) return document.createDocumentFragment();
  get('.event').id = `event-${event.id}`;
  get('.delete').setAttribute('aria-label', `Delete clip from ${event.camera}, ${get('.time').textContent}`);
  get('.delete').addEventListener('click', () => {
    deleteTarget = event.id; $('#delete-target').textContent = `${event.camera} · ${new Date(event.timestamp).toLocaleString()}`;
    $('#delete-error').textContent = ''; $('#delete-dialog').showModal();
  });
  get('video').setAttribute('aria-label', `Camera clip from ${event.camera}, ${get('.time').textContent}`);
  get('video').src = `/api/live/events/${event.id}/video`;
  const framesUrl = `/api/live/events/${event.id}/frames`;
  get('.frames').src = framesUrl;
  setVideoPreview(get('video'), framesUrl, event.rotationDegrees || 0);
  get('.duration').textContent = `Original clip · ${event.durationSeconds.toFixed(1)} seconds · ${(event.bytes / 1024 / 1024).toFixed(1)} MB`;
  renderReport(fragment.querySelector('.report'), event);
  return fragment;
}

function renderReport(panel, event) {
  const get = selector => panel.querySelector(selector);
  get('.observations').replaceChildren();
  get('.uncertainties').replaceChildren();
  get('.provenance').textContent = '';
  get('.report-timing')?.remove();
  const download = get('.download');
  download.hidden = true;
  download.onclick = null;
  const statuses = { queued: 'Clip saved. Waiting for its AI summary.', pending: 'The clip is saved. Its report is being prepared.', not_configured: 'The clip is saved. AI reporting was disabled when it arrived.', failed: event.reportError || 'The clip is saved, but its report could not be generated.' };
  const report = event.reportStatus === 'ready' ? event.report : null;
  get('.summary').textContent = report?.summary || statuses[event.reportStatus] || 'Report unavailable.';
  if (report) {
    for (const observation of report.observations) {
      const item = document.createElement('li');
      item.textContent = `${observation.atSeconds}s — ${observation.description}`;
      get('.observations').append(item);
    }
    for (const uncertainty of report.uncertainties) { const item = document.createElement('li'); item.textContent = uncertainty; get('.uncertainties').append(item); }
    const analysisInconclusive = report.format === 'inconclusive';
    get('.provenance').textContent = analysisInconclusive
      ? 'Visual analysis inconclusive · Camera person alert'
      : `${report.provenance} · AI interpretation, not yet reviewed · Sample times: ${event.frameSeconds.join(', ')}s. AI input was sampled images.`;
    const alertEvidence = report.alertEvidence || report.doorEvidence;
    if (alertEvidence) get('.provenance').textContent += ` ${alertEvidence}`;
    download.hidden = false;
    download.onclick = () => {
      const content = [`ParcelSentinel camera event`, `${event.camera} | ${event.timestamp}`, `Camera detector: ${event.detection}`, `Original clip: ${event.durationSeconds}s`, analysisInconclusive ? 'Visual analysis inconclusive' : `AI interpretation (${report.model}; not reviewed)`, ...(report.revisionSource ? [report.revisionSource] : []), report.summary, ...(alertEvidence ? [alertEvidence] : []), ...report.observations.map(o => `${o.atSeconds}s: ${o.description}`), 'Limitations:', ...report.uncertainties, `Sampled frames: ${event.frameSeconds.join(', ')}s. No audio, sensor, or access evidence supplied.`].join('\n\n');
      downloadText(content, `camera-event-${event.id.slice(0, 12)}.txt`);
    };
  }
  const timing = [];
  if (event.receivedAt) timing.push(`Clip saved ${new Date(event.receivedAt).toLocaleTimeString()}`);
  if (event.reportFinishedAt) timing.push(`Report finished ${new Date(event.reportFinishedAt).toLocaleTimeString()}`);
  if (timing.length) {
    const line = document.createElement('p');
    line.className = 'muted report-timing';
    line.textContent = timing.join(' · ');
    get('.report-details').append(line);
  }
}

function updateEventCards(nextEvents) {
  const container = $('#events');
  const byId = new Map(events.map(event => [event.id, event]));
  const nextIds = new Set(nextEvents.map(event => `event-${event.id}`));
  for (const card of [...container.children]) if (!nextIds.has(card.id)) card.remove();

  let position = container.firstElementChild;
  for (const event of nextEvents) {
    let card = document.getElementById(`event-${event.id}`);
    if (!card) {
      card = render(event).firstElementChild;
      if (!card) continue;
    } else if (JSON.stringify(byId.get(event.id)) !== JSON.stringify(event)) {
      renderReport(card.querySelector('.report'), event);
      if (byId.get(event.id)?.reanalyzedAt !== event.reanalyzedAt) {
        setVideoPreview(card.querySelector('video'), card.querySelector('.frames').src, event.rotationDegrees || 0);
      }
    }
    if (card !== position) container.insertBefore(card, position);
    position = card.nextElementSibling;
  }
}
function downloadText(content, filename) {
  const url = URL.createObjectURL(new Blob([content], { type: 'text/plain;charset=utf-8' }));
  const link = document.createElement('a'); link.href = url; link.download = filename; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function renderMaster(data) {
  masterData = data;
  const ready = data.sources.filter(s => s.summary).length;
  $('#master-coverage').textContent = `${data.sources.length} ${data.sources.length === 1 ? 'clip' : 'clips'}${ready < data.sources.length ? ` · ${ready} reports ready` : ''}`;
  const states = { empty: 'No videos to summarize. A master report becomes available when the library contains a completed event report.', stale: 'Generate an overview of the latest saved videos.', pending: 'Preparing your master report…', failed: data.error || 'The master report could not be generated.' };
  $('#master-summary').textContent = data.status === 'ready' ? data.summary : states[data.status];
  $('#master-sources').replaceChildren(...data.sources.map(source => {
    const item = document.createElement('li'); const link = document.createElement('a');
    link.href = `#event-${source.id}`;
    link.textContent = `${new Date(source.timestamp).toLocaleString()} · ${source.camera}${source.summary ? '' : ' · report unavailable'}`;
    item.append(link); return item;
  }));
  const button = $('#generate-master');
  button.hidden = data.status === 'ready';
  button.textContent = data.status === 'pending' ? 'Generating…' : 'Generate report';
  button.disabled = masterBusy || !data.enabled || !ready || !data.remaining || ['ready', 'pending', 'failed'].includes(data.status);
  $('#download-master').hidden = data.status !== 'ready';
  $('#master-evidence').hidden = !data.sources.length;
  $('#master-provenance').textContent = data.status === 'ready' ? `${data.provenance} · AI synthesis, not yet reviewed · Generated ${new Date(data.generatedAt).toLocaleString()}` : !data.enabled ? 'AI reporting is paused.' : !data.remaining ? 'Today’s master-report allowance is used. It resets at 00:00 UTC.' : '';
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
    await refresh(); message('Clip deleted and storage freed. Gmail and Mac copies are unchanged.');
  } catch (error) { $('#delete-error').textContent = error.message; }
  finally { deleting = false; $('#confirm-delete').disabled = false; $('#cancel-delete').disabled = false; }
});
async function refresh(quiet = false) {
  if (quiet && $('#delete-dialog').open) return;
  if (loading) { if (!quiet) refreshAgain = true; return; }
  const startedAtRevision = revision;
  loading = true; $('#workspace').setAttribute('aria-busy', 'true');
  try {
    const [status, data, master] = await Promise.all([api('status'), api('events'), api('master')]);
    if (startedAtRevision !== revision) return;
    loggedIn(true);
    $('#library-error').hidden = true;
    const desired = Math.max(50, events.length);
    while (data.nextCursor && data.events.length < desired) {
      const more = await api(`events?cursor=${encodeURIComponent(data.nextCursor)}`);
      data.events.push(...more.events); data.nextCursor = more.nextCursor;
    }
    if (startedAtRevision !== revision) return;
    const version = JSON.stringify(data.events);
    if (version !== renderedEvents) {
      updateEventCards(data.events);
      renderedEvents = version;
    }
    events = data.events; nextCursor = data.nextCursor; totalStored = status.stored;
    $('#saved-count').textContent = totalStored;
    $('#nav-count').textContent = totalStored;
    $('#report-count').textContent = status.reports;
    $('#latest-event').textContent = events.length ? new Date(events[0].timestamp).toLocaleString([], {month:'short', day:'numeric', hour:'numeric', minute:'2-digit'}) : '—';
    const storageFull = status.storageBlocked;
    const paused = storageFull || !status.ingestionEnabled;
    const storageMB = (status.storageBytes / 1e6).toFixed(1);
    $('#budget').textContent = `${status.stored} videos stored · ${storageMB} / ${(status.storageLimitBytes / 1e6).toFixed(0)} MB used (${(status.storageRemainingBytes / 1e6).toFixed(1)} MB free) · ${status.aiUsed} / ${status.aiLimit} event reports used today (UTC) · ${status.queued} reports queued. AI allowance resets ${new Date(status.aiResetAt).toLocaleString()}. Clips remain until you delete them.`;
    $('.collection-strip').dataset.state = paused ? 'paused' : 'enabled';
    const notice = storageFull ? 'Storage full' : !status.ingestionEnabled ? 'Uploads paused' : status.aiRemaining === 0 && status.queued > 0 ? 'Reports queued' : '';
    $('#collection-state').textContent = notice;
    $('#collection-state').hidden = !notice;
    $('#collection-description').textContent = `${totalStored} ${totalStored === 1 ? 'clip' : 'clips'} · ${storageMB} / ${(status.storageLimitBytes / 1e6).toFixed(0)} MB`;
    $('#empty-library').hidden = events.length > 0;
    $('#empty-description').textContent = !status.ingestionEnabled ? 'Collection is paused. New clips will appear once collection is enabled and the camera bridge is running.' : 'New person-detection clips appear here while the camera bridge is running. Videos stay until you delete them.';
    if (!masterBusy) renderMaster(master);
    applyView();
    message('');
  } catch (error) {
    if (!quiet || error.status !== 401) message(error.message);
    if (error.status !== 401) {
      $('#collection-state').textContent = 'Reconnecting…';
      $('#collection-state').hidden = false;
      if (!renderedEvents) $('#collection-description').textContent = 'Updates will retry automatically';
      $('.collection-strip').dataset.state = 'paused';
      if (!renderedEvents) { $('#library-error').hidden = false; $('#empty-library').hidden = true; }
    }
  }
  finally { loading = false; $('#workspace').setAttribute('aria-busy', 'false'); if (refreshAgain) { refreshAgain = false; await refresh(); } }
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
        $('#signin-status').textContent = ''; await openWorkspace();
      } catch(error) { $('#signin-status').textContent = error.message; $('#retry-signin').hidden = false; }
    }});
    $('#google-signin').replaceChildren();
    google.accounts.id.renderButton($('#google-signin'), {theme:'outline',size:'large',shape:'pill',text:'continue_with',width:Math.min(280, $('#google-signin').clientWidth)});
    $('#signin-status').textContent = '';
  } catch(error) { $('#signin-status').textContent = error.message; $('#retry-signin').hidden = false; }
  finally { signInLoading = false; }
}
function applyView() {
  const hash = location.hash;
  const view = hash === '#cabinet' ? 'cabinet' : hash === '#master' ? 'master' : hash === '#videos' || hash.startsWith('#event-') ? 'videos' : 'overview';
  const cabinet = view === 'cabinet';
  const titles = {overview:['Camera activity','Recent clips and their event summaries.'],videos:['Video library','Saved clips with a report for each event.'],cabinet:['Cabinet','Package presence, platform load, and recent cabinet activity.'],master:['Master report','An overview of the latest five saved events.']};
  $('#page-context').textContent = cabinet ? 'Front Door' : 'Front Door / Reolink';
  $('#page-title').textContent = titles[view][0]; $('#page-subtitle').textContent = titles[view][1];
  $('.collection-strip').hidden = cabinet;
  $('#camera-footer').hidden = cabinet;
  $('#cabinet-load').hidden = !cabinet;
  $('#device-panel').hidden = view !== 'overview' && !cabinet;
  $('#stats').hidden = view !== 'overview'; $('#master-panel').hidden = view !== 'master'; $('#library').hidden = view === 'master' || cabinet;
  $('#library-title').textContent = view === 'overview' ? 'Recent events' : 'All events';
  $('.search-label').hidden = view !== 'videos' || !events.length;
  $('#view-all').hidden = view !== 'overview' || !events.length;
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
  $('#library-pages').hidden = view !== 'videos' || !events.length;
  $('#page-count').textContent = `Showing ${events.length} of ${totalStored} saved videos${query ? ' · Search covers loaded videos' : ''}`;
  $('#load-more').hidden = !nextCursor;
}
$('#retry-signin').addEventListener('click', prepareSignIn);
$('#event-search').addEventListener('input', applyView);
$('#load-more').addEventListener('click', async () => {
  if (!nextCursor || loading) return;
  loading = true; $('#load-more').disabled = true;
  const startedAtRevision = revision;
  try {
    const data = await api(`events?cursor=${encodeURIComponent(nextCursor)}`);
    if (startedAtRevision !== revision) return;
    const known = new Set(events.map(e => e.id));
    const extra = data.events.filter(e => !known.has(e.id));
    events.push(...extra); nextCursor = data.nextCursor;
    $('#events').append(...extra.map(render)); renderedEvents = JSON.stringify(events); applyView();
  } catch(error) { message(error.message); }
  finally { loading = false; $('#load-more').disabled = false; }
});
$('#clear-search').addEventListener('click', () => { $('#event-search').value = ''; applyView(); $('#event-search').focus(); });
window.addEventListener('hashchange', () => { $('#event-search').value=''; applyView(); if(location.hash.startsWith('#event-')) document.getElementById(location.hash.slice(1))?.scrollIntoView({block:'start'}); else window.scrollTo(0,0); if (location.hash === '#cabinet') void refreshDevice(); else if (!$('#workspace').hidden) void refresh(true); });
$('#logout').addEventListener('click', async () => {
  try { const response = await fetch('/api/auth/logout',{method:'POST'}); if(!response.ok) throw new Error('Could not sign out. Please try again.'); window.google?.accounts?.id?.disableAutoSelect(); loggedIn(false); events=[]; await prepareSignIn(); message('Signed out.'); }
  catch(error) { message(error.message); }
});
function refreshVisible() {
  if (document.hidden || $('#workspace').hidden) return;
  if (location.hash !== '#cabinet') void refresh(true);
}
setInterval(refreshVisible, 5000);
setInterval(() => { if (!document.hidden) void refreshDevice(); }, 10000);
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) { refreshVisible(); void refreshDevice(); }
});
async function openWorkspace() {
  loggedIn(true);
  applyView();
  void refreshDevice();
  if (location.hash !== '#cabinet') await refresh();
}
(async () => {
  try { const response = await fetch('/api/auth/me',{cache:'no-store'}); if(response.ok) await openWorkspace(); else await prepareSignIn(); }
  catch { $('#signin-status').textContent = 'Could not reach the website. Please try again.'; $('#retry-signin').hidden=false; }
})();

async function refreshDevice() {
  if ($('#workspace').hidden || $('#device-panel').hidden || deviceLoading) return;
  deviceLoading = true;
  const started = revision;
  try {
    const response = await fetch('/api/device/events', { cache: 'no-store' });
    if (response.status === 401) {
      if (started === revision) { loggedIn(false); void prepareSignIn(); }
      return;
    }
    if (!response.ok) throw new Error('Hardware activity is unavailable. Updates will retry automatically.');
    const data = await response.json();
    if (started !== revision || $('#workspace').hidden) return;
    renderCabinet(data.load);
    const age = data.lastUpload ? Date.now() - Date.parse(data.lastUpload) : Infinity;
    $('#device-status').textContent = data.lastUpload
      ? `${age > 120000 ? 'Uploads delayed' : 'Uploader recently connected'}  -  Last upload ${new Date(data.lastUpload).toLocaleString()}  -  ${data.stored} saved events${data.stored >= data.capacity ? '  -  Archive full' : ''}`
      : 'No hardware uploads yet. Configure and run the Pi uploader.';
    const labels = { access_granted: 'Access granted', access_denied: 'Access denied', unlock_result: 'Unlock result',
      door_opened: 'Door opened', door_closed: 'Door closed', package_placed: 'Package detected', package_removed: 'Package removed',
      latch_unlocked: 'Latch reported unlocked', latch_locked: 'Latch reported locked', tamper_detected: 'Door opened while locked',
      tamper_cleared: 'Tamper condition cleared', link_lost: 'Controller link lost', link_restored: 'Controller link restored' };
    $('#device-events').replaceChildren(...data.events.map(event => {
      const row = document.createElement('li');
      const title = document.createElement('strong');
      title.textContent = labels[event.kind] || 'Hardware event';
      const detail = document.createElement('span');
      const info = Object.entries(event.data).map(([k, v]) => `${k.replaceAll('_', ' ')}: ${v}`).join('  -  ');
      detail.textContent = `${new Date(event.occurred_at).toLocaleString()}${info ? '  -  ' + info : ''}`;
      row.append(title, detail); return row;
    }));
  } catch (error) {
    if (started === revision && !$('#workspace').hidden) {
      $('#device-status').textContent = error.message;
      renderCabinet(null, 'Load readings are temporarily unavailable.');
    }
  } finally {
    deviceLoading = false;
  }
}

const grams = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1, style: 'unit', unit: 'gram' });
function renderCabinet(load, unavailable = 'Waiting for a load sensor reading.') {
  const fresh = Boolean(load && !load.stale);
  const present = fresh && load.package_present;
  const state = !fresh ? 'unknown' : present ? 'present' : 'empty';
  const presenceText = { unknown: 'Package status unknown', present: 'Package present', empty: 'No package' }[state];
  const presence = $('#package-presence');
  $('#cabinet-load').dataset.state = state;
  if (presence.textContent !== presenceText) presence.textContent = presenceText;

  $('#cabinet-status').textContent = !load ? unavailable : load.stale
    ? `Reading is out of date · Last reading ${new Date(load.measured_at).toLocaleString()}`
    : `Measured ${new Date(load.measured_at).toLocaleString()}`;
  const packageWeight = present ? load.package_weight_g : null;
  $('#package-weight-reading').hidden = packageWeight == null;
  $('#package-weight').textContent = packageWeight == null ? '—' : grams.format(packageWeight);
  $('#cabinet-total').textContent = fresh ? grams.format(load.total_load_g) : '—';
}
