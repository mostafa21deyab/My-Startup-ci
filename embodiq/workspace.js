'use strict';
const $ = id => document.getElementById(id);
const names = { overview: 'Overview', incidents: 'Incidents', agents: 'Agents', plans: 'Plans', checklists: 'Checklists', notifications: 'Notifications', recorded: 'Recorded events' };
const kinds = { fault: ['Fault reported', 'red'], coverage: ['Missing coverage', 'gray'], rule: ['Rule interpretation', 'amber'], quality: ['Quality review', 'amber'] };
const escape = value => String(value ?? '').replace(/[&<>"']/g, character => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[character]));
const badge = (text, tone = '') => `<span class="badge ${tone}">${escape(text)}</span>`;
const time = value => value ? new Date(value).toLocaleTimeString('en-GB', { timeZone: 'UTC', hour12: false }) + ' UTC' : 'Time unavailable';
const date = value => value ? new Date(value).toLocaleDateString('en-GB', { timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric' }) : '';
let data = null, workflowData = null, agentData = null, overviewData = null, currentOverview = null, overviewReceived = 0, pending = false, live = null, liveReceived = 0;

// EN/DE language switch (#55): the incident explanation in the viewer's language. The site default applies until
// this viewer picks one in the header; the pick is kept in this browser only.
const LANGUAGE_KEY = 'embodiq-language';
let pickedLanguage = null;  // this page's pick, also when browser storage is unavailable
function viewerLanguage() {
  const choices = (workflowData?.languages?.choices || []).map(choice => choice.id);
  let chosen = pickedLanguage;
  try { chosen = chosen || localStorage.getItem(LANGUAGE_KEY); } catch {}
  return choices.includes(chosen) ? chosen : (workflowData?.languages?.site || 'en');
}
function renderLanguageSwitch() {
  const box = $('language-switch'), languages = workflowData?.languages;
  if (!box || !languages) return;
  const current = viewerLanguage();
  const html = languages.choices.map(choice => `<button type="button" data-language="${escape(choice.id)}" lang="${escape(choice.id)}" aria-pressed="${choice.id === current}" aria-label="${escape(choice.name)}">${escape(choice.id.toUpperCase())}</button>`).join('');
  if (box.innerHTML !== html) box.innerHTML = html;  // unchanged on background refresh: keeps keyboard focus
  box.hidden = false;
}
document.addEventListener('click', event => {
  const choice = event.target.closest('[data-language]');
  if (!choice) return;
  pickedLanguage = choice.dataset.language;
  try { localStorage.setItem(LANGUAGE_KEY, pickedLanguage); } catch {}
  renderLanguageSwitch();
  $('language-switch').querySelector(`[data-language="${choice.dataset.language}"]`)?.focus();
  const selected = state();
  if (selected.event && ['incidents','plans','checklists','agents'].includes(selected.view)) renderTeamDetail(selected.event);
});
const detailPath = identifier => '/api/incidents/' + identifier + '?lang=' + encodeURIComponent(viewerLanguage());
const EXPLANATION_WORDS = {
  en: {model: 'Local model · checked against the evidence pack', fallback: 'Template fallback · model text not shown',
       writing: 'Template · local model writing', template: 'Template · from the evidence pack', safety: 'Safety step',
       pack: 'Evidence pack', approved: sop => `Safety step — approved wording (${{de: 'German', en: 'English'}[sop] || sop})`,
       open: id => `Open evidence #${id}`,
       notYet: 'The local model has not worded this explanation in English. It words the site language live; other languages on request.',
       ask: 'Word in English with the local model'},
  de: {model: 'Lokales Modell · gegen das Evidenzpaket geprüft', fallback: 'Vorlage als Ersatz · Modelltext nicht gezeigt',
       writing: 'Vorlage · lokales Modell schreibt', template: 'Vorlage · aus dem Evidenzpaket', safety: 'Sicherheitsschritt',
       pack: 'Evidenzpaket', approved: sop => `Sicherheitsschritt — freigegebener Wortlaut (${{de: 'Deutsch', en: 'Englisch'}[sop] || sop})`,
       open: id => `Beleg #${id} öffnen`,
       notYet: 'Das lokale Modell hat diese Erklärung noch nicht auf Deutsch formuliert. Es formuliert live die Sprache des Standorts, andere Sprachen auf Anfrage.',
       ask: 'Mit dem lokalen Modell auf Deutsch formulieren'},
};

function state() {
  const params = new URLSearchParams(location.search);
  return { view: names[params.get('view')] ? params.get('view') : 'incidents', event: params.get('event'),
    status: params.get('status') || '', q: params.get('q') || '', kind: kinds[params.get('kind')] ? params.get('kind') : '' };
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
  const teamView = ['overview','incidents','notifications','plans','checklists','agents'].includes(state().view);
  return `<div class="intro"><div><h1>${escape(title)}</h1><p>${escape(description)}</p>${teamView ? '' : `<div class="recorded-window">${escape(date(data.window.start))} · ${escape(time(data.window.start))} – ${escape(time(data.window.end))}</div>`}</div>${badge(teamView ? 'Local workflow' : 'Recorded history', 'gray')}</div>`;
}
function render() {
  if (!data) return;
  const selected = state();
  $('view-name').textContent = names[selected.view];
  for (const link of document.querySelectorAll('[data-view]')) {
    link.href = url({ view: link.dataset.view, event: null, q: null, kind: null, status: null });
    if (link.dataset.view === selected.view) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  $('nav-count').textContent = overviewData?.counts.attention ?? 0;
  $('notification-count').textContent = overviewData?.counts.unread_notifications || '';
  const warning = data.window.truncated ? '<p class="notice">Evidence response truncated. Some records are omitted; narrow the window in the detailed evidence view. Missing rows do not prove an event did not occur.</p>' : '';
  let content;
  if (selected.view === 'recorded') {
    content = intro('Recorded incidents', 'Inspect source events and their supporting evidence before using the saved team workflow.') + warning +
      `<div class="split"><section class="inbox" aria-label="Recorded event inbox"><div class="filters"><input type="search" aria-label="Search recorded events" placeholder="Search events or sources…" value="${escape(selected.q)}"><div class="filter-row"><select aria-label="Event type"><option value="">All events</option>${Object.entries(kinds).map(([kind, [label]]) => `<option value="${kind}"${kind === selected.kind ? ' selected' : ''}>${label}</option>`).join('')}</select><span id="result-count"></span></div></div><div id="event-list"></div></section><section id="detail" class="detail" aria-label="Selected recorded event"></section></div>`;
  } else if (selected.view === 'incidents') {
    content = intro('Team incidents', 'Review collected facts and respond as a shared team. Detection settings are in Agents.') +
      `<div class="workflow-strip">${badge('Local workflow')}<span>${workflowData?.dataset ? 'History stays recorded. New monitored reports may notify configured stakeholders.' : 'Sync reports to attach this dataset. Existing reports import as recorded history.'}</span>${workflowData?.sync.more ? '<strong>More reports remain · sync the next bounded page.</strong>' : ''}<a href="${escape(url({view:'recorded', event:null}))}" data-route>Recorded source events ↗</a>${workflowData?.dataset ? '<details><summary>Dataset attachment</summary><p>Replacement files require a new recorded generation. Old references stay unavailable.</p><button type="button" data-attach>Attach as new recorded dataset</button></details>' : ''}</div>` +
      `<div class="split"><section class="inbox" aria-label="Team incident inbox"><div class="filters"><input type="search" aria-label="Search incidents" placeholder="Search incidents or sources…" value="${escape(selected.q)}"><div class="filter-row"><select aria-label="Incident status"><option value="">All statuses</option>${['open','acknowledged','resolved'].map(status => `<option value="${status}"${selected.status === status ? ' selected' : ''}>${status}</option>`).join('')}</select><span id="result-count"></span></div></div><div id="event-list"></div></section><section id="detail" class="detail" aria-label="Selected team incident"></section></div>`;
  } else if (['plans','checklists'].includes(selected.view)) {
    content = intro(selected.view === 'plans' ? 'Incident response plans' : 'Shared incident checklists',
      selected.view === 'plans' ? 'Review the response, procedure source and shared progress for each saved incident.' : 'Apply a suitable approved source and record shared step progress with your local actor label.') +
      `<div class="split"><section class="inbox" aria-label="Response plan inbox"><div class="filters"><input type="search" aria-label="Search incidents" placeholder="Search response plans…" value="${escape(selected.q)}"><div class="filter-row"><span id="result-count"></span></div></div><div id="event-list"></div></section><section id="detail" class="detail" aria-label="Selected response plan"></section></div>`;
  } else if (selected.view === 'notifications') {
    const notifications = workflowData?.notifications || [];
    content = intro('Notifications', 'Facts-first local notifications for configured stakeholders. No external messages are sent.') +
      `<section class="notifications">${notifications.map(item => `<article class="notification"><div>${badge(item.read_at ? 'Read' : 'Unread', item.read_at ? 'gray' : '')}<small>${escape(item.recipient)} · ${escape(item.response_team)}</small><h3><a href="${escape(item.href)}" data-route>${escape(item.title)}</a></h3><p>${escape(item.summary)}</p><small>${escape(item.asset_name || item.source)} · ${escape(item.location || 'Location not configured')}${item.demo_metadata ? ' · Demo metadata' : ''}</small><small>${escape(date(item.at))} · ${escape(time(item.at))}</small>${item.investigation ? `<p>${badge('Investigation: ' + item.investigation.status,'gray')} <a href="${escape(url({view:'agents',event:item.incident_id}))}" data-route>Read report & activity →</a></p>` : ''}</div>${item.read_at ? `<small>Read by ${escape(item.read_by)}</small>` : `<button data-read="${item.id}" type="button">Mark read</button>`}</article>`).join('') || '<div class="empty"><h2>No notifications</h2><p>Recorded imports do not send live alerts. Configure stakeholder labels and sync new monitored reports to receive local notifications.</p></div>'}</section>`;
  } else if (selected.view === 'overview') {
    const counts = overviewData?.counts;
    content = intro('Operations overview', 'Configured assets, current reported state and saved team follow-up.') +
      (counts ? `<div class="cards"><article class="card"><h3>Needs team attention</h3><div class="metric">${counts.attention}</div><p>Open or acknowledged · ${counts.incidents} total incidents</p></article><article class="card"><h3>Recovered · follow-up open</h3><div class="metric">${counts.recovered_follow_up}</div><p>Observed recovery does not resolve team work</p></article><article class="card"><h3>Checklist steps remaining</h3><div class="metric">${counts.remaining_steps}</div><p>Remaining steps across ${counts.checklists} checklists · ${counts.unread_notifications} unread alerts</p></article></div>` : '<p class="notice">Workflow counts unavailable.</p>') +
      `<div class="workflow-strip">${badge(watchLabel(agentData?.watch?.status),'gray')}<a href="${escape(url({view:'agents',event:null}))}" data-route>Review detection & automatic allowance →</a><a href="${escape(url({view:'incidents',event:null}))}" data-route>Open team incidents →</a></div><div id="overview-assets" class="source-grid"></div><details class="data-availability"><summary>Data availability</summary><p>${forecastAvailability(overviewData?.metrics?.forecast)}</p></details>`;
  } else if (selected.view === 'agents') {
    content = intro('Investigation agent', 'Bounded, read-only investigation of a saved incident. Human response stays separate.') +
      `${watchControls()}<div class="workflow-strip">${badge(agentData?.availability === 'configured' ? 'Local model ' + agentData.model : 'Not configured','gray')}<span>${agentData?.availability === 'configured' ? `${agentData.limits.max_rounds} rounds · ${agentData.limits.max_tools} reads · ${agentData.limits.deadline_seconds}s · ${agentData.limits.max_concurrent} concurrent / ${agentData.limits.max_pending} pending maximum` : escape(agentData?.setup || '')}</span></div><div class="split"><section class="inbox" aria-label="Investigation incident inbox"><div class="filters"><input type="search" aria-label="Search incidents" placeholder="Search incidents…" value="${escape(selected.q)}"><div class="filter-row"><span id="result-count"></span></div></div><div id="event-list"></div></section><section id="detail" class="detail" aria-label="Selected investigation"></section></div>`;
  }
  $('workspace').innerHTML = content;
  if (selected.view === 'recorded') {
    renderEvents();
    document.querySelector('[aria-label="Search recorded events"]').addEventListener('input', event => {
      history.replaceState({}, '', url({ q: event.target.value, event: null }));
      renderEvents();
    });
    document.querySelector('[aria-label="Event type"]').addEventListener('change', event => navigate({ kind: event.target.value, event: null }));
  }
  if (['incidents','plans','checklists','agents'].includes(selected.view)) {
    renderTeamEvents();
    document.querySelector('[aria-label="Search incidents"]').addEventListener('input', event => {
      history.replaceState({}, '', url({q: event.target.value, event:null})); renderTeamEvents();
    });
    document.querySelector('[aria-label="Incident status"]')?.addEventListener('change', event => navigate({status:event.target.value,event:null}));
  }
  renderWatchForm();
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
  $('event-list').innerHTML = events.map(event => `<a class="event" href="${escape(url({ view: 'recorded', event: event.id }))}" data-event="${escape(event.id)}" aria-current="${event === current}"><div class="event-top">${badge(...kinds[event.kind])}<time datetime="${escape(event.recorded_at)}">${escape(time(event.recorded_at))}</time></div><h3>${escape(event.title)}</h3><small>${escape(event.source)}</small></a>`).join('') || `<div class="empty">${data.events.length ? 'No matching recorded events.' : 'No source events available.'}</div>`;
  $('event-list').onkeydown = event => inboxKey(event, events);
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
  $('detail').innerHTML = `<div class="detail-heading"><div class="eyebrow">Recorded event · ${escape(date(current.recorded_at))}</div><h2>${escape(current.title)}</h2><div class="identity"><span class="avatar" aria-hidden="true">□</span><strong>${escape(current.source)}</strong><span class="muted">·</span><span class="muted">Location not configured</span>${badge(...kinds[current.kind])}</div></div><div class="detail-grid"><div class="story"><div class="eyebrow">What happened</div><p class="summary">${escape(current.summary)}</p><div class="section-label"><h3>Event log</h3><a href="${escape(evidenceLink())}">Full timeline ↗</a></div><ol class="event-log">${log.slice(0, 8).map(item => `<li class="${item.type === 'Collection' ? 'collection' : ''}"><time datetime="${escape(item.time)}">${escape(time(item.time))} · ${item.type}</time><p>${escape(item.text)}${item.quality ? badge(item.quality, item.quality === 'Good quality' ? '' : 'amber') : ''}</p>${item.id ? `<a href="${escape(evidenceLink(item.id))}">Inspect report #${item.id} →</a>` : ''}</li>`).join('') || `<li class="collection"><time>${escape(time(current.recorded_at))} · Collection</time><p>Gap began before this window. See the full timeline for its boundary.</p></li>`}</ol>${log.length > 8 ? `<a href="${escape(evidenceLink())}">${log.length - 8} more supporting records →</a>` : ''}<div id="current-assessment"></div></div><aside class="action-panel" aria-label="Evidence and next action"><section><div class="eyebrow">Likely explanation</div><h3>${current.kind === 'rule' ? 'Declared rule interpretation' : 'Physical cause unresolved'}</h3><p>${escape(current.explanation)}</p></section><section><div class="eyebrow">Missing evidence</div><p>${escape(current.missing)}</p>${current.kind === 'coverage' && current.end ? `<p>Subscription restored ${escape(time(current.end))}. The earlier gap remains unknown.</p>` : ''}</section><section><div class="eyebrow">Next action</div><h3>Review the supporting records</h3><div class="evidence-links">${current.evidence_ids.map(id => `<a href="${escape(evidenceLink(id))}">Report #${id}</a>`).join('')}</div><a href="${escape(evidenceLink())}">Quality, timestamps & decoded reports ↗</a></section><section><div class="eyebrow">Response team</div><p>This is a recorded event. Open Team incidents to use the saved shared workflow.</p>${badge('Investigator not configured', 'gray')}</section><details><summary class="muted">Source identity</summary><p>${escape(current.endpoint)}</p></details></aside></div>`;
  renderLive();
}
function renderTeamEvents() {
  const selected = state(), query = selected.q.toLocaleLowerCase();
  const incidents = (workflowData?.incidents || []).filter(item => (!selected.status || item.status === selected.status) &&
    [item.title,item.source,item.endpoint,item.asset_name,item.location || '',item.response_team].some(value => value.toLocaleLowerCase().includes(query)));
  const current = selected.event ? incidents.find(item => item.id === selected.event) : incidents[0];
  if (current && !selected.event) history.replaceState({}, '', url({event:current.id}));
  $('result-count').textContent = incidents.length + ' incidents';
  $('event-list').innerHTML = incidents.map(item => `<a class="event" href="${escape(url({view:selected.view,event:item.id}))}" data-event="${escape(item.id)}" aria-current="${item === current}"><div class="event-top">${badge(item.status, item.status === 'resolved' ? 'gray' : '')}<time>${escape(time(item.recorded_at))}</time></div><h3>${escape(item.title)}</h3><small>${escape(item.asset_name)} · ${item.origin === 'live' ? 'New monitored episode' : 'Recorded history'}</small>${selected.view === 'agents' ? `<small data-agent-status="${escape(item.id)}">${escape(agentData?.runs.find(run => run.incident_id === item.id)?.status || 'No runs')}</small>` : ''}${['plans','checklists'].includes(selected.view) ? `<small>${listProgress(item.id)}</small>` : ''}</a>`).join('') || '<div class="empty">No matching team incidents.</div>';
  $('event-list').onkeydown = event => inboxKey(event, incidents);
  if (current || selected.event && !selected.q && !selected.status) renderTeamDetail(current?.id || selected.event);
  else $('detail').innerHTML = `<div class="empty"><h2>${selected.event ? 'Incident not in this inbox' : 'No saved incidents yet'}</h2><p>${selected.event ? 'Clear filters or choose an incident. Direct links remain available after reopening.' : 'Use Sync reports to import recorded history and process new reports. A stopped report alone does not establish failure.'}</p></div>`;
}
function inboxKey(event, items) {
  if (!['ArrowDown','ArrowUp','Home','End'].includes(event.key) || !items.length) return;
  event.preventDefault();
  const index = items.findIndex(item => item.id === event.target.closest('[data-event]')?.dataset.event);
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : Math.max(0, Math.min(items.length - 1, index + (event.key === 'ArrowDown' ? 1 : -1)));
  if (state().event !== items[next].id) navigate({event:items[next].id});
  document.querySelectorAll('[data-event]')[next].focus();
}
async function renderTeamDetail(identifier) {
  $('detail').innerHTML = '<div class="empty" role="status">Loading incident…</div>';
  try {
    const item = await readJSON(detailPath(identifier));
    if (!['incidents','plans','checklists','agents'].includes(state().view) || state().event !== identifier) return;
    if (state().view === 'agents') {
      $('detail').innerHTML = `<div class="detail-heading"><div class="eyebrow">Saved incident</div><h2>${escape(item.title)}</h2><div class="identity"><strong>${escape(item.asset_name)}</strong><span class="muted">${escape(item.location || 'Location not configured')}</span>${item.demo_metadata ? badge('Demo metadata','amber') : ''}</div><p>${escape(item.summary)}</p><a href="${escape(url({view:'incidents',event:item.id}))}" data-route>Incident & source facts →</a></div><div class="plan-body" id="investigation-panel"></div>`;
      renderInvestigation(item, true); return;
    }
    if (state().view !== 'incidents') { renderPlanDetail(item); return; }
    $('detail').innerHTML = `<div class="detail-heading"><div class="eyebrow">${item.origin === 'live' ? 'New monitored episode' : 'Recorded history'} · ${escape(date(item.recorded_at))}</div><h2>${escape(item.title)}</h2><div class="identity"><span class="avatar">□</span><strong>${escape(item.asset_name)}</strong><span class="muted">${escape(item.location || 'Location not configured')}</span>${badge(item.status)}${badge(...kinds[item.kind])}${item.demo_metadata ? badge('Demo metadata','amber') : ''}</div></div><div class="detail-grid"><div class="story"><div class="eyebrow">What happened · ${item.kind === 'rule' ? 'declared simulator interpretation' : 'source facts'}</div><p class="summary">${escape(item.summary)}</p><div class="section-label"><h3>Event log</h3><span class="muted">Version ${item.version}</span></div><ol class="event-log">${item.activity.slice().reverse().map(activity => `<li class="${activity.actor === 'Evidence sync' ? 'collection' : ''}"><time>${escape(time(activity.at))} · ${escape(activity.actor)}</time><p><strong>${escape(activity.action)}</strong> ${escape(activity.note)}</p></li>`).join('')}</ol><section><h3>Supporting source records</h3><div class="evidence-links">${item.references.map(ref => `<button type="button" data-reference="${escape(ref.url)}">${ref.kind === 'diagnostic' ? 'Collection record' : 'Report'} #${ref.row_id}</button>`).join('')}</div></section>${explanationSection(item)}${followUpSection(item)}${deviationSection(item)}${likelyCausesSection(item)}${caseMemorySection(item)}${earlyWarningSection(item)}<div id="current-assessment"></div></div><aside class="action-panel" aria-label="Shared response actions"><section><div class="eyebrow">Response team</div><h3>${escape(item.response_team)}</h3><p>${item.stakeholders.length ? item.stakeholders.map(escape).join(' · ') : 'Stakeholder recipients not configured'}</p><small>Shared ownership · local actor labels</small></section><section><div class="eyebrow">Observed recovery</div>${badge(item.recovery === 'reported' ? 'Recovery reported' : 'Unconfirmed', 'gray')}<p>${item.recovered_at ? escape(time(item.recovered_at)) + (item.kind === 'coverage' ? '. Earlier missing coverage remains unknown.' : '. A usable clearing report was recorded.') : 'No supported clearing report has been synchronized.'}</p><p>Recovery and team resolution are separate.</p></section><form id="transition-form"><div class="eyebrow">Team response</div><label>Status<select name="status" aria-label="Team incident status">${['open','acknowledged','resolved'].map(status => `<option value="${status}"${item.status === status ? ' selected' : ''}>${status}</option>`).join('')}</select></label><label>Outcome note<textarea name="note" aria-label="Resolution outcome note" maxlength="2000" rows="3" placeholder="Required to resolve">${escape(item.resolution_note || '')}</textarea></label>${item.confirmed_cause ? '' : `<fieldset class="confirmed-fields" data-when-resolved${item.status === 'resolved' ? '' : ' hidden'}><legend>Confirmed cause · optional</legend>${causeFields(item)}<small>Tick nothing to resolve with no cause found.</small></fieldset>`}<button type="submit">Save team response</button><small>Uses your local label above. Conflicting changes require review.</small></form>${confirmedPanel(item)}<section><div class="eyebrow">Incident response plan</div>${planBadge(item.response_plan)}<p>${item.response_plan.checklist ? 'Shared checklist progress is saved separately from observed recovery and resolution.' : item.response_plan.state === 'ready' ? 'An applicable approved source is available for review.' : escape(item.response_plan.review_task)}</p><a href="${escape(url({view:'plans',event:item.id}))}" data-route>Open response plan →</a></section><section id="investigation-panel"></section><details><summary>Source identity</summary><p>${escape(item.source)}<br>${escape(item.endpoint)}</p><small>Dataset ${escape(item.dataset_id)} · exact report signatures are verified on inspection.</small></details></aside></div>`;
    renderInvestigation(item, false);
    const transition = $('transition-form');
    transition.elements.status.addEventListener('change', () => {
      const fields = transition.querySelector('[data-when-resolved]');
      if (fields) fields.hidden = transition.elements.status.value !== 'resolved';
    });
    transition.addEventListener('submit', async event => {
      event.preventDefault(); const form = new FormData(event.target);
      const body = {version:item.version,actor:actor(),status:form.get('status'),note:form.get('note')};
      const confirmed = form.get('status') === 'resolved' && !item.confirmed_cause ? readCauses(event.target) : null;
      if (confirmed) body.confirmed_cause = confirmed;
      await action('/api/incidents/' + identifier + '/transition', body);
    });
    $('correction-form')?.addEventListener('submit', async event => {
      event.preventDefault();
      const confirmed = readCauses(event.target);
      if (!confirmed) { showError('Tick at least one cause for the correction.'); return; }
      await action('/api/incidents/' + identifier + '/confirmed-cause', {version:item.version,actor:actor(),
        corrects:item.confirmed_cause.id,reason:new FormData(event.target).get('reason'),confirmed_cause:confirmed});
    });
    renderLive();
  } catch (error) { if ($('detail')) $('detail').textContent = error.message; }
}
// Confirmed cause: a human record (known causes from the incident's list, or Other text, plus the fix and time taken).
function causeFields(item) {
  return `<div class="cause-choices">${item.known_causes.map(cause => `<label class="check"><input type="checkbox" name="cause" value="${escape(cause.id)}">${escape(cause.name)}</label>`).join('')}<label class="check"><input type="checkbox" name="other">Other</label><label>Other cause<input name="other_text" maxlength="200" aria-label="Other cause" placeholder="Describe what failed"></label></div><label>Fix<textarea name="fix" aria-label="Fix" maxlength="2000" rows="2" placeholder="What was done"></textarea></label><label>Time taken (minutes)<input name="minutes" type="number" min="1" max="10080" step="1" aria-label="Time taken (minutes)"></label>`;
}
function readCauses(form) {
  const data = new FormData(form);
  const causes = data.getAll('cause').map(id => ({known_cause:id}));
  if (data.get('other')) causes.push({other:String(data.get('other_text') || '')});
  if (!causes.length) return null;
  return {causes, fix:String(data.get('fix') || ''), time_taken_minutes:Number(data.get('minutes') || 0)};
}
function causeRecord(record) {
  return `<li data-confirmed-record="${record.id}"><div>${record.current ? badge('Current') : badge('Corrected by #' + record.corrected_by, 'gray')} <small>Record #${record.id}${record.corrects ? ' · corrects #' + record.corrects : ''}</small></div><ul>${record.causes.map(cause => `<li>${escape(cause.name)}</li>`).join('')}</ul><p>Fix: ${escape(record.fix)} · ${record.time_taken_minutes} min</p>${record.reason ? `<p>Reason: ${escape(record.reason)}</p>` : ''}<small>${escape(record.recorded_by)} · ${escape(date(record.recorded_at))} ${escape(time(record.recorded_at))}</small></li>`;
}
function confirmedPanel(item) {
  const current = item.confirmed_cause;
  if (!current) return item.status === 'resolved' ? '<section id="confirmed-cause"><div class="eyebrow">Confirmed cause</div><p>None recorded. Resolved with no cause found.</p></section>' : '';
  const earlier = item.confirmed_cause_history.filter(record => !record.current).reverse();
  return `<section id="confirmed-cause" aria-label="Confirmed cause"><div class="eyebrow">Confirmed cause · human record</div><ol class="confirmed-records">${causeRecord(current)}</ol>${earlier.length ? `<details><summary>Earlier records (${earlier.length})</summary><ol class="confirmed-records">${earlier.map(causeRecord).join('')}</ol></details>` : ''}<details><summary>Correct confirmed cause</summary><form id="correction-form"><small>Saves a new linked record. The original is kept.</small>${causeFields(item)}<label>Reason<textarea name="reason" aria-label="Correction reason" maxlength="500" rows="2" placeholder="Why the record was wrong"></textarea></label><button type="submit">Save correction</button></form></details></section>`;
}
function deviationSection(item) {
  const list = item.deviations || [];
  const score = item.health_score;
  if (!list.length && !score) return '';
  const items = list.length ? `<ul>${list.map(d => `<li><p>${escape(d.label)}</p><small>${escape(d.inference)} · reports #${d.evidence.first_observation_id}–#${d.evidence.last_observation_id}</small></li>`).join('')}</ul>` : '<p>No band deviation held when it opened.</p>';
  const health = score ? `<p class="health-score">${escape(score.label)}</p><small>${escape(score.inference)} · reports #${score.evidence.first_observation_id}–#${score.evidence.last_observation_id}</small>` : '';
  return `<section class="deviations"><div class="section-label"><h3>Deviations from the healthy baseline</h3>${badge('Inference','amber')}</div>${items}${health}<p class="muted">Inferred from the evidence when this incident opened; not a reported state.</p></section>`;
}
function forecastAvailability(forecast) {
  if (!forecast || forecast === 'unavailable') return 'Throughput, forecasts and production orders are unavailable. No order or capacity inputs are configured.';
  return `Early warning runs: ${escape(forecast.label)}. Throughput and production orders are unavailable. No order or capacity inputs are configured.`;
}
function earlyWarningLines(warning) {
  return `<p class="early-warning">${escape(warning.label)}</p>${warning.detail ? `<small>${escape(warning.detail)}</small>` : ''}${warning.cause ? `<small>${escape(warning.cause)}</small>` : ''}`;
}
function earlyWarningSection(item) {
  const view = item.early_warning;
  if (!view) return '';
  const warned = view.warnings.length ? `<ul>${view.warnings.map(w => `<li><p>${escape(w.label)}</p><small>${escape(w.method)} · ${escape(w.lead_hours)} h ahead · ${escape(w.detail)}</small></li>`).join('')}</ul>` : '';
  const detail = view.detail && !view.warnings.length ? `<p>${escape(view.detail)}</p>` : '';
  return `<section class="deviations early-warning-section"><div class="section-label"><h3>${escape(view.label)}</h3>${badge('Inference','amber')}</div>${warned}${detail}<p class="muted">Forecast from the stroke times reported before this incident; not a reported state.</p></section>`;
}
// The incident explanation (#53): a fixed template's wording of the evidence pack. Each statement cites the evidence
// it rests on; each citation opens the signature-checked original report. SOP steps are shown verbatim, in the SOP's
// own language, safety steps marked. In the viewer's language (#55): a non-safety step the local model phrased in
// another language than the SOP's is marked with its language. Safety steps are only ever the SOP's approved
// wording (spec story 33); when the viewer reads another language, a code-owned label says so.
function explanationSection(item) {
  const explained = item.explanation, pack = item.evidence_pack;
  if (!explained || !pack) return '';
  const language = explained.language || 'en', words = EXPLANATION_WORDS[language] || EXPLANATION_WORDS.en;
  const byId = new Map(pack.evidence.map(e => [e.id, e]));
  const cite = ids => ids.length ? `<span class="citations">${ids.map(id => `<button type="button" data-reference="${escape(byId.get(id)?.url || '/api/references/' + id)}" aria-label="${escape(words.open(id))}">#${id}</button>`).join('')}</span>` : '';
  const sop = pack.procedure?.language;
  const safety = sop && sop !== language ? words.approved(sop) : words.safety;
  const steps = list => list.length ? `<ol class="sop-steps"${sop ? ` lang="${escape(sop)}"` : ''}>${list.map(s => `<li class="${s.safety ? 'safety' : ''}" data-step="${escape(s.id)}">${s.safety ? `<span class="badge red" lang="${escape(language)}">${escape(safety)}</span>` : ''}<p${s.language ? ` lang="${escape(s.language)}"` : ''}>${escape(s.instruction)}</p><small>${escape(s.section)}</small></li>`).join('')}</ol>` : '';
  const sections = explained.sections.map(section => `<section data-section="${escape(section.id)}"><h4>${escape(section.heading)}</h4><ul>${section.lines.map(line => `<li><p>${escape(line.text)}</p>${cite(line.evidence)}</li>`).join('')}</ul>${steps(section.steps || [])}</section>`).join('');
  // Which path wrote it is always shown (#54): the local model's checked text, the template as a fallback with the
  // reason the model's text is not shown, or the template alone while the model has not written.
  const writing = (item.investigation?.runs || []).some(run => ['queued','running'].includes(run.status));
  const label = explained.writer === 'model' ? badge(words.model)
    : explained.fallback ? badge(words.fallback, 'amber')
    : badge(writing ? words.writing : words.template, 'gray');
  const reason = explained.fallback ? `<p class="writer-fallback source-warning" role="status">${escape(explained.fallback.reason)}</p>` : '';
  // A run words only the site's language live (#59); another language is worded when the viewer asks for it.
  const askable = explained.writer === 'template' && !explained.fallback && !writing && item.investigation?.availability === 'configured';
  const ask = askable ? `<p class="word-request"><span class="muted">${escape(words.notYet)}</span><button type="button" data-word-language="${escape(language)}" data-incident="${escape(item.id)}" data-version="${item.version}">${escape(words.ask)}</button></p>` : '';
  return `<section class="explanation" id="incident-explanation" lang="${escape(language)}" aria-label="${escape(explained.title || 'Incident explanation')}" data-writer="${escape(explained.writer)}${explained.fallback ? '-fallback' : ''}"><div class="section-label"><h3>${escape(explained.title || 'Incident explanation')}</h3>${label}</div>${reason}${ask}${sections}<p class="muted">${escape(explained.notice)} ${escape(words.pack)} ${escape(explained.pack_id)}.</p></section>`;
}
// Follow-up questions (#56): three suggested from the evidence pack, or the person's own. The local model answers from
// the pack alone; code checks the answer. A rejected or missing model answer shows the retrieval baseline (the pack's
// own lines matching the question) as a labelled fallback; no support shows "not in the evidence".
function followUpAnswer(answer, pack) {
  const byId = new Map(pack.evidence.map(e => [e.id, e]));
  const cite = ids => ids.length ? `<span class="citations">${ids.map(id => `<button type="button" data-reference="${escape(byId.get(id)?.url || '/api/references/' + id)}" aria-label="Open evidence #${id}">#${id}</button>`).join('')}</span>` : '';
  const lang = pack.procedure?.language;
  const label = answer.answerer === 'model' ? badge(answer.status === 'answered' ? 'Local model · checked against the evidence pack' : 'Local model · not in the evidence', answer.status === 'answered' ? '' : 'gray')
    : answer.fallback ? badge('Retrieval fallback · model answer not shown', 'amber') : badge('Retrieval · local model off', 'gray');
  const reason = answer.fallback ? `<p class="writer-fallback source-warning" role="status">${escape(answer.fallback.reason)}</p>` : '';
  const body = answer.status === 'not_in_evidence' ? `<p class="not-in-evidence">${escape(answer.refusal)}</p>`
    : `<ul>${answer.lines.map(line => `<li><p>${escape(line.text)}</p>${cite(line.evidence)}</li>`).join('')}</ul>${answer.steps.length ? `<ol class="sop-steps"${lang ? ` lang="${escape(lang)}"` : ''}>${answer.steps.map(s => `<li class="${s.safety ? 'safety' : ''}" data-step="${escape(s.id)}">${s.safety ? `<span class="badge red" lang="en">Safety step</span>` : ''}<p>${escape(s.instruction)}</p><small lang="en">${escape(s.id)} · ${escape(s.section)}</small></li>`).join('')}</ol>` : ''}`;
  return `<li class="follow-up-answer" data-answerer="${escape(answer.answerer)}${answer.fallback ? '-fallback' : ''}" data-status="${escape(answer.status)}"><div class="section-label"><h4>${escape(answer.question)}</h4>${label}</div>${reason}${body}<small>${escape(answer.notice)}</small></li>`;
}
function followUpSection(item) {
  const view = item.follow_up, pack = item.evidence_pack;
  if (!view || !pack) return '';
  return `<section class="explanation follow-up" id="follow-up-questions" aria-label="Follow-up questions" data-incident="${escape(item.id)}"><div class="section-label"><h3>Follow-up questions</h3>${badge('From this evidence pack only', 'gray')}</div><div class="suggested">${view.suggested.map(q => `<button type="button" data-question="${escape(q)}">${escape(q)}</button>`).join('')}</div><form id="follow-up-form"><label for="follow-up-text">Your question</label><div class="ask-row"><input id="follow-up-text" name="question" maxlength="300" required autocomplete="off" placeholder="Ask about this incident episode"><button type="submit">Ask</button></div></form><p class="muted follow-up-status" role="status" aria-live="polite"></p><ol class="follow-up-answers">${view.answers.map(a => followUpAnswer(a, pack)).join('')}</ol><p class="muted">Answers use only this incident episode's evidence pack and SOP. The local model gets no tools and cannot change anything. Code checks every number, unit, component, cause, step and evidence ID; an answer that fails is not shown.</p></section>`;
}
async function askFollowUp(question) {
  const panel = $('follow-up-questions');
  if (!panel || !question.trim()) return;
  const status = panel.querySelector('.follow-up-status'), controls = panel.querySelectorAll('button,input');
  for (const control of controls) control.disabled = true;
  status.textContent = 'Answering from the evidence pack…';
  $('error').hidden = true;
  try {
    // A local model answer can take a minute on a laptop; the server bounds it.
    const result = await readJSON(`/api/incidents/${encodeURIComponent(panel.dataset.incident)}/questions`, {method:'POST', signal:AbortSignal.timeout(150000), headers:{'Content-Type':'application/json','X-Embodiq-Token':workflowData.write_token}, body:JSON.stringify({question})});
    const item = await readJSON(detailPath(encodeURIComponent(panel.dataset.incident)));
    const current = $('follow-up-questions');
    if (current && current.dataset.incident === item.id) { item.follow_up = result.follow_up; current.outerHTML = followUpSection(item); }
  } catch (error) {
    status.textContent = '';
    showError('Follow-up question not answered. ' + error.message);
  } finally {
    for (const control of controls) if (control.isConnected) control.disabled = false;
  }
}
document.addEventListener('click', event => {
  const asked = event.target.closest('[data-question]');
  if (asked) askFollowUp(asked.dataset.question);
});
document.addEventListener('submit', event => {
  if (event.target.id !== 'follow-up-form') return;
  event.preventDefault();
  askFollowUp(event.target.elements.question.value);
});
function caseMemorySection(item) {
  const view = item.case_memory;
  if (!view) return '';
  const opened = value => `${escape(date(value))} ${escape(time(value))}`;
  const link = (id, text) => `<a href="${escape(url({event:id}))}" data-route>${text}</a>`;
  const cases = view.cases.map(c => `<li class="case-match"><p><strong>Matches case #${escape(c.case)}</strong> · ${c.causes.map(escape).join(' + ')}</p><small>Fix: ${escape(c.fix)} · ${escape(c.time_taken_minutes)} min · ${link(c.incident_id, `episode opened ${opened(c.opened_at)}`)} · distance ${escape(c.distance)}</small></li>`).join('');
  const counts = view.disagree ? `<p class="case-counts">The close cases disagree: ${view.counts.map(c => `${escape(c.name)} × ${escape(c.count)}`).join(' · ')}</p>` : '';
  const similar = view.similar_episodes.map(s => `<li class="similar-episode"><p>Similar episode · no cause found last time</p><small>${link(s.incident_id, `episode opened ${opened(s.opened_at)}`)}${s.resolution_note ? ' · ' + escape(s.resolution_note) : ''} · distance ${escape(s.distance)}</small></li>`).join('');
  const recurrence = view.recurrence ? `<p class="recurrence">${escape(view.recurrence.text)}</p>` : '';
  const none = !view.cases.length && !view.similar_episodes.length ? `<p>${view.fingerprint ? 'No earlier episode on this station is close enough.' : 'No fingerprint: too few reports before this episode.'}</p>` : '';
  const backend = `<small class="case-backend">${escape(view.backend.title)}${view.fallback ? ' · fallback: ' + escape(view.fallback_reason || 'TSPulse not loaded') : ''}</small>`;
  const below = view.below_level ? `<p class="below-level notice">${escape(view.below_level)}</p>` : '';
  return `<section class="deviations case-memory"><div class="section-label"><h3>Case memory</h3>${badge('Inference','amber')}</div>${below}${recurrence}${cases ? `<ul>${cases}</ul>` : ''}${counts}${similar ? `<ul>${similar}</ul>` : ''}${none}${backend}<p class="muted">${escape(view.label)}</p>${view.measured ? `<p class="measured-confidence muted">${escape(view.measured)}</p>` : ''}<p class="muted">Compared only with episodes the team had recorded before this one opened. Inferred from the evidence; not a confirmed cause.</p></section>`;
}
function likelyCausesSection(item) {
  const named = item.likely_causes;
  if (!named) return '';
  const check = named.unfamiliar;
  if (check && check.flag) {
    const sop = check.first_checks;
    const steps = sop ? `<div class="first-checks"><h4>Generic first checks · ${escape(sop.title)}</h4><small>Approved SOP ${escape(sop.id)} v${escape(sop.version)} · ${escape(sop.source.title)}, ${escape(sop.source.section)}</small><ol${sop.language ? ` lang="${escape(sop.language)}"` : ''}>${sop.steps.map(step => `<li>${escape(step.instruction)}</li>`).join('')}</ol></div>` : '<p>No approved generic first-checks SOP applies here. Ask the response team for a suitable approved source.</p>';
    return `<section class="deviations likely-causes unfamiliar"><div class="section-label"><h3>${escape(check.label)}</h3>${badge('Inference','amber')}</div><p>${escape(check.text)}</p>${steps}<p class="muted">${escape(check.inference)} · reports #${named.evidence.first_observation_id}–#${named.evidence.last_observation_id}. Inferred from the evidence; not a confirmed cause.</p></section>`;
  }
  const causes = named.causes.length ? `<ul>${named.causes.map(c => `<li><p>${escape(c.name)}</p><small title="Conformal p-value: how typical this evidence is of the incidents of that known cause the model was calibrated on. Not the chance that this is the cause.">conformal p-value ${escape(c.p_value)} (not the chance this is the cause)${c.below_level ? ' · the most supported cause; below the confidence level' : ''}${c.shared ? ' · one shared cause for ' + c.stations.map(escape).join(' and ') : ''}</small></li>`).join('')}</ul>` : '<p>No known cause reaches this confidence level.</p>';
  const missing = named.missing_sensors.length ? `<p class="muted">Not reported here: ${named.missing_sensors.map(escape).join(', ')}. Named from the other signals.</p>` : '';
  const separating = (named.separating_sensors || []).map(s => `<p class="separating-sensor">${escape(s.text)}</p>`).join('');
  const measured = named.measured ? `<p class="measured-confidence muted">${escape(named.measured.text)}</p>` : '';
  return `<section class="deviations likely-causes"><div class="section-label"><h3>${escape(named.label)}</h3>${badge('Inference','amber')}</div>${measured}${causes}${separating}${missing}<p class="muted">${escape(named.inference)} · reports #${named.evidence.first_observation_id}–#${named.evidence.last_observation_id}. Inferred from the evidence; not a confirmed cause.</p></section>`;
}
function renderInvestigation(item, full) {
  const target = $('investigation-panel');
  if (!target) return;
  const info = item.investigation, run = info.runs[0], active = info.runs.some(value => ['queued','running'].includes(value.status));
  const configured = info.availability === 'configured';
  const label = run?.status || (configured ? 'Ready' : 'Not configured');
  target.innerHTML = `<div class="section-label"><h3>Investigation</h3>${badge(label, run?.status === 'failed' ? 'red' : 'gray')}</div>
    ${!configured ? `<p>${escape(info.setup || '')}</p>` : ''}
    <button type="button" data-investigate="${escape(item.id)}" data-version="${item.version}"${!configured || active ? ' disabled' : ''}>${active ? 'Investigation in progress' : run ? 'Run new investigation' : 'Run investigation'}</button>
    ${run ? `<p role="status">${escape(run.status)} · ${run.rounds} model rounds · ${run.tool_calls} reads</p>${run.error ? `<p class="source-warning" role="alert">${escape(run.error)}</p>` : ''}<small>${escape(run.model)} · ${escape(date(run.created_at))} ${escape(time(run.created_at))}</small>` : '<p>No investigation has run for this incident.</p>'}
    ${full ? run ? investigationReport(run) : '<p>Only the selected incident snapshot and applicable approved procedures can be read. Source text cannot grant permissions.</p>' : `<a href="${escape(url({view:'agents',event:item.id}))}" data-route>Report & activity →</a>`}`;
}
function investigationReport(run) {
  const result = run.result;
  if (result?.kind === 'explanation') {
    const shown = result.writer === 'model' ? 'The local model\'s text passed the check and is shown.' : `The template is shown. ${result.fallback ? result.fallback.reason : ''}`;
    return `<article class="agent-report explanation-run"><div class="section-label"><h3>Incident explanation written</h3>${badge(result.writer === 'model' ? 'Local model' : 'Template fallback', result.writer === 'model' ? '' : 'amber')}</div><p>${escape(shown)}</p><small>Evidence pack ${escape(result.pack_id)} · checks passed: local model ${escape(result.model_score || '–')}, template ${escape(result.template_score)} · ${escape(result.seconds)} s</small></article>`;
  }
  const entries = values => values.map(entry => `<li><p>${escape(entry.text)}</p><div class="evidence-links">${entry.evidence_ids.map(id => `<button type="button" data-reference="/api/references/${id}">Scoped evidence #${id}</button>`).join('')}</div></li>`).join('');
  return `<p class="source-warning"><strong>Physical cause remains unresolved.</strong> Model text is an unverified interpretation. Citations verify the source reference, not a claimed physical cause.</p>
    ${result ? `<article class="agent-report"><div class="section-label"><h3>Model report</h3>${badge('Interpretation','amber')}</div><p class="summary">${escape(result.summary)}</p>
      <details><summary>Evidence-linked findings · ${result.findings.length}</summary><ul>${entries(result.findings)}</ul></details>
      <details><summary>Unverified hypotheses · ${result.likely_explanations.length}</summary><ul>${entries(result.likely_explanations)}</ul></details>
      <details open><summary>Unresolved causes & missing evidence</summary><ul>${[...result.unresolved_causes,...result.missing_evidence].map(value => `<li>${escape(value)}</li>`).join('')}</ul></details>
      <details><summary>Suggested approved-source steps · ${result.proposed_steps.length}</summary>${result.proposed_steps.length ? `<ol>${result.proposed_steps.map(step => `<li><p>${escape(step.instruction)}</p><small>${escape(step.source.title)} · ${escape(step.procedure_id)} v${escape(step.procedure_version)} · §${escape(step.section)} · ${escape(step.step_id)}${step.fictional ? ' · FICTIONAL DEMO ONLY' : ''}</small></li>`).join('')}</ol><p>Awaiting human review and action. Open the response plan to review current applicability and create or update a checklist.</p>` : '<p>No approved-source steps proposed. Review procedure suitability with the response team.</p>'}<a href="${escape(url({view:'plans',event:run.incident_id}))}" data-route>Review response plan →</a></details></article>` : ''}
    <details class="agent-activity"><summary>Read activity · ${run.activity.length} receipts</summary><ol>${run.activity.map(receipt => `<li>${escape(time(receipt.at))} · ${escape(receipt.tool)} · ${escape(receipt.outcome)}</li>`).join('') || '<li>No scoped reads recorded.</li>'}</ol></details>
    <details><summary>Evidence constraints & run history</summary><ul>${run.constraints.map(value => `<li>${escape(value)}</li>`).join('')}</ul><button type="button" data-run-context="/api/investigations/${escape(run.id)}">Inspect frozen context & report</button><p>Context was frozen when this run started. New reports and later procedure changes require human review or a new run.</p>${(agentData?.runs || []).filter(value => value.incident_id === run.incident_id).slice(1).map(value => `<p>${escape(value.status)} · ${escape(time(value.created_at))}<button type="button" data-run-context="/api/investigations/${escape(value.id)}">Inspect previous run</button></p>`).join('')}</details>`;
}
let investigationPolling = false;
setInterval(async () => {
  if (investigationPolling || !agentData?.runs.some(run => ['queued','running'].includes(run.status))) return;
  investigationPolling = true;
  try {
    agentData = await readJSON('/api/agents');
    for (const label of document.querySelectorAll('[data-agent-status]')) label.textContent = agentData.runs.find(run => run.incident_id === label.dataset.agentStatus)?.status || 'No runs';
    const selected = state();
    if (['incidents','agents'].includes(selected.view) && selected.event) {
      const item = await readJSON(detailPath(selected.event));
      if (state().event === selected.event && state().view === selected.view) {
        renderInvestigation(item, selected.view === 'agents');
        const panel = $('incident-explanation'), fresh = explanationSection(item);
        if (panel && fresh) panel.outerHTML = fresh;  // the run may have written the incident explanation
      }
    }
  } catch (error) { showError('Investigation progress unavailable. ' + error.message); }
  finally { investigationPolling = false; }
}, 800);
function listProgress(identifier) {
  const saved = workflowData?.checklists?.find(item => item.incident_id === identifier);
  return saved ? `${saved.progress.complete}/${saved.progress.total} steps complete · v${escape(saved.procedure_version)}` : 'No checklist · review procedure source';
}
function planBadge(plan) {
  const checklist = plan.checklist;
  return checklist ? badge(`${checklist.progress.complete}/${checklist.progress.total} steps complete`) : badge(plan.state === 'ready' ? 'Source ready for review' : 'Procedure needed', 'amber');
}
function sourceDescription(procedure) {
  return `${escape(procedure.source.title)} · ${escape(procedure.source.id)} · ${escape(procedure.source.section)}<small>${escape(procedure.id)} / version ${escape(procedure.version)}</small>`;
}
function sourceSteps(procedure) {
  return `<ol class="source-steps">${procedure.steps.map(step => `<li><strong>${escape(step.section)} · ${escape(step.id)}</strong><p>${escape(step.instruction)}</p></li>`).join('')}</ol>`;
}
function renderPlanDetail(item) {
  const plan = item.response_plan, checklist = plan.checklist, route = '/api/incidents/' + item.id;
  const sources = plan.applicable_procedures;
  $('detail').innerHTML = `<div class="detail-heading"><div class="eyebrow">Incident response · ${escape(item.response_team)}</div><h2>${escape(item.title)}</h2><div class="identity"><strong>${escape(item.asset_name)}</strong><span class="muted">${escape(item.location || 'Location not configured')}</span>${planBadge(plan)}${badge('Team: ' + item.status,'gray')}</div><div class="plan-links"><a href="${escape(url({view:'incidents',event:item.id}))}" data-route>Incident & event log ↗</a><a href="${escape(url({view:state().view === 'plans' ? 'checklists' : 'plans',event:item.id}))}" data-route>${state().view === 'plans' ? 'Shared checklist' : 'Response plan'} →</a></div></div>
    <div class="plan-body"><p class="summary">${escape(item.summary)}</p><section class="plan-context"><h3>Shared response team</h3><p>${escape(item.response_team)} · ${item.stakeholders.length ? item.stakeholders.map(escape).join(' · ') : 'Stakeholder recipients not configured'}</p><small>Observed recovery: ${escape(item.recovery)}. Checklist completion does not resolve this incident.</small><div class="evidence-links">${item.references.map(ref => `<button type="button" data-reference="${escape(ref.url)}">${ref.kind === 'diagnostic' ? 'Collection record' : 'Report'} #${ref.row_id}</button>`).join('')}</div></section>
    ${plan.catalog_error ? `<p class="notice catalog-notice">${escape(plan.catalog_error)}${checklist ? ' The retained source snapshot and shared progress remain available.' : ''}</p>` : ''}
    ${checklist ? `<section class="procedure-card"><div class="section-label"><h3>Applied procedure snapshot</h3>${badge(checklist.procedure.fictional ? 'FICTIONAL DEMO ONLY' : 'Source-declared approved', checklist.procedure.fictional ? 'amber' : 'gray')}</div><p>${escape(checklist.procedure.source.title)} · version ${escape(checklist.procedure.version)}</p><button type="button" data-source="${escape(checklist.source_url)}">Inspect retained procedure source</button><details><summary>Source provenance & checklist details</summary><p>${sourceDescription(checklist.procedure)}</p><small>Created by ${escape(checklist.created_by)} · ${escape(date(checklist.created_at))} ${escape(time(checklist.created_at))} · Checklist version ${checklist.version}</small>${checklist.catalog_state === 'unchanged' ? '<small>Current catalog matches this saved source signature.</small>' : ''}</details>${checklist.catalog_state !== 'unchanged' ? `<p class="source-warning">Current catalog source ${escape(checklist.catalog_state)}. These steps retain the originally applied source/version; review the change with the team.</p>` : ''}</section>
      <div class="section-label"><h3>Shared checklist</h3><span>${checklist.progress.complete} of ${checklist.progress.total} complete</span></div><ol class="checklist-steps">${checklist.steps.map(step => `<li><div><small>Source ${escape(step.section)} · ${escape(step.id)}</small><p>${escape(step.instruction)}</p><small>Last action: ${escape(step.updated_by)} · ${escape(date(step.updated_at))} ${escape(time(step.updated_at))}</small></div><form data-step="${escape(step.id)}"><label>Shared state<select aria-label="State for ${escape(step.id)}" name="state">${['pending','in-progress','complete'].map(value => `<option value="${value}"${value === step.state ? ' selected' : ''}>${value === 'in-progress' ? 'In progress' : value[0].toUpperCase()+value.slice(1)}</option>`).join('')}</select></label><button type="submit">Save step</button></form></li>`).join('')}</ol>
      <details class="checklist-history"><summary>Team activity · ${checklist.history.length} actions${checklist.history_truncated ? ' (latest 100)' : ''}</summary><ol class="event-log">${checklist.history.slice().reverse().map(event => `<li><time>${escape(date(event.at))} · ${escape(time(event.at))} · ${escape(event.actor)}</time><p>${event.step_id ? escape(event.step_id) + ': ' + escape(event.from_state) + ' → ' + escape(event.state) : 'Created checklist from the approved source snapshot'}</p></li>`).join('')}</ol></details>` : sources.length ? `<div class="section-label"><h3>Review applicable approved sources</h3>${badge('No checklist created','gray')}</div>${sources.map((procedure,index) => `<article class="procedure-card">${badge(procedure.fictional ? 'FICTIONAL DEMO ONLY · no real-machine approval' : 'Source-declared approved', 'amber')}<h3>${escape(procedure.title)}</h3><p>${sourceDescription(procedure)}</p><details><summary>Read source instructions & applicability</summary><p>${escape(procedure.applicability.source)} · ${escape(procedure.applicability.endpoint)} · ${procedure.applicability.incident_kinds.map(escape).join(', ')}</p>${sourceSteps(procedure)}</details><button type="button" data-create="${index}">Create shared checklist</button></article>`).join('')}` : `<article class="procedure-card">${badge('Procedure needed','amber')}<h3>Review task for the response team</h3><p>${escape(plan.review_task)}</p><small>Fictional instructions only apply to matching sources explicitly configured as demo metadata.</small></article>`}</div>`;
  for (const button of document.querySelectorAll('[data-create]')) button.addEventListener('click', async () => {
    const procedure = sources[Number(button.dataset.create)];
    button.disabled = true;
    await action(route + '/checklist', {version:item.version,actor:actor(),procedure_id:procedure.id,procedure_version:procedure.version,source_signature:procedure.source_signature});
    button.disabled = false;
  });
  for (const form of document.querySelectorAll('[data-step]')) form.addEventListener('submit', async event => {
    event.preventDefault(); const submit = form.querySelector('button'); submit.disabled = true;
    await action(route + '/checklist/steps/' + encodeURIComponent(form.dataset.step), {version:checklist.version,actor:actor(),state:new FormData(form).get('state')});
    submit.disabled = false;
  });
}
function actor() { return $('actor').value.trim(); }
async function readJSON(route, options = {}) {
  const response = await fetch(route, {cache:'no-store',signal:AbortSignal.timeout(10000),...options});
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || 'Request failed');
  return body;
}
function showError(message) { $('error').textContent = message; $('error').hidden = false; }
async function action(route, body) {
  $('error').hidden = true;
  try {
    if (body.actor !== undefined && !body.actor) throw new Error('Enter your local actor label above before recording a team action.');
    await readJSON(route,{method:'POST',headers:{'Content-Type':'application/json','X-Embodiq-Token':workflowData.write_token},body:JSON.stringify(body)});
    await refresh();
  } catch (error) { showError(error.message); }
}
function renderLive() {
  renderOverviewAssets();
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
    const results = await Promise.allSettled([readJSON('/api/workspace?' + query),readJSON('/api/incidents'),readJSON('/api/agents'),readJSON('/api/overview')]);
    if (results[0].status === 'fulfilled') {
      data = results[0].value; live = data.live; liveReceived = performance.now();
    } else {
      data = data || {events:[],sources:[],available:false,window:{start:null,end:null,limit:500},live:null};
      live = null; showError('Source evidence unavailable. Saved workflow remains accessible; source citations must verify before inspection.');
    }
    if (results[1].status === 'fulfilled') { workflowData = results[1].value; renderLanguageSwitch(); }
    else showError('Saved workflow unavailable. ' + results[1].reason.message);
    if (results[2].status === 'fulfilled') agentData = results[2].value;
    else showError('Investigator status unavailable. ' + results[2].reason.message);
    overviewData = results[3].status === 'fulfilled' ? results[3].value : null;
    currentOverview = overviewData;
    if (currentOverview) overviewReceived = performance.now();
    $('background-status').textContent = '';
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
$('sync').addEventListener('click', async () => {
  $('sync').disabled = true;
  await action('/api/incidents/sync', {limit:500});
  $('sync').disabled = false;
});
try { $('actor').value = localStorage.getItem('embodiq-actor') || ''; } catch {}
$('actor').addEventListener('input', () => { try { localStorage.setItem('embodiq-actor', $('actor').value); } catch {} });
document.addEventListener('click', async event => {
  const read = event.target.closest('[data-read]'), ref = event.target.closest('[data-reference],[data-source],[data-run-context]');
  const start = event.target.closest('[data-investigate]'), word = event.target.closest('[data-word-language]');
  if (word) {
    word.disabled = true;
    await action('/api/incidents/' + word.dataset.incident + '/investigations', {version:Number(word.dataset.version), language:word.dataset.wordLanguage});
    if (word.isConnected) word.disabled = false;
  }
  if (start) {
    start.disabled = true;
    await action('/api/incidents/' + start.dataset.investigate + '/investigations', {version:Number(start.dataset.version)});
    if (start.isConnected) start.disabled = false;
  }
  if (event.target.closest('[data-attach]')) await action('/api/incidents/sync',{limit:500,new_dataset:true});
  if (read) {
    const item = workflowData.notifications.find(item => item.id === Number(read.dataset.read));
    await action('/api/notifications/' + item.id + '/read',{version:item.version,actor:actor()});
  }
  if (ref) {
    $('inspection-title').textContent = ref.dataset.runContext ? 'Frozen investigation context & report' : ref.dataset.source ? 'Retained procedure source snapshot' : 'Verified source evidence';
    $('evidence-json').textContent = 'Reading source…'; $('evidence-dialog').showModal();
    try { $('evidence-json').textContent = JSON.stringify(await readJSON(ref.dataset.reference || ref.dataset.source || ref.dataset.runContext),null,2); }
    catch (error) { $('evidence-json').textContent = error.message; }
  }
});
window.addEventListener('popstate', render);
let backgroundPending = false;
setInterval(async () => {
  if (backgroundPending || pending) return;
  backgroundPending = true;
  try {
    const [evidence, workflow, agents, overview] = await Promise.all([
      readJSON('/api/evidence'),readJSON('/api/incidents'),readJSON('/api/agents'),readJSON('/api/overview')]);
    live = evidence.live; liveReceived = performance.now();
    const changed = JSON.stringify(workflowData) !== JSON.stringify(workflow) ||
      agentFingerprint(agentData) !== agentFingerprint(agents) || JSON.stringify(overviewData?.counts) !== JSON.stringify(overview.counts);
    // Current asset assessments have their own receipt time. Workflow edits may defer
    // the form/inbox render, but must never retain an older machine snapshot as current.
    currentOverview = overview; overviewReceived = performance.now();
    const editing = document.activeElement?.matches('input,textarea,select') || $('evidence-dialog').open;
    if (changed && editing) $('background-status').textContent = 'New workflow updates · Refresh when ready';
    else {
      workflowData = workflow; agentData = agents; overviewData = overview; renderLanguageSwitch();
      if (changed) { $('background-status').textContent = ''; render(); }
    }
  } catch { live = null; }
  finally { backgroundPending = false; renderLive(); }
}, 2000);
setInterval(renderLive, 1000);
refresh();

function renderOverviewAssets() {
  const target = $('overview-assets');
  if (!target) return;
  const stale = !currentOverview || (performance.now() - overviewReceived) / 1000 > 6;
  const expanded = new Set([...target.querySelectorAll('[data-source-identity][open]')].map(item => item.dataset.sourceIdentity));
  target.innerHTML = (currentOverview?.assets || []).map(asset => `<article class="source-card"><div class="eyebrow">${asset.configured ? 'Configured asset' : 'Unconfigured observed source'}${asset.demo ? ' · FICTIONAL DEMO' : ''}</div><h3>${escape(asset.name)}</h3><p>${escape(asset.location || 'Location not configured')}</p><div class="live-states">${badge('Machine: ' + (stale ? 'Unknown' : asset.machine.label), !stale && asset.machine.state === 'fault' ? 'red' : 'gray')}${badge('Collection: ' + (stale ? 'Status unavailable' : asset.collection.label),'gray')}</div><p>${escape(stale ? 'Awaiting current monitored evidence.' : asset.machine.detail)}</p>${!stale && asset.early_warning ? `<div class="asset-warning" title="Inference: ${escape(asset.early_warning.inference)}">${earlyWarningLines(asset.early_warning)}</div>` : ''}<details data-source-identity="${escape(asset.source + '\n' + asset.endpoint)}"${expanded.has(asset.source + '\n' + asset.endpoint) ? ' open' : ''}><summary>Source identity</summary><small>${escape(asset.source)}</small><p>${escape(asset.endpoint)}</p></details><a href="${escape(url({view:'incidents',q:asset.name,event:null}))}" data-route>Team incidents →</a></article>`).join('') || '<div class="empty"><h2>No assets configured</h2><p>Configure asset names and locations on the server. Unreported assets remain unknown.</p></div>';
}
function watchControls() {
  const watch = agentData?.watch;
  if (!watch) return '<p class="notice">Detection settings unavailable.</p>';
  return `<section class="watch-controls"><div class="section-label"><h2>Detection & automatic investigation</h2>${badge(watchLabel(watch.status),'gray')}</div><p>Detection reads up to ${watch.sync_limit} new collected records every ${watch.interval_seconds}s, including when this browser is closed. Existing history stays recorded.</p><form id="watch-form"><label><input type="checkbox" name="enabled"${watch.enabled ? ' checked' : ''}> Watch new collected events</label><label><input type="checkbox" name="automatic"${watch.automatic ? ' checked' : ''}${agentData.availability !== 'configured' ? ' disabled' : ''}> Automatically investigate new eligible live episodes</label><label>Total automatic attempt allowance <input type="number" name="limit" min="1" max="100" value="${watch.limit}" required></label><button type="submit">Save watch settings</button></form><p role="status">${watch.used} attempts used · ${watch.remaining} remaining · ${watch.limit} total. Failures and interrupted attempts consume allowance. Manual starts use the shared queue and remain available when configured.</p><small>Enabling excludes earlier events. Allowance persists across restarts and toggles; increasing it permits future episodes. No automatic retries. ${escape(watch.last_sync ? 'Last sync: ' + time(watch.last_sync) : 'No background sync in this session.')}</small>${watch.error ? `<p class="source-warning" role="alert">${escape(watch.error)} · explicit attachment is required for replaced evidence.</p>` : ''}<details><summary>Automatic attempt receipts · ${watch.attempts.length}</summary>${watch.attempts.map(attempt => `<p><a href="${escape(url({view:'agents',event:attempt.incident_id}))}" data-route>Incident investigation</a> · ${escape(time(attempt.at))} · ${escape(attempt.error || (attempt.run_id ? 'Attempt dispatched; see persisted run status' : 'Claim retained; no automatic retry'))}</p>`).join('') || '<p>No automatic attempts.</p>'}</details></section>`;
}
function renderWatchForm() {
  $('watch-form')?.addEventListener('submit', async event => {
    event.preventDefault();
    const form = new FormData(event.target);
    await action('/api/watch', {enabled:form.has('enabled'),automatic:form.has('automatic'),limit:Number(form.get('limit'))});
  });
}

function agentFingerprint(info) {
  if (!info) return '';
  const watch = {...info.watch}; delete watch.last_sync;
  return JSON.stringify({availability:info.availability,watch,runs:info.runs.map(run => [run.id,run.status,run.rounds,run.tool_calls])});
}

function watchLabel(status) { return ({off:'Off',detection_only:'Detection only',automatic:'Automatic investigations enabled',automatic_unavailable:'Automatic investigation unavailable'})[status] || 'Unavailable'; }
