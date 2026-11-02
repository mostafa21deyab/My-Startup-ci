'use strict';
const $ = id => document.getElementById(id);
const names = { overview: 'Overview', incidents: 'Incidents', agents: 'Agents', plans: 'Plans', checklists: 'Checklists' };
const kinds = { fault: ['Fault reported', 'red'], coverage: ['Missing coverage', 'gray'], rule: ['Rule interpretation', 'amber'], quality: ['Quality review', 'amber'] };
const escape = value => String(value ?? '').replace(/[&<>"']/g, character => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[character]));
const badge = (text, tone = '') => `<span class="badge ${tone}">${escape(text)}</span>`;
const time = value => value ? new Date(value).toLocaleTimeString('en-GB', { timeZone: 'UTC', hour12: false }) + ' UTC' : 'Time unavailable';
const date = value => value ? new Date(value).toLocaleDateString('en-GB', { timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric' }) : '';
let data = null, pending = false, live = null, liveReceived = 0;

function state() {
  const params = new URLSearchParams(location.search);
  return { view: names[params.get('view')] ? params.get('view') : 'incidents', event: params.get('event'),
    q: params.get('q') || '', kind: kinds[params.get('kind')] ? params.get('kind') : '' };
}
function url(patch) {
  const target = new URL(location.href);
  for (const [key, value] of Object.entries(patch)) value ? target.searchParams.set(key, value) : target.searchParams.delete(key);
  return target.pathname + target.search;
}
function navigate(patch, replace = false) {
  history[replace ? 'replaceState' : 'pushState']({}, '', url(patch));
  render();
}
function evidenceLink(observation) {
  const params = new URLSearchParams({ start: data.window.start, end: data.window.end, limit: data.window.limit });
  if (observation) params.set('observation', observation);
  return '/evidence?' + params;
}
function filtered() {
  const selected = state(), query = selected.q.toLocaleLowerCase();
  return data.events.filter(event => (!selected.kind || event.kind === selected.kind) &&
    [event.title, event.source, event.endpoint, event.summary].some(value => value.toLocaleLowerCase().includes(query)));
}
function intro(title, description) {
  return `<div class="intro"><div><h1>${escape(title)}</h1><p>${escape(description)}</p><div class="recorded-window">${escape(date(data.window.start))} · ${escape(time(data.window.start))} – ${escape(time(data.window.end))}</div></div>${badge('Recorded history', 'gray')}</div>`;
}
function render() {
  if (!data) return;
  const selected = state();
  $('view-name').textContent = names[selected.view];
  for (const link of document.querySelectorAll('[data-view]')) {
    link.href = url({ view: link.dataset.view });
    if (link.dataset.view === selected.view) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  $('nav-count').textContent = data.events.length;
  const warning = data.window.truncated ? '<p class="notice">Evidence response truncated. Some records are omitted; narrow the window in the detailed evidence view. Missing rows do not prove an event did not occur.</p>' : '';
  let content;
  if (selected.view === 'incidents') {
    content = intro('Recorded incidents', 'Inspect source events and supporting evidence. Shared incident workflow is not available yet.') + warning +
      `<div class="split"><section class="inbox" aria-label="Recorded event inbox"><div class="filters"><input type="search" aria-label="Search recorded events" placeholder="Search events or sources…" value="${escape(selected.q)}"><div class="filter-row"><select aria-label="Event type"><option value="">All events</option>${Object.entries(kinds).map(([kind, [label]]) => `<option value="${kind}"${kind === selected.kind ? ' selected' : ''}>${label}</option>`).join('')}</select><span id="result-count"></span></div></div><div id="event-list"></div></section><section id="detail" class="detail" aria-label="Selected recorded event"></section></div>`;
  } else if (selected.view === 'overview') {
    content = intro('Recorded workspace', 'Sources and recorded events in the selected evidence window.') + warning +
      `<div class="cards"><article class="card"><h3>Sources</h3><div class="metric">${data.sources.length}</div><p>Distinct source / endpoint pairs</p></article><article class="card"><h3>Recorded events</h3><div class="metric">${data.events.length}</div><p>Facts and rule interpretations</p></article><article class="card"><h3>Coverage gaps</h3><div class="metric">${data.events.filter(event => event.kind === 'coverage').length}</div><p>Unknown behavior during gaps</p></article></div><div class="source-grid">${data.sources.length ? data.sources.map(source => `<article class="source-card"><div class="eyebrow">Recorded source</div><h3>${escape(source.source)}</h3><p>${escape(source.endpoint)}</p><p>Location not configured</p><p>${source.observations.length} returned reports · ${source.gaps.length} detected gaps</p><a href="${escape(url({ view: 'incidents', q: source.source, event: null, kind: null }))}" data-route>Inspect recorded events →</a></article>`).join('') : emptyMessage()}</div><div id="current-assessment"></div>`;
  } else {
    const unavailable = {
      agents: ['Investigation agent', 'Not configured', 'Model-backed investigation is not available in this slice. No provider has been called.', 'A later slice adds private server-side provider and model settings. Recorded evidence remains available now.'],
      plans: ['Incident response plans', 'Not available yet', 'No saved response plans are available.', 'Shared incident workflow and SOP-linked checklist progress will appear here when implemented.'],
      checklists: ['Incident checklists', 'Not available yet', 'No incident checklist or approved procedure catalog is available.', 'A checklist applies an approved SOP to one incident. No repair instructions have been generated.']
    }[selected.view];
    content = intro(names[selected.view], 'Local operations workspace') + `<section class="unavailable"><article class="card">${badge(unavailable[1], 'gray')}<h2>${escape(unavailable[0])}</h2><p>${escape(unavailable[2])}</p><p class="muted">${escape(unavailable[3])}</p><a href="${escape(evidenceLink())}">Inspect recorded evidence →</a></article></section>`;
  }
  $('workspace').innerHTML = content;
  if (selected.view === 'incidents') {
    renderEvents();
    document.querySelector('[aria-label="Search recorded events"]').addEventListener('input', event => {
      history.replaceState({}, '', url({ q: event.target.value, event: null }));
      renderEvents();
    });
    document.querySelector('[aria-label="Event type"]').addEventListener('change', event => navigate({ kind: event.target.value, event: null }));
  }
  renderLive();
}
function emptyMessage() {
  return `<div class="empty"><h2>${data.available ? 'No recorded events in this window' : 'Evidence database not found'}</h2><p>${data.available ? 'A stopped report alone does not establish failure. Choose another evidence window to inspect more history.' : 'Start collection or choose a saved database when launching the dashboard. Inspection has not created a database.'}</p><a href="${escape(evidenceLink())}">Open detailed evidence →</a></div>`;
}
function renderEvents() {
  const events = filtered(), selected = state();
  let current = selected.event ? events.find(event => event.id === selected.event) : events[0];
  if (current && !selected.event) history.replaceState({}, '', url({ event: current.id }));
  $('result-count').textContent = events.length + ' events';
  $('event-list').innerHTML = events.map(event => `<a class="event" href="${escape(url({ view: 'incidents', event: event.id }))}" data-event="${escape(event.id)}" aria-current="${event === current}"><div class="event-top">${badge(...kinds[event.kind])}<time datetime="${escape(event.recorded_at)}">${escape(time(event.recorded_at))}</time></div><h3>${escape(event.title)}</h3><small>${escape(event.source)}</small></a>`).join('') || `<div class="empty">${data.events.length ? 'No matching recorded events.' : 'No source events available.'}</div>`;
  $('event-list').onkeydown = event => {
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key) || !events.length) return;
    event.preventDefault();
    const index = events.findIndex(item => item.id === event.target.closest('[data-event]')?.dataset.event);
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? events.length - 1 : Math.max(0, Math.min(events.length - 1, index + (event.key === 'ArrowDown' ? 1 : -1)));
    navigate({ event: events[next].id });
    document.querySelectorAll('[data-event]')[next].focus();
  };
  if (!current) {
    $('detail').innerHTML = selected.event && events.length ? '<div class="empty"><h2>Recorded event not in this window</h2><p>Choose an event from the inbox or inspect another evidence window.</p></div>' : data.events.length && !events.length ? '<div class="empty"><h2>No events match these filters</h2><p>Clear the search or choose another event type.</p></div>' : emptyMessage();
    return;
  }
  const source = data.sources.find(item => item.source === current.source && item.endpoint === current.endpoint);
  const reports = source.observations.filter(row => current.evidence_ids.includes(row.id));
  const diagnostics = source.diagnostics.filter(row => current.kind === 'coverage' ? row.recorded_at >= current.recorded_at && (!current.end || row.recorded_at <= current.end) && row.kind !== 'collector_heartbeat' : current.diagnostic_ids?.includes(row.id));
  const log = reports.map(row => ({ time: row.received_at, type: 'Observation', text: row.signal + ' = ' + JSON.parse(row.value_json), id: row.id, quality: row.status_code === null ? 'Quality absent' : row.status_code >>> 30 === 0 ? 'Good quality' : row.status_code >>> 30 === 1 ? 'Uncertain quality' : 'Bad quality' }));
  const collectionLabels = { coverage_interrupted: 'Coverage interruption detected', collector_stopped: 'Collector stopped', collector_started: 'Collection started', subscribed: 'Subscription restored', connection_started: 'Connection attempt started', collector_heartbeat: 'Collector monitoring record' };
  log.push(...diagnostics.map(row => ({ time: row.recorded_at, type: 'Collection', text: collectionLabels[row.kind] || row.kind })));
  log.sort((a, b) => Date.parse(a.time) - Date.parse(b.time));
  $('detail').innerHTML = `<div class="detail-heading"><div class="eyebrow">Recorded event · ${escape(date(current.recorded_at))}</div><h2>${escape(current.title)}</h2><div class="identity"><span class="avatar" aria-hidden="true">□</span><strong>${escape(current.source)}</strong><span class="muted">·</span><span class="muted">Location not configured</span>${badge(...kinds[current.kind])}</div></div><div class="detail-grid"><div class="story"><div class="eyebrow">What happened</div><p class="summary">${escape(current.summary)}</p><div class="section-label"><h3>Event log</h3><a href="${escape(evidenceLink())}">Full timeline ↗</a></div><ol class="event-log">${log.slice(0, 8).map(item => `<li class="${item.type === 'Collection' ? 'collection' : ''}"><time datetime="${escape(item.time)}">${escape(time(item.time))} · ${item.type}</time><p>${escape(item.text)}${item.quality ? badge(item.quality, item.quality === 'Good quality' ? '' : 'amber') : ''}</p>${item.id ? `<a href="${escape(evidenceLink(item.id))}">Inspect report #${item.id} →</a>` : ''}</li>`).join('') || `<li class="collection"><time>${escape(time(current.recorded_at))} · Collection</time><p>Gap began before this window. See the full timeline for its boundary.</p></li>`}</ol>${log.length > 8 ? `<a href="${escape(evidenceLink())}">${log.length - 8} more supporting records →</a>` : ''}<div id="current-assessment"></div></div><aside class="action-panel" aria-label="Evidence and next action"><section><div class="eyebrow">Likely explanation</div><h3>${current.kind === 'rule' ? 'Declared rule interpretation' : 'Physical cause unresolved'}</h3><p>${escape(current.explanation)}</p></section><section><div class="eyebrow">Missing evidence</div><p>${escape(current.missing)}</p>${current.kind === 'coverage' && current.end ? `<p>Subscription restored ${escape(time(current.end))}. The earlier gap remains unknown.</p>` : ''}</section><section><div class="eyebrow">Next action</div><h3>Review the supporting records</h3><div class="evidence-links">${current.evidence_ids.map(id => `<a href="${escape(evidenceLink(id))}">Report #${id}</a>`).join('')}</div><a href="${escape(evidenceLink())}">Quality, timestamps & decoded reports ↗</a></section><section><div class="eyebrow">Response team</div><p>Not configured. Shared workflow is not available yet.</p>${badge('Investigator not configured', 'gray')}</section><details><summary class="muted">Source identity</summary><p>${escape(current.endpoint)}</p></details></aside></div>`;
  renderLive();
}
function renderLive() {
  const target = $('current-assessment');
  if (!target) return;
  const previous = target.querySelector('details')?.open;
  const stale = !live || (performance.now() - liveReceived) / 1000 > (live.expiry_seconds || 6);
  const sources = live?.sources || [];
  const unknown = stale || !sources.length || sources.every(source => source.machine.state === 'unknown');
  target.innerHTML = `<details class="live-box"${previous ? ' open' : ''}><summary>Current assessment ${badge(unknown ? 'Machine unknown' : 'Separate from recorded history', 'gray')}</summary>${!sources.length ? '<p>No monitored collection status available. Current machine state is unknown.</p>' : sources.map(source => {
    const age = source.collection.last_heartbeat_at ? (Date.parse(live.checked_at) - Date.parse(source.collection.last_heartbeat_at)) / 1000 + (performance.now() - liveReceived) / 1000 : Infinity;
    const expired = stale || source.collection.state === 'connected' && age > live.expiry_seconds;
    return `<article><strong>${escape(source.source)}</strong><p>${escape(source.endpoint)}</p><div class="live-states">${badge('Collection: ' + (expired ? 'Status out of date' : source.collection.label), 'gray')}${badge('Machine: ' + (expired ? 'Unknown' : source.machine.label), !expired && source.machine.state === 'fault' ? 'red' : 'gray')}</div></article>`;
  }).join('')}<p>Live status expires after six seconds. Historical recovery does not close a workflow incident.</p></details>`;
}
async function refresh() {
  if (pending) return;
  pending = true; $('refresh').disabled = true; $('error').hidden = true;
  try {
    const params = new URLSearchParams(location.search), query = new URLSearchParams();
    for (const key of ['start', 'end', 'limit']) if (params.has(key)) query.set(key, params.get(key));
    const response = await fetch('/api/workspace?' + query, { cache: 'no-store', signal: AbortSignal.timeout(5000) });
    if (!response.ok) throw new Error('Evidence unavailable. Check the database and selected window, then retry.');
    data = await response.json(); live = data.live; liveReceived = performance.now();
    $('loading').hidden = true; $('workspace').hidden = false; render();
  } catch (error) {
    $('loading').hidden = true; $('error').hidden = false;
    $('error').textContent = 'Evidence unavailable. Check the database and selected window, then retry.' + (data ? ' Previously displayed history has not refreshed.' : '');
    live = null; renderLive();
  } finally { pending = false; $('refresh').disabled = false; }
}
document.addEventListener('click', event => {
  const link = event.target.closest('[data-view],[data-route],[data-event]');
  if (!link || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault(); history.pushState({}, '', link.href); render();
});
$('refresh').addEventListener('click', refresh);
window.addEventListener('popstate', render);
setInterval(async () => {
  try {
    const response = await fetch('/api/evidence', { cache: 'no-store', signal: AbortSignal.timeout(3000) });
    if (!response.ok) throw new Error();
    live = (await response.json()).live; liveReceived = performance.now();
  } catch { live = null; }
  renderLive();
}, 2000);
setInterval(renderLive, 1000);
refresh();
