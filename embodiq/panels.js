// The selected machine's panels on the Live board (#89, spec #83), under the machine row: Signals | Brain | Agent |
// Chat, as in the concept walkthrough. Brain draws what each model concluded, from the live board (`models`, the
// machine's deviations, health score and early warning) and from its open episode (likely causes, case memory),
// each labelled an inference, or names the model off or failed. Agent draws the episode's steps exactly as the API
// reports them (`agent` on the episode detail): a step is ticked only when the server says it finished. Signals
// (#90) and Chat (#91) are later steps; their slots say so. No rules of its own beyond which text goes where.
// live.js owns the selection and calls Embodiq.panels.show(board, machine) on every redraw.
(function () {
  'use strict';
  var E = window.Embodiq, t = E.t, num = E.num;

  E.words({
    en: {
      sigH: 'Signals', sigEmpty: 'Charts of this machine\'s signals against their healthy band are not built yet. ' +
        'Investigate shows its reports.', openInvestigate: 'Investigate this machine',
      brainH: 'Brain', brainSub: 'Small models, one job each', inferenceTag: 'INFERENCE',
      modelsOn: function (on, all) { return num(on) + ' of ' + num(all) + ' models on'; },
      modelsFailed: function (n) { return num(n) + ' model' + (n === 1 ? '' : 's') + ' failed'; },
      bandsN: 'Healthy bands', bandsK: 'deviation', healthN: 'Health score', warnN: 'Early warning',
      warnK: 'straight-line trend', causeN: 'Likely cause', causeKW: 'at warning time', causeKI: 'at the fault report',
      noDeviation: 'No deviation now', noScore: 'No score for this machine yet', noWarning: 'No early warning now',
      chronos: function (hours) { return 'Chronos beside it: median ~' + hours + ' h (comparison, not calibrated)'; },
      chronosLater: 'Chronos beside it: median beyond its horizon (comparison, not calibrated)',
      chronosNone: 'Chronos beside it: no forecast yet', chronosOff: 'Chronos off: straight-line trend only',
      causeLater: 'Named when a fault opens an incident episode', causeNotYet: 'Not named yet',
      measuredNone: 'measured: no held-out numbers for this model',
      offBands: 'Off: no healthy baseline bands loaded', offHealth: 'Off: no TSPulse model loaded',
      offWarning: 'Off: no early warning running', offCause: 'Off: no likely-causes model loaded',
      failed: function (error) { return 'Failed: ' + error; },
      memoL: 'Case memory', memoOff: 'off', memoNone: 'nothing yet', recurrence: 'recurrence',
      memo: function (matches, similar) {
        return num(matches) + ' case match' + (matches === 1 ? '' : 'es') + ' · ' + num(similar) + ' similar episode' +
          (similar === 1 ? '' : 's');
      },
      agentH: 'Investigator agent', agentSub: 'Gathers the evidence, then words it', waiting: 'waiting',
      loadingAgent: 'loading…',
      agentEmpty: 'When an early warning or a fault opens an episode on this machine, its investigation steps ' +
        'appear here: the evidence gathered, the local model writing, then checked or the template.',
      phInvestigate: '1 · Investigate', phExplain: '2 · Explain', path: 'Path:',
      workspaceEpisode: 'Open this episode in the Workspace',
      chatH: 'Chat', chatEpisode: 'Questions about this episode are asked in the Workspace for now.',
      chatEmpty: 'No open episode on this machine. When an early warning or a fault opens one, ask about it in ' +
        'the Workspace.'
    },
    de: {
      sigH: 'Signale', sigEmpty: 'Diagramme der Signale dieser Maschine vor ihrem Normalband gibt es noch nicht. ' +
        'Untersuchen zeigt ihre Meldungen.', openInvestigate: 'Diese Maschine untersuchen',
      brainH: 'Gehirn', brainSub: 'Kleine Modelle, je eine Aufgabe', inferenceTag: 'INFERENZ',
      modelsOn: function (on, all) { return num(on) + ' von ' + num(all) + ' Modellen an'; },
      modelsFailed: function (n) { return num(n) + (n === 1 ? ' Modell' : ' Modelle') + ' fehlgeschlagen'; },
      bandsN: 'Normalbänder', bandsK: 'Abweichung', healthN: 'Zustandswert', warnN: 'Frühwarnung',
      warnK: 'Geradentrend', causeN: 'Wahrscheinliche Ursache', causeKW: 'zur Warnzeit', causeKI: 'bei der Störmeldung',
      noDeviation: 'Derzeit keine Abweichung', noScore: 'Noch kein Zustandswert für diese Maschine',
      noWarning: 'Derzeit keine Frühwarnung',
      chronos: function (hours) { return 'Chronos daneben: Median ~' + hours + ' h (Vergleich, nicht kalibriert)'; },
      chronosLater: 'Chronos daneben: Median jenseits seines Horizonts (Vergleich, nicht kalibriert)',
      chronosNone: 'Chronos daneben: noch keine Prognose', chronosOff: 'Chronos aus: nur der Geradentrend',
      causeLater: 'Wird genannt, wenn eine Störung eine Störungsepisode öffnet', causeNotYet: 'Noch nicht genannt',
      measuredNone: 'gemessen: keine zurückgehaltenen Zahlen für dieses Modell',
      offBands: 'Aus: keine Normalbänder geladen', offHealth: 'Aus: kein TSPulse-Modell geladen',
      offWarning: 'Aus: keine Frühwarnung aktiv', offCause: 'Aus: kein Ursachenmodell geladen',
      failed: function (error) { return 'Fehlgeschlagen: ' + error; },
      memoL: 'Fallgedächtnis', memoOff: 'aus', memoNone: 'noch nichts', recurrence: 'Wiederkehr',
      memo: function (matches, similar) {
        return num(matches) + ' Falltreffer · ' + num(similar) + ' ähnliche Episode' + (similar === 1 ? '' : 'n');
      },
      agentH: 'Analyse-Agent', agentSub: 'Sammelt die Belege, dann formuliert er', waiting: 'wartet',
      loadingAgent: 'lädt…',
      agentEmpty: 'Wenn eine Frühwarnung oder eine Störung an dieser Maschine eine Episode öffnet, erscheinen hier ' +
        'ihre Schritte: die gesammelten Belege, das lokale Modell beim Schreiben, dann geprüft oder die Vorlage.',
      phInvestigate: '1 · Untersuchen', phExplain: '2 · Erklären', path: 'Pfad:',
      workspaceEpisode: 'Diese Episode im Arbeitsbereich öffnen',
      chatH: 'Chat', chatEpisode: 'Fragen zu dieser Episode stellen Sie vorerst im Arbeitsbereich.',
      chatEmpty: 'Keine offene Episode an dieser Maschine. Öffnet eine Frühwarnung oder eine Störung eine, fragen Sie ' +
        'im Arbeitsbereich nach.'
    }
  });

  var ESCAPES = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'};
  function esc(text) { return String(text == null ? '' : text).replace(/[&<>"']/g, function (c) { return ESCAPES[c]; }); }
  // A panel's markup is set only when it changed, so a redraw every 2 s keeps focus and never flickers.
  function fill(node, html) { if (node.dataset.html !== html) { node.innerHTML = html; node.dataset.html = html; } }

  var root = document.getElementById('panels');
  var slots = {};
  ['signals', 'brain', 'agent', 'chat'].forEach(function (name) {
    var slot = document.createElement('section');
    slot.className = 'panel p';
    slot.dataset.panel = name;
    root.appendChild(slot);
    slots[name] = slot;
  });

  // The selected machine's open episode, as its detail route shows it in the viewer's language (`detail`), fetched
  // again on every redraw while it is shown, one request at a time.
  var detail = null, asking = false, wanted = null;
  function fetchDetail(episode) {
    var language = E.language();
    if (asking || !episode) return;
    asking = true;
    var route = (episode.kind === 'warning' ? '/api/warnings/' : '/api/incidents/') + encodeURIComponent(episode.id) +
      '?lang=' + encodeURIComponent(language);
    fetch(route, {cache: 'no-store'}).then(function (response) { return response.ok ? response.json() : null; })
      .then(function (shown) {
        if (shown && wanted && wanted.episode && wanted.episode.id === shown.id) { detail = shown; draw(); }
      }).catch(function () { /* kept: the last one, until the next redraw asks again */ })
      .then(function () { asking = false; });
  }
  function current() {
    var episode = wanted && wanted.episode;
    return detail && episode && detail.id === episode.id && detail.language === E.language() ? detail : null;
  }

  // ---- Brain ----
  function card(model, name, kind, state, lines, extra) {
    return '<div class="mdl" data-model="' + model + '" data-state="' + state + '"><div class="mdl-top"><span class="nm">' +
      esc(name) + '</span><span class="kind">' + esc(kind) + '</span></div><div class="out">' + (extra || '') +
      lines.map(function (line) { return line[0] === 'b' ? '<b>' + esc(line[1]) + '</b>' : '<small>' + esc(line[1]) + '</small>'; }).join('') +
      (state === 'output' ? '<span class="tag">' + esc(t('inferenceTag')) + '</span>' : '') + '</div></div>';
  }
  function bar(value, limit) {
    var share = limit ? Math.max(0, Math.min(100, value / limit * 100)) : 0;
    return '<div class="bar" aria-hidden="true"><i style="width:' + share.toFixed(1) + '%"></i></div>';
  }
  // A model that is off or failed, by its state on this server (`board.models`); null when it is on.
  function unavailable(models, id, off) {
    var model = models[id] || {state: 'off'};
    if (model.state === 'off') return {state: 'off', lines: [['b', t(off)]]};
    if (model.state === 'error') return {state: 'error', lines: [['b', t('failed', model.error)]]};
    return null;
  }

  function bands(machine, models) {
    var off = unavailable(models, 'healthy-bands', 'offBands');
    if (off) return card('healthy-bands', t('bandsN'), t('bandsK'), off.state, off.lines);
    var found = (machine.deviations || []).filter(function (d) { return d.model && d.model.id === 'healthy-bands'; });
    if (!found.length) return card('healthy-bands', t('bandsN'), t('bandsK'), 'none', [['b', t('noDeviation')]]);
    var lines = [];
    found.forEach(function (d) { lines.push(['b', d.short_label || d.label], ['small', d.label]); });
    return card('healthy-bands', t('bandsN'), t('bandsK'), 'output', lines);
  }

  function health(machine, models) {
    var off = unavailable(models, 'tspulse', 'offHealth');
    if (off) return card('tspulse', t('healthN'), 'TSPulse', off.state, off.lines);
    var score = machine.health_score;
    if (!score) return card('tspulse', t('healthN'), 'TSPulse', 'none', [['b', t('noScore')]]);
    var lines = [['b', score.short_label || score.label]];
    (machine.deviations || []).forEach(function (d) {
      if (d.model && d.model.id === 'tspulse') lines.push(['small', d.short_label || d.label]);
    });
    lines.push(['small', score.label]);
    return card('tspulse', t('healthN'), 'TSPulse', 'output', lines, bar(score.score, score.limit));
  }

  function chronos(warning, models) {
    if ((models.chronos || {}).state !== 'on') return t('chronosOff');
    if (!warning.chronos) return t('chronosNone');
    var hours = warning.chronos.median_hours;
    return hours == null ? t('chronosLater') : t('chronos', num(hours, 1));
  }
  function early(machine, models, shown) {
    var off = unavailable(models, 'early-warning', 'offWarning');
    if (off) return card('early-warning', t('warnN'), t('warnK'), off.state, off.lines);
    var warning = machine.early_warning;
    if (!warning) {
      // Cleared, or at a stop it warned of: what the episode records (an inference), else nothing holds now.
      var lines = [['b', t('noWarning')]];
      if (shown && shown.warning && shown.warning.state_label) lines.push(['small', shown.warning.state_label]);
      if (shown && shown.warned && shown.warned.label) lines.push(['small', shown.warned.label]);
      return card('early-warning', t('warnN'), t('warnK'), 'none', lines);
    }
    return card('early-warning', t('warnN'), t('warnK'), 'output',
                [['b', warning.short_label || warning.label], ['small', chronos(warning, models)], ['small', warning.label]],
                bar(warning.value, warning.limit));
  }

  function cause(machine, models, shown) {
    var episode = machine.episode;
    if (episode && episode.kind === 'warning') {
      // At warning time: the causes the warning-time model (gate on) or its nearest-match rule named, else why none.
      if (!shown) return card('likely-causes', t('causeN'), t('causeKW'), 'none', [['b', t('causeNotYet')]]);
      var named = shown.likely_causes, gate = shown.likely_causes_gate || {};
      if (named) {
        return card('likely-causes', t('causeN'), t('causeKW'), 'output', [['b', named.short_label],
          ['small', (named.causes || []).map(function (c) { return c.name; }).join(' · ')], ['small', named.label],
          ['small', named.measured_text]].filter(function (line) { return line[1]; }));
      }
      return card('likely-causes', t('causeN'), t('causeKW'), 'off',
                  [['b', gate.short_label || shown.likely_causes_note], ['small', shown.likely_causes_note]]);
    }
    var off = unavailable(models, 'likely-causes', 'offCause');
    if (off) return card('likely-causes', t('causeN'), t('causeKI'), off.state, off.lines);
    if (!episode) return card('likely-causes', t('causeN'), t('causeKI'), 'none', [['b', t('causeLater')]]);
    var likely = shown && shown.likely_causes;
    if (!likely) return card('likely-causes', t('causeN'), t('causeKI'), 'none', [['b', t('causeNotYet')]]);
    // Both numbers, labelled apart: the configured confidence level and what it gave on held-out incidents.
    return card('likely-causes', t('causeN'), t('causeKI'), 'output', [['b', likely.short_label],
      ['small', (likely.causes || []).map(function (c) { return c.failure + ' · ' + (c.stations || []).join(', '); }).join(' / ')],
      ['small', likely.label], ['small', likely.measured ? likely.measured.text : t('measuredNone')]]);
  }

  function memo(models, shown) {
    var model = models['case-memory'] || {state: 'off'}, found = shown && shown.case_memory;
    var text = model.state === 'off' ? t('memoOff') : model.state === 'error' ? t('failed', model.error) :
      !found ? t('memoNone') : t('memo', (found.cases || []).length, (found.similar_episodes || []).length) +
        (found.recurrence ? ' · ' + t('recurrence') : '');
    return '<div class="memo"><span>' + esc(t('memoL')) + '</span><b>' + esc(text) + '</b></div>';
  }

  var BRAIN = ['healthy-bands', 'tspulse', 'early-warning', 'chronos', 'likely-causes', 'case-memory'];
  function brain(machine, models, shown) {
    var failed = BRAIN.filter(function (id) { return (models[id] || {}).state === 'error'; }).length;
    var on = BRAIN.filter(function (id) { return (models[id] || {}).state === 'on'; }).length;
    var state = failed ? t('modelsFailed', failed) : t('modelsOn', on, BRAIN.length);
    return '<h2><span class="orb" aria-hidden="true"><i></i><i></i><i></i></span><span>' + esc(t('brainH')) +
      '</span><span class="state">' + esc(state) + '</span></h2><p class="sub">' + esc(t('brainSub')) + ' · ' +
      esc(machine.name) + '</p><div class="models">' + bands(machine, models) + health(machine, models) +
      early(machine, models, shown) + cause(machine, models, shown) + '</div>' + memo(models, shown);
  }

  // ---- Agent ----
  function agent(machine, shown) {
    var head = function (state, cls) {
      return '<h2><span>' + esc(t('agentH')) + '</span><span class="state' + (cls ? ' ' + cls : '') + '">' + esc(state) +
        '</span></h2><p class="sub">' + esc(t('agentSub')) + '</p>';
    };
    if (!machine.episode) return head(t('waiting')) + '<p class="empty">' + esc(t('agentEmpty')) + '</p>';
    if (!shown) return head(t('loadingAgent'));
    var view = shown.agent, phase = null, html = '<ul class="steps">';
    view.steps.forEach(function (step) {
      if (step.phase !== phase) {
        phase = step.phase;
        html += '<li class="ph">' + esc(t(phase === 'investigate' ? 'phInvestigate' : 'phExplain')) + '</li>';
      }
      html += '<li data-step="' + esc(step.id) + '" data-status="' + esc(step.status) + '"><span class="ck" aria-hidden="true">' +
        '</span><span><span class="st">' + esc(step.label) + '</span>' + (step.detail ? '<small>' + esc(step.detail) +
        '</small>' : '') + '</span></li>';
    });
    html += '</ul>';
    if (view.path) html += '<p class="path">' + esc(t('path')) + ' <b>' + esc(view.path.label) + '</b></p>';
    html += '<a class="btn" href="' + esc(machine.episode.href) + '">' + esc(t('workspaceEpisode')) + '</a>';
    return head(view.state_label, view.state === 'done' ? 'ok' : 'live') + html;
  }

  // ---- The later slots: Signals (#90) and Chat (#91) ----
  function signals(machine) {
    var link = machine.since ? '<a class="btn" href="/investigate?machine=' + encodeURIComponent(machine.id) + '&amp;at=' +
      encodeURIComponent(machine.since) + '">' + esc(t('openInvestigate')) + '</a>' : '';
    return '<h2><span>' + esc(t('sigH')) + '</span></h2><p class="sub">' + esc(machine.name) + '</p><p class="empty">' +
      esc(t('sigEmpty')) + '</p>' + link;
  }
  function chat(machine) {
    var episode = machine.episode;
    return '<h2><span>' + esc(t('chatH')) + '</span></h2><p class="empty">' + esc(t(episode ? 'chatEpisode' : 'chatEmpty')) +
      '</p>' + (episode ? '<a class="btn" href="' + esc(episode.href) + '">' + esc(t('workspaceEpisode')) + '</a>' : '');
  }

  function draw() {
    if (!wanted) return;
    var machine = wanted.machine, models = wanted.models || {}, shown = current();
    fill(slots.signals, signals(machine));
    fill(slots.brain, brain(machine, models, shown));
    fill(slots.agent, agent(machine, shown));
    fill(slots.chat, chat(machine));
  }

  // The board's selected machine (or none: the panels hide). Called by live.js on every redraw.
  function show(board, id) {
    var machine = board && (board.machines || []).filter(function (m) { return m.id === id; })[0];
    root.hidden = !machine;
    if (!machine) { wanted = null; return; }
    if (!wanted || wanted.machine.id !== machine.id) detail = null;
    wanted = {machine: machine, models: board.models, episode: machine.episode};
    draw();
    fetchDetail(machine.episode);
  }

  E.panels = {show: show};
})();
