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
let cabinetData = {};
function message(text) { $('#message').textContent = text; }
const plural = (count, word) => `${count} ${count === 1 ? word : word + 's'}`;
function loggedIn(value) {
  document.body.classList.toggle('signed-in', value);
  $('#site-nav').hidden = !value; $('#login').hidden = value; $('#workspace').hidden = !value; $('#logout').hidden = !value;
  if (value) return;
  cabinetData = {}; renderCabinet();
  revision++; $('#events').replaceChildren(); renderedEvents = ''; masterData = null;
  $('#master-summary').textContent = ''; $('#master-sources').replaceChildren();
  $('#master-assessment').hidden = true; $('#master-evidence').hidden = true;
  $('#delete-dialog').close(); deleteTarget = null;
}
async function api(path, options) {
  const response = await fetch(`/api/live/${path}`, { cache: 'no-store', ...options });
  const body = response.status === 204 ? {} : await response.json();
  if (!response.ok) { if (response.status === 401) { loggedIn(false); prepareSignIn(); } const error = new Error(body.error || 'The workspace could not be reached.'); error.status = response.status; throw error; }
  return body;
}
function setVideoPreview(video, framesUrl, rotation = 0) {
  // The poster is cut from the first tile of the private contact sheet.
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

const eventTypeLabels = {
  delivery: 'Delivery', pickup: 'Pickup', suspicious: 'Suspicious',
  cabinet_activity: 'Cabinet activity', passerby: 'Passerby', unclear: 'Unclear'
};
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
  const label = eventTypeLabels[report?.eventType];
  get('.event-type').hidden = !label;
  get('.event-type').textContent = label ? `Event: ${label}` : '';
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
      : `${report.provenance}${report.reviewed ? '' : ' · AI interpretation, not yet reviewed'} · Sample times: ${event.frameSeconds.join(', ')}s.`;
    const alertEvidence = report.alertEvidence || report.doorEvidence;
    if (alertEvidence) get('.provenance').textContent += ` ${alertEvidence}`;
    download.hidden = false;
    download.onclick = () => {
      const content = [`ParcelSentinel camera event`, `${event.camera} | ${event.timestamp}`, `Camera detector: ${event.detection}`, `Original clip: ${event.durationSeconds}s`, analysisInconclusive ? 'Visual analysis inconclusive' : report.reviewed ? report.provenance : `AI interpretation (${report.model}; not reviewed)`, ...(report.revisionSource ? [report.revisionSource] : []), report.summary, ...(alertEvidence ? [alertEvidence] : []), ...report.observations.map(o => `${o.atSeconds}s: ${o.description}`), 'Limitations:', ...report.uncertainties, `Sampled frames: ${event.frameSeconds.join(', ')}s. No audio, sensor, or access evidence supplied.`].join('\n\n');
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
const masterOutcomes = {
  clear: 'All clear',
  suspicious: 'Suspicious activity flagged',
  incomplete: 'Review pending',
  limited: 'Limited visibility'
};
function masterCounts({ suspicious, unclear, limited }) {
  const counts = [`${plural(suspicious, 'suspicious event')} flagged`];
  if (limited) counts.push(`${plural(limited, 'clip')} with limited visibility`);
  if (unclear) counts.push(`${plural(unclear, 'review')} pending`);
  return counts.join(' · ');
}
const masterAssessmentLabels = { suspicious: 'Suspicious activity', limited: 'Limited view', unclear: 'Review pending' };
function masterEventSummary(source) {
  if (source.summary) return source.summary;
  if (source.status === 'inconclusive') return 'Visual analysis inconclusive.';
  if (['queued', 'pending'].includes(source.status)) return 'Report pending.';
  return 'Report unavailable.';
}
function renderMaster(data) {
  masterData = data;
  const ready = data.sources.filter(s => s.summary).length;
  const outcome = data.coverage?.outcome;
  $('#master-assessment').hidden = !outcome || outcome === 'empty';
  $('#master-assessment').dataset.outcome = outcome || '';
  $('#master-outcome').textContent = masterOutcomes[outcome] || '';
  $('#master-counts').textContent = data.coverage ? masterCounts(data.coverage) : '';
  $('#master-coverage').textContent = `${plural(data.sources.length, 'clip')}${ready < data.sources.length ? ` · ${ready} reports ready` : ''}`;
  const states = { empty: 'No videos to summarize. A master report becomes available when the library contains a completed event report.', stale: data.coverage ? 'Generate an overview of the latest saved videos.' : 'Event assessments are updating. The individual summaries are available below.', pending: 'Preparing your master report…', failed: data.error || 'The master report could not be generated.' };
  $('#master-summary').textContent = data.status === 'ready' ? data.summary : states[data.status];
  $('#master-sources').replaceChildren(...data.sources.map(source => {
    const item = document.createElement('li'); const link = document.createElement('a');
    link.href = `#event-${source.id}`;
    const label = eventTypeLabels[source.eventType];
    link.textContent = `${new Date(source.timestamp).toLocaleString()} · ${source.camera}${label ? ' · ' + label : ''}`;
    if (source.assessment && source.assessment !== 'unflagged') {
      const status = document.createElement('span');
      status.className = 'master-event-status';
      status.dataset.assessment = source.assessment;
      status.textContent = masterAssessmentLabels[source.assessment];
      item.append(link, status);
    } else item.append(link);
    const description = document.createElement('p');
    description.textContent = masterEventSummary(source);
    item.append(description);
    return item;
  }));
  const button = $('#generate-master');
  button.hidden = data.status === 'ready';
  button.textContent = data.status === 'pending' ? 'Generating…' : 'Generate report';
  button.disabled = masterBusy || !data.coverage || !data.enabled || !ready || !data.remaining || ['ready', 'pending', 'failed'].includes(data.status);
  $('#download-master').hidden = data.status !== 'ready' || !data.coverage;
  $('#master-evidence').hidden = !data.sources.length;
  $('#master-provenance').textContent = data.status === 'ready' ? `${data.provenance}${data.reviewed ? '' : ' · AI synthesis, not yet reviewed'} · Generated ${new Date(data.generatedAt).toLocaleString()}` : !data.enabled ? 'AI reporting is paused.' : !data.remaining ? 'Today’s master-report allowance is used. It resets at 00:00 UTC.' : '';
}
$('#generate-master').addEventListener('click', async () => {
  const startedAtRevision = revision;
  masterBusy = true; $('#generate-master').disabled = true; $('#master-summary').textContent = 'Preparing your master report…';
  try { const data = await api('master', { method: 'POST' }); if(startedAtRevision === revision) renderMaster(data); }
  catch (error) { message(error.message); }
  finally { masterBusy = false; if (masterData) renderMaster(masterData); }
});
$('#download-master').addEventListener('click', () => {
  if (masterData?.status !== 'ready' || !masterData.coverage) return;
  downloadText(['ParcelSentinel master report', masterOutcomes[masterData.coverage.outcome],
    masterCounts(masterData.coverage), 'Overall summary', masterData.summary, 'Individual events, oldest to newest',
    ...masterData.sources.map(source => {
      const assessment = masterAssessmentLabels[source.assessment] ? ' · ' + masterAssessmentLabels[source.assessment] : '';
      return `${source.timestamp} | ${source.camera}${assessment}\n${masterEventSummary(source)}\n${location.origin}/#event-${source.id}`;
    }),
    masterData.reviewed ? 'Reviewed summary of the listed clips.' :
      `AI synthesis of existing sampled-frame reports (${masterData.model}). The status and counts cover only the listed clips.`].join('\n\n'), 'camera-master-report.txt');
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
    const limitMB = (status.storageLimitBytes / 1e6).toFixed(0);
    $('#budget').textContent = `${status.stored} videos stored · ${storageMB} / ${limitMB} MB used (${(status.storageRemainingBytes / 1e6).toFixed(1)} MB free) · ${status.aiUsed} / ${status.aiLimit} event reports used today (UTC) · ${status.queued} reports queued. AI allowance resets ${new Date(status.aiResetAt).toLocaleString()}. Clips remain until you delete them.`;
    $('.collection-strip').dataset.state = paused ? 'paused' : 'enabled';
    const notice = storageFull ? 'Storage full' : !status.ingestionEnabled ? 'Uploads paused' : status.aiRemaining === 0 && status.queued > 0 ? 'Reports queued' : '';
    $('#collection-state').textContent = notice;
    $('#collection-state').hidden = !notice;
    $('#collection-description').textContent = `${plural(totalStored, 'clip')} · ${storageMB} / ${limitMB} MB`;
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
  const titles = {overview:['Camera activity','Recent clips and their event summaries.'],videos:['Video library','Saved clips with a report for each event.'],master:['Master report','An overview of the latest five saved events.']};
  if (!cabinet) {
    $('#page-title').textContent = titles[view][0]; $('#page-subtitle').textContent = titles[view][1];
  }
  $('.page-heading').hidden = cabinet;
  $('#message').hidden = cabinet;
  $('.collection-strip').hidden = cabinet;
  $('#camera-footer').hidden = cabinet;
  $('#cabinet-load').hidden = !cabinet;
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
  if ($('#workspace').hidden || $('#cabinet-load').hidden || deviceLoading) return;
  deviceLoading = true;
  const started = revision;
  try {
    const response = await fetch('/api/device/events', { cache: 'no-store' });
    if (response.status === 401) {
      if (started === revision) { loggedIn(false); void prepareSignIn(); }
      return;
    }
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (started !== revision || $('#workspace').hidden) return;
    cabinetData = data;
    renderCabinet();
  } catch {
    if (started === revision && !$('#workspace').hidden) {
      cabinetData = {};
      renderCabinet();
    }
  } finally {
    deviceLoading = false;
  }
}

function renderCabinet() {
  const { load, packageSignal } = cabinetData;
  const useLoad = load && !load.stale &&
    (!packageSignal || Date.parse(load.measured_at) > Date.parse(packageSignal.occurred_at));
  const present = useLoad ? load.package_present : packageSignal?.kind === 'package_placed';
  const label = present ? 'Package there' : 'Package not there';
  const presence = $('#package-presence');

  $('#cabinet-load').dataset.state = present ? 'present' : 'empty';
  if (presence.textContent !== label) presence.textContent = label;
}
