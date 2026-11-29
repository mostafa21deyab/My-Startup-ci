// The selected machine's panels on the Live board (#89, spec #83), under the machine row: Signals | Brain | Agent |
// Chat, as in the concept walkthrough. Brain draws what each model concluded, from the live board (`models`, the
// machine's deviations, health score and early warning) and from its open episode (likely causes, case memory),
// each labelled an inference, or names the model off or failed. Agent draws the episode's steps exactly as the API
// reports them (`agent` on the episode detail): a step is ticked only when the server says it finished. Signals
// (#90) draws the machine's banded signals from the read-only chart feed, as the server orders and cuts them. Chat
// (#91) shows the open episode's explanation and follow-up questions from the episode's own detail and questions
// routes, as the Workspace does. No rules of its own beyond which text goes where.
// live.js owns the selection and calls Embodiq.panels.show(board, machine) on every redraw.
(function () {
  'use strict';
  var E = window.Embodiq, t = E.t, num = E.num;

  E.words({
    en: {
      sigH: 'Signals', sigState: 'read-only', sigLoading: 'loading…', openInvestigate: 'Investigate this machine',
      sigChart: function (signal, latest, band, state) {
        return signal + ': ' + (latest || 'no report in this window') + ' · ' + band + (state ? ' · ' + state : '');
      },
      sigGaps: 'Gaps in the reports', sigValues: 'Latest values',
      sigInference: function (text) { return 'Inference: ' + text; },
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
      chatH: 'Explanation · chat', packOnly: 'from this evidence pack only', chatLoading: 'loading…',
      chatEmpty: 'No open episode on this machine. When an early warning or a fault opens an episode on this ' +
        'machine, its explanation appears here at once: the template first, the local model\'s text once it passes ' +
        'the check, each line with its evidence. Then ask follow-up questions here.',
      chatNoPack: 'The evidence pack is being built. The explanation appears here when it is ready.',
      expand: function (sections, safety) {
        return 'Show the full explanation: ' + num(sections) + ' more section' + (sections === 1 ? '' : 's') +
          (safety ? ' · ' + num(safety) + ' safety step' + (safety === 1 ? '' : 's') : '');
      },
      collapse: 'Show the summary only', checked: '✓ checked against the evidence',
      questionWho: 'Question', answerWho: 'Answer', threadLabel: 'Explanation and questions',
      suggested: 'Suggested questions', yourQuestion: 'Your question', ask: 'Ask', askAbout: 'Ask about this episode',
      answering: 'The local model is answering…', notAnswered: 'Question not answered: ', error: 'Error',
      safety: 'Safety', approved: function (language) { return 'Safety — approved wording (' + language + ')'; },
      chatNote: 'Answers use only this episode\'s evidence pack and SOP. The local model gets no tools and cannot ' +
        'change anything. Code checks every number, unit, component, cause, step and evidence ID; an answer that ' +
        'fails is not shown.'
    },
    de: {
      sigH: 'Signale', sigState: 'nur lesen', sigLoading: 'lädt…', openInvestigate: 'Diese Maschine untersuchen',
      sigChart: function (signal, latest, band, state) {
        return signal + ': ' + (latest || 'keine Meldung in diesem Fenster') + ' · ' + band + (state ? ' · ' + state : '');
      },
      sigGaps: 'Lücken in den Meldungen', sigValues: 'Letzte Werte',
      sigInference: function (text) { return 'Inferenz: ' + text; },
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
      chatH: 'Erklärung · Chat', packOnly: 'nur aus diesem Evidenzpaket', chatLoading: 'lädt…',
      chatEmpty: 'Keine offene Episode an dieser Maschine. Wenn eine Frühwarnung oder eine Störung an dieser Maschine ' +
        'eine Episode öffnet, erscheint hier sofort ihre Erklärung: zuerst die Vorlage, der Text des lokalen Modells, ' +
        'sobald er die Prüfung besteht, jede Zeile mit ihrem Beleg. Dann stellen Sie hier Rückfragen.',
      chatNoPack: 'Das Evidenzpaket wird erstellt. Die Erklärung erscheint hier, sobald es fertig ist.',
      expand: function (sections, safety) {
        return 'Ganze Erklärung zeigen: ' + num(sections) + ' weitere' + (sections === 1 ? 'r Abschnitt' : ' Abschnitte') +
          (safety ? ' · ' + num(safety) + ' Sicherheitsschritt' + (safety === 1 ? '' : 'e') : '');
      },
      collapse: 'Nur die Zusammenfassung zeigen', checked: '✓ gegen die Belege geprüft',
      questionWho: 'Frage', answerWho: 'Antwort', threadLabel: 'Erklärung und Fragen',
      suggested: 'Vorgeschlagene Fragen', yourQuestion: 'Ihre Frage', ask: 'Fragen', askAbout: 'Fragen zu dieser Episode',
      answering: 'Das lokale Modell antwortet…', notAnswered: 'Frage nicht beantwortet: ', error: 'Fehler',
      safety: 'Sicherheit',
      approved: function (language) { return 'Sicherheit — freigegebener Wortlaut (' + language + ')'; },
      chatNote: 'Antworten nutzen nur das Evidenzpaket und die SOP dieser Episode. Das lokale Modell bekommt keine ' +
        'Werkzeuge und kann nichts ändern. Code prüft jede Zahl, Einheit, Komponente, Ursache, jeden Schritt und jede ' +
        'Evidenz-ID; eine Antwort, die durchfällt, wird nicht gezeigt.'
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
  // `fresh`: asked again once the request under way ends (it may predate a question just answered).
  var detail = null, asking = false, again = false, wanted = null;
  function fetchDetail(episode, fresh) {
    var language = E.language();
    if (!episode) return;
    if (asking) { again = again || Boolean(fresh); return; }
    asking = true;
    var route = (episode.kind === 'warning' ? '/api/warnings/' : '/api/incidents/') + encodeURIComponent(episode.id) +
      '?lang=' + encodeURIComponent(language);
    fetch(route, {cache: 'no-store'}).then(function (response) { return response.ok ? response.json() : null; })
      .then(function (shown) {
        if (shown && wanted && wanted.episode && wanted.episode.id === shown.id) { detail = shown; draw(); }
      }).catch(function () { /* kept: the last one, until the next redraw asks again */ })
      .then(function () {
        asking = false;
        if (again) { again = false; fetchDetail(wanted && wanted.episode); }
      });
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
        html += '<li class="ph">' + esc(t(phase === 'investigate' ? 'phInvestigate' : 'phExplain')) +
          (phase === 'investigate' && view.investigate_note ? '<small>' + esc(view.investigate_note) + '</small>' : '') +
          '</li>';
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

  // ---- Signals (#90) ----
  // The read-only chart feed of the selected machine (/api/live/signals), fetched again on every redraw, one request
  // at a time. The server orders the charts, cuts the runs at gaps and sets each axis; the page only draws: the
  // healthy band pieces shaded, gaps hatched, each run as a step line (a change-only value holds until the next
  // report), the fault limit dashed when the axis holds it, the latest value as a dot. The panel's markup is built
  // once per machine, language and signal list, then only its texts and canvases change, so an opened full text and
  // the focus stay put across refreshes.
  var feed = null, feedAsking = false, built = {key: null, charts: {}};
  function fetchSignals(machine) {
    var language = E.language();
    if (feedAsking) return;
    feedAsking = true;
    fetch('/api/live/signals?machine=' + encodeURIComponent(machine.id) + '&lang=' + encodeURIComponent(language),
          {cache: 'no-store'}).then(function (response) { return response.ok ? response.json() : null; })
      .then(function (shown) {
        if (shown && wanted && wanted.machine.id === shown.machine.id) { feed = shown; drawSignals(); }
      }).catch(function () { /* kept: the last one, until the next redraw asks again */ })
      .then(function () { feedAsking = false; });
  }
  function shownFeed() {
    return feed && wanted && feed.machine.id === wanted.machine.id && feed.language === E.language() ? feed : null;
  }

  function investigateLink(machine) {
    return machine.since ? '/investigate?machine=' + encodeURIComponent(machine.id) + '&at=' +
      encodeURIComponent(machine.since) : null;
  }
  function buildSignals(machine, shown, key) {
    var slot = slots.signals, html = '<h2><span>' + esc(t('sigH')) + '</span><span class="state">' + esc(t('sigState')) +
      '</span></h2><p class="sub">' + esc(machine.name) + ' · ' + esc(machine.source_label) + '</p>';
    if (!shown) html += '<p class="empty">' + esc(t('sigLoading')) + '</p>';
    else if (shown.signals.length) {
      html += '<div class="sigs">' + shown.signals.map(function (chart, k) {
        return '<div class="sig" data-signal="' + esc(chart.signal) + '"><div class="sig-head"><span><b>' + esc(chart.signal) +
          '</b> · ' + esc(chart.unit_label) + '</span><span class="v"></span></div><canvas role="img"></canvas>' +
          '<div class="sig-foot"><span class="chip acc dev" hidden></span><button type="button" class="more" ' +
          'aria-expanded="false" aria-controls="sig-full-' + k + '"><span class="band"></span></button>' +
          '<span class="lim"></span></div><div class="sig-full" id="sig-full-' + k + '" hidden></div></div>';
      }).join('') + '</div><ul class="gaps" aria-label="' + esc(t('sigGaps')) + '"></ul>';
    } else {
      html += '<p class="empty">' + esc(shown.empty) + '</p>' + (shown.values.length ? '<table class="vals"><caption class="vh">' +
        esc(t('sigValues')) + '</caption><tbody></tbody></table>' : '');
    }
    html += (shown ? '<p class="note"></p>' : '') + '<a class="btn" hidden>' + esc(t('openInvestigate')) + '</a>';
    slot.innerHTML = html;
    built = {key: key, charts: {}};
    slot.querySelectorAll('.sig').forEach(function (node) { built.charts[node.dataset.signal] = node; });
  }

  function text(node, value) { if (node.textContent !== value) node.textContent = value; }
  function updateSignals(machine, shown) {
    var slot = slots.signals, link = slot.querySelector('a.btn'), href = investigateLink(machine);
    link.hidden = !href;
    if (href && link.getAttribute('href') !== href) link.setAttribute('href', href);
    if (!shown) return;
    text(slot.querySelector('.note'), shown.note);
    shown.signals.forEach(function (chart) {
      var node = built.charts[chart.signal], latest = chart.latest;
      node.dataset.deviating = String(chart.deviating);
      var value = node.querySelector('.sig-head .v');
      text(value, latest ? latest.text : '');
      value.classList.toggle('hot', Boolean(latest && latest.state === 'outside'));
      var dev = node.querySelector('.dev');
      dev.hidden = !chart.deviating;
      text(dev, chart.state_label || '');
      text(node.querySelector('.band'), chart.band.short_label);
      text(node.querySelector('.lim'), chart.limit ? chart.limit.view_label : '');
      var full = node.querySelector('.sig-full'), parts = [chart.band.label];
      if (chart.deviation) parts.push(chart.deviation.label, t('sigInference', chart.deviation.inference));
      if (chart.limit) parts.push(chart.limit.label);
      if (chart.truncated_label) parts.push(chart.truncated_label);
      var html = parts.map(function (part) { return '<p>' + esc(part) + '</p>'; }).join('');
      if (full.dataset.html !== html) { full.innerHTML = html; full.dataset.html = html; }
      var canvas = node.querySelector('canvas'), label = t('sigChart', chart.signal, latest && latest.text,
                                                            chart.band.short_label, chart.state_label);
      if (canvas.getAttribute('aria-label') !== label) canvas.setAttribute('aria-label', label);
    });
    var gaps = slot.querySelector('.gaps');
    if (gaps) {
      var items = shown.gaps.map(function (gap) {
        return '<li><span class="dot ' + (gap.side === 'machine' ? 'm-silent' : 'm-gap') + '" aria-hidden="true"></span>' +
          esc(gap.label) + '</li>';
      }).join('');
      fill(gaps, items);
      gaps.hidden = !shown.gaps.length;
    }
    var rows = slot.querySelector('.vals tbody');
    if (rows) {
      fill(rows, shown.values.map(function (v) {
        return '<tr><th scope="row">' + esc(v.signal) + '</th><td>' + esc(v.text) + '</td></tr>';
      }).join(''));
    }
    plotAll();
  }

  function colour(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
  // A gap's hatch, see-through: Silent (the machine's side) bold, Embodiq not listening fine, as on the Live strips.
  function hatch(g, side, dp) {
    var tile = document.createElement('canvas'), size = Math.round((side === 'machine' ? 6 : 5) * dp);
    tile.width = tile.height = size;
    var h = tile.getContext('2d');
    h.strokeStyle = colour(side === 'machine' ? '--hatch' : '--xh-line');
    h.globalAlpha = 0.4;
    h.lineWidth = (side === 'machine' ? 1.5 : 1) * dp;
    h.beginPath(); h.moveTo(0, size); h.lineTo(size, 0); h.stroke();
    return g.createPattern(tile, 'repeat');
  }
  function plot(canvas, chart, shown) {
    var box = canvas.getBoundingClientRect(), dp = window.devicePixelRatio || 1;
    var W = Math.max(1, Math.round(box.width * dp)), H = Math.max(1, Math.round(box.height * dp));
    if (canvas.width !== W) canvas.width = W;
    if (canvas.height !== H) canvas.height = H;
    var g = canvas.getContext('2d'), axis = chart.axis;
    g.clearRect(0, 0, W, H);
    if (!axis) return;
    var t0 = Date.parse(shown.window.start), t1 = Date.parse(shown.window.end);
    var x = function (at) { return Math.max(0, Math.min(W, (Date.parse(at) - t0) / (t1 - t0) * W)); };
    var y = function (v) { return (axis.high - v) / (axis.high - axis.low) * H; };
    chart.bands.forEach(function (band) {  // the healthy band, an inference: tinted, its edges dashed
      var a = x(band.start), z = x(band.end), top = y(band.high), bottom = y(band.low);
      g.fillStyle = colour('--band');
      g.fillRect(a, top, z - a, bottom - top);
      g.strokeStyle = colour('--band-edge');
      g.lineWidth = dp;
      g.setLineDash([3 * dp, 3 * dp]);
      [top, bottom].forEach(function (edge) { g.beginPath(); g.moveTo(a, edge); g.lineTo(z, edge); g.stroke(); });
    });
    g.setLineDash([]);
    shown.gaps.forEach(function (gap) {
      var a = x(gap.start), z = x(gap.end || shown.window.end);
      g.fillStyle = hatch(g, gap.side, dp);
      g.fillRect(a, 0, z - a, H);
    });
    if (chart.limit && axis.limit_in_view) {  // the PLC's fault limit, dashed, see-through: red is fault only
      g.globalAlpha = 0.7;
      g.strokeStyle = colour('--fault');
      g.setLineDash([4 * dp, 3 * dp]);
      g.beginPath(); g.moveTo(0, y(chart.limit.value)); g.lineTo(W, y(chart.limit.value)); g.stroke();
      g.globalAlpha = 1;
      g.setLineDash([]);
    }
    g.strokeStyle = colour('--sigline');
    g.lineWidth = 2 * dp;
    g.lineJoin = 'round';
    chart.runs.forEach(function (run) {  // a step line: each value holds until the next report, or the run's end
      var last = null;
      g.beginPath();
      run.points.forEach(function (point) {
        var px = x(point[0]), py = y(point[1]);
        if (last === null) g.moveTo(px, py); else { g.lineTo(px, last); g.lineTo(px, py); }
        last = py;
      });
      g.lineTo(x(run.until), last);
      g.stroke();
    });
    if (chart.latest) {
      g.fillStyle = chart.latest.state === 'outside' ? colour('--accent') : colour('--sigline');
      g.beginPath(); g.arc(Math.min(x(chart.latest.at), W - 3 * dp), y(chart.latest.value), 3 * dp, 0, 2 * Math.PI); g.fill();
    }
  }
  function plotAll() {
    var shown = shownFeed();
    if (!shown) return;
    shown.signals.forEach(function (chart) {
      var node = built.charts[chart.signal];
      if (node) plot(node.querySelector('canvas'), chart, shown);
    });
  }
  function drawSignals() {
    var machine = wanted.machine, shown = shownFeed();
    var key = [machine.id, E.language(), shown ? 'feed' : 'wait', shown ? shown.signals.map(function (c) { return c.signal; }).join() : '',
               shown ? shown.values.length > 0 : ''].join('|');
    if (built.key !== key) buildSignals(machine, shown, key);
    updateSignals(machine, shown);
  }
  slots.signals.addEventListener('click', function (event) {  // a short band text opens or closes its full text
    var button = event.target.closest('.more');
    if (!button) return;
    var open = button.getAttribute('aria-expanded') !== 'true';
    button.setAttribute('aria-expanded', String(open));
    document.getElementById(button.getAttribute('aria-controls')).hidden = !open;
  });
  if (window.ResizeObserver) new ResizeObserver(plotAll).observe(slots.signals);
  new MutationObserver(plotAll).observe(document.documentElement, {attributes: true, attributeFilter: ['data-theme']});

  // ---- Chat (#91) ----
  // The open episode's explanation and its follow-up questions, as the Workspace shows them, from the same detail
  // route and the same questions route: no wording or rule of its own. The explanation shows its first section, the
  // rest on demand (#98); each line carries its evidence as chips; SOP steps only as the API sends them (safety
  // steps in the SOP's approved wording, word for word). The thread reads in time order: after a takeover (ADR
  // 0008) the explanation from before the stop and the questions asked before it, each marked, then the stop's
  // explanation and the questions since. The panel is built once per machine, language and state, then only its
  // thread and questions change, so a typed question and the focus stay put across refreshes.
  var talk = {key: null}, opened = {}, pending = null, failure = null, token = null, toEnd = false;
  var LANGUAGE_NAMES = {en: {de: 'German', en: 'English'}, de: {de: 'Deutsch', en: 'Englisch'}};
  function writeToken() {
    return token ? Promise.resolve(token) : fetch('/api/incidents?lang=' + encodeURIComponent(E.language()),
      {cache: 'no-store'}).then(function (response) { return response.json(); })
      .then(function (listed) { token = listed.write_token; return token; });
  }

  function chips(ids, pack) {
    if (!ids || !ids.length) return '';
    var byId = {};
    ((pack && pack.evidence) || []).forEach(function (e) { if (!(e.id in byId)) byId[e.id] = e; });
    return '<span class="ev">' + ids.map(function (id) {
      var e = byId[id];
      return '<span class="chip" data-evidence="' + esc(id) + '"' + (e ? ' title="' + esc(e.machine + ' · ' + e.signal + ' ' +
        e.text) + '"' : '') + '>#' + esc(id) + (e ? ' ' + esc(e.signal) : '') + '</span>';
    }).join('') + '</span>';
  }
  function lineList(lines, pack) {
    return lines && lines.length ? '<ul class="lines">' + lines.map(function (line) {
      return '<li class="line"><p>' + esc(line.text) + '</p>' + chips(line.evidence, pack) + '</li>';
    }).join('') + '</ul>' : '';
  }
  // SOP steps as the API sends them, in the SOP's language; a safety step in the owner's safety style, and when the
  // text around it is in another language than the SOP's, its label says the wording is the approved one.
  function stepList(steps, pack, language) {
    if (!steps || !steps.length) return '';
    var sop = pack && pack.procedure && pack.procedure.language;
    var label = sop && sop !== language ? t('approved', (LANGUAGE_NAMES[E.language()] || LANGUAGE_NAMES.en)[sop] || sop) :
      t('safety');
    return '<ol class="sop-steps"' + (sop ? ' lang="' + esc(sop) + '"' : '') + '>' + steps.map(function (step) {
      return '<li' + (step.safety ? ' class="safety"' : '') + ' data-step="' + esc(step.id) + '">' + (step.safety ?
        '<span class="safety-label" lang="' + esc(language) + '"><span aria-hidden="true">⚠︎</span> ' + esc(label) +
        '</span>' : '') + '<p class="step-words"' + (step.language ? ' lang="' + esc(step.language) + '"' : '') + '>' +
        esc(step.instruction) + '</p><small>' + esc(step.section) + '</small></li>';
    }).join('') + '</ol>';
  }
  function shownPath(path, model) {
    return path ? '<p class="shown-path' + (model ? ' model' : '') + '" data-path="' + esc(path.code) + '">' +
      esc(path.label) + '</p>' : '';
  }
  function mark(text) { return text ? '<span class="badge mark">' + esc(text) + '</span>' : ''; }

  function explanationMessage(explained, pack, which, kind, markText, episodeId) {
    var language = explained.language || E.language(), key = episodeId + '|' + which + '|' + explained.pack_id;
    var open = Boolean(opened[key]), first = explained.sections[0], rest = explained.sections.slice(1);
    var section = function (s) {
      return '<section data-section="' + esc(s.id) + '"><h4>' + esc(s.heading) + '</h4>' + lineList(s.lines, pack) +
        stepList(s.steps, pack, language) + '</section>';
    };
    var safety = rest.reduce(function (n, s) { return n + (s.steps || []).filter(function (x) { return x.safety; }).length; }, 0);
    var restId = 'chat-rest-' + which;
    return '<div class="msg a" data-explanation="' + which + '" data-kind="' + esc(kind) + '" data-writer="' +
      esc(explained.writer) + '" data-path="' + esc(explained.path ? explained.path.code : '') + '" lang="' + esc(language) +
      '"><div class="who-row"><span class="who">' + esc(explained.title) + '</span>' + mark(markText) + '</div>' +
      (first ? section(first) : '') + (rest.length ? '<div class="rest" id="' + restId + '"' + (open ? '' : ' hidden') + '>' +
      rest.map(section).join('') + '</div><button type="button" class="expand" data-expand="' + esc(key) +
      '" aria-expanded="' + open + '" aria-controls="' + restId + '">' + esc(open ? t('collapse') :
      t('expand', rest.length, safety)) + '</button>' : '') + shownPath(explained.path, explained.writer === 'model') +
      (explained.writer === 'model' ? '<span class="checked">' + esc(t('checked')) + '</span>' : '') +
      '<small class="notice">' + esc(explained.notice) + '</small></div>';
  }
  function question(text) {
    return '<div class="q"><span class="who">' + esc(t('questionWho')) + '</span><p class="asked">' + esc(text) + '</p></div>';
  }
  function answerMessage(answer, pack) {
    var model = answer.path && answer.path.code === 'model_answer';
    return '<div class="msg" data-answer data-path="' + esc(answer.path ? answer.path.code : '') + '" data-status="' +
      esc(answer.status) + '" data-before-stop="' + Boolean(answer.asked_before_stop) + '" lang="' +
      esc(answer.language || E.language()) + '">' + question(answer.question) + '<div class="a"><div class="who-row">' +
      '<span class="who">' + esc(t('answerWho')) + '</span>' + mark(answer.mark) + '</div>' + shownPath(answer.path, model) +
      (answer.status === 'not_in_evidence' ? '<p class="refusal">' + esc(answer.refusal) + '</p>' : '') +
      lineList(answer.lines, pack) + stepList(answer.steps, pack, answer.language || E.language()) +
      (model ? '<span class="checked">' + esc(t('checked')) + '</span>' : '') + '<small class="notice">' +
      esc(answer.notice) + '</small></div></div>';
  }
  function threadHtml(shown) {
    if (!shown) return '<p class="empty">' + esc(t('chatLoading')) + '</p>';
    if (!shown.explanation || !shown.evidence_pack) return '<p class="empty">' + esc(t('chatNoPack')) + '</p>';
    var earlier = shown.before_stop, packs = {};
    packs[shown.evidence_pack.id] = shown.evidence_pack;
    if (earlier && earlier.evidence_pack) packs[earlier.evidence_pack.id] = earlier.evidence_pack;
    // The API lists answers newest first; the thread reads oldest first.
    var answers = ((shown.follow_up && shown.follow_up.answers) || []).slice().reverse();
    var said = function (before) {
      return answers.filter(function (a) { return Boolean(a.asked_before_stop) === before; }).map(function (a) {
        return answerMessage(a, packs[a.pack_id] || shown.evidence_pack);
      }).join('');
    };
    var html = (earlier && earlier.explanation ? explanationMessage(earlier.explanation, earlier.evidence_pack, 'before-stop',
      'warning', earlier.label, shown.id) : '') + said(true) +
      explanationMessage(shown.explanation, shown.evidence_pack, 'current', shown.kind, null, shown.id) + said(false);
    if (pending && pending.episode === shown.id && !pending.answered(answers)) {
      html += '<div class="msg pending">' + question(pending.question) + '<div class="a"><span class="who">' +
        esc(t('answerWho')) + '</span><span class="dots" aria-hidden="true"><i></i><i></i><i></i></span></div></div>';
    }
    return html;
  }

  function buildChat(machine, key) {
    var slot = slots.chat, html = '<h2><span>' + esc(t('chatH')) + '</span><span class="tag" data-inference>' +
      esc(t('inferenceTag')) + '</span></h2><p class="sub">' + esc(machine.name) + ' · ' + esc(t('packOnly')) + '</p>';
    if (!machine.episode) html += '<p class="empty">' + esc(t('chatEmpty')) + '</p>';
    else {
      html += '<div class="thread" tabindex="0" role="region" aria-label="' + esc(t('threadLabel')) + '"></div>' +
        '<div class="sugg" role="group" aria-label="' + esc(t('suggested')) + '"></div>' +
        '<form class="ask" hidden><label class="vh" for="chat-question">' + esc(t('yourQuestion')) + '</label>' +
        '<input id="chat-question" name="question" maxlength="300" required autocomplete="off" placeholder="' +
        esc(t('askAbout')) + '"><button type="submit" class="btn">' + esc(t('ask')) + '</button></form>' +
        '<p class="chat-status" role="status" aria-live="polite"></p><div class="chat-error"></div>' +
        '<p class="note">' + esc(t('chatNote')) + '</p><a class="btn">' + esc(t('workspaceEpisode')) + '</a>';
    }
    slot.innerHTML = html;
    talk = {key: key};
  }
  function drawChat() {
    var machine = wanted.machine, episode = machine.episode, shown = current();
    var key = [machine.id, E.language(), episode ? 'episode' : 'none'].join('|');
    if (talk.key !== key) buildChat(machine, key);
    if (!episode) return;
    var slot = slots.chat, thread = slot.querySelector('.thread'), html = threadHtml(shown);
    if (pending && shown && pending.episode === shown.id && pending.done &&
        pending.answered(((shown.follow_up && shown.follow_up.answers) || []))) pending = null;
    if (thread.dataset.html !== html) {
      var keep = thread.scrollTop, focused = document.activeElement, again = focused && thread.contains(focused) &&
        focused.dataset.expand;
      thread.innerHTML = html;
      thread.dataset.html = html;
      thread.scrollTop = toEnd ? thread.scrollHeight : keep;
      if (again) {
        var button = thread.querySelector('[data-expand="' + again.replace(/["\\]/g, '\\$&') + '"]');
        if (button) button.focus();
      }
      if (!pending) toEnd = false;  // kept while asking: the answer arrives in a later redraw
    }
    var ready = Boolean(shown && shown.follow_up && shown.evidence_pack), busy = Boolean(pending);
    fill(slot.querySelector('.sugg'), ready ? shown.follow_up.suggested.map(function (q) {
      return '<button type="button" data-question="' + esc(q) + '"' + (busy ? ' disabled' : '') + '>' + esc(q) + '</button>';
    }).join('') : '');
    var form = slot.querySelector('form.ask');
    form.hidden = !ready;
    form.querySelectorAll('input,button').forEach(function (control) { control.disabled = busy; });
    text(slot.querySelector('.chat-status'), busy ? t('answering') : '');
    fill(slot.querySelector('.chat-error'), failure && failure.episode === episode.id ? '<p class="error-line" role="alert">' +
      '<span class="error-mark" aria-hidden="true">✕</span><strong class="error-word">' + esc(t('error')) + '</strong> ' +
      esc(t('notAnswered') + failure.message) + '</p>' : '');
    var link = slot.querySelector('a.btn');
    if (link.getAttribute('href') !== episode.href) link.setAttribute('href', episode.href);
  }

  // A question asked from the Live board: the episode's own questions route, in the viewer's language (#96), as the
  // Workspace asks it. The server bounds the local model's time; the thread is read back from the detail route.
  function askQuestion(asked) {
    var episode = wanted && wanted.episode, shown = current();
    if (!asked.trim() || pending || !episode || !shown) return;
    var before = ((shown.follow_up && shown.follow_up.answers) || []).length;
    pending = {episode: episode.id, question: asked, done: false,
               answered: function (answers) { return answers.length > before; }};
    failure = null;
    toEnd = true;
    drawChat();
    var base = episode.kind === 'warning' ? '/api/warnings/' : '/api/incidents/';
    writeToken().then(function (written) {
      return fetch(base + encodeURIComponent(episode.id) + '/questions?lang=' + encodeURIComponent(E.language()), {  // a refusal in the viewer's language
        method: 'POST', signal: AbortSignal.timeout(150000),
        headers: {'Content-Type': 'application/json', 'X-Embodiq-Token': written},
        body: JSON.stringify({question: asked, language: E.language()})});
    }).then(function (response) {
      return response.json().then(function (body) { if (!response.ok) throw new Error(body.error || response.status); });
    }).then(function () {
      pending.done = true;
      var box = slots.chat.querySelector('form.ask input');
      if (box) box.value = '';
      toEnd = true;
      fetchDetail(episode, true);
    }).catch(function (error) {
      pending = null;
      toEnd = false;
      failure = {episode: episode.id, message: error.message};
    }).then(function () { if (wanted) drawChat(); });
  }
  slots.chat.addEventListener('click', function (event) {
    var expand = event.target.closest('.expand');
    if (expand) { opened[expand.dataset.expand] = !opened[expand.dataset.expand]; drawChat(); return; }
    var suggested = event.target.closest('[data-question]');
    if (suggested) askQuestion(suggested.dataset.question);
  });
  slots.chat.addEventListener('submit', function (event) {
    event.preventDefault();
    askQuestion(event.target.elements.question.value);
  });

  function draw() {
    if (!wanted) return;
    var machine = wanted.machine, models = wanted.models || {}, shown = current();
    drawSignals();
    fill(slots.brain, brain(machine, models, shown));
    fill(slots.agent, agent(machine, shown));
    drawChat();
  }

  // The board's selected machine (or none: the panels hide). Called by live.js on every redraw.
  function show(board, id) {
    var machine = board && (board.machines || []).filter(function (m) { return m.id === id; })[0];
    root.hidden = !machine;
    if (!machine) { wanted = null; return; }
    if (!wanted || wanted.machine.id !== machine.id) detail = feed = null;
    wanted = {machine: machine, models: board.models, episode: machine.episode};
    draw();
    fetchDetail(machine.episode);
    fetchSignals(machine);
  }

  E.panels = {show: show};
})();
