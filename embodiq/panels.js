// The selected machine's panels on the Live board (#89, spec #83), under the machine row: Signals | Brain | Agent |
// Chat, as in the concept walkthrough. Brain draws what each model concluded, from the live board (`models`, the
// machine's deviations, health score and early warning) and from its open episode (likely causes, case memory),
// each labelled an inference, or names the model off or failed. Agent draws the episode's steps exactly as the API
// reports them (`agent` on the episode detail): a step is ticked only when the server says it finished. Signals
// (#90) draws the machine's banded signals from the read-only chart feed, as the server orders and cuts them. Chat
// (#91) is a later step; its slot says so. No rules of its own beyond which text goes where.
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
      chatH: 'Chat', chatEpisode: 'Questions about this episode are asked in the Workspace for now.',
      chatEmpty: 'No open episode on this machine. When an early warning or a fault opens one, ask about it in ' +
        'the Workspace.'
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

  // ---- The later slot: Chat (#91) ----
  function chat(machine) {
    var episode = machine.episode;
    return '<h2><span>' + esc(t('chatH')) + '</span></h2><p class="empty">' + esc(t(episode ? 'chatEpisode' : 'chatEmpty')) +
      '</p>' + (episode ? '<a class="btn" href="' + esc(episode.href) + '">' + esc(t('workspaceEpisode')) + '</a>' : '');
  }

  function draw() {
    if (!wanted) return;
    var machine = wanted.machine, models = wanted.models || {}, shown = current();
    drawSignals();
    fill(slots.brain, brain(machine, models, shown));
    fill(slots.agent, agent(machine, shown));
    fill(slots.chat, chat(machine));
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
