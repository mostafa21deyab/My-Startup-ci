// Live board: draws what /api/live derived. No state rules here; the server owns them (embodiq/live_board.py).
// UI words in English and German (#95); the server's own texts follow its language (#96).
(function () {
  'use strict';
  var POLL_MS = 2000; // the collector heartbeat interval
  var E = window.Embodiq, clock = E.clock, el = E.el, MARK = E.MARK, t = E.t, num = E.num;

  E.words({
    en: {
      live: 'Live', counts: 'Counts', panels: 'Selected machine', stripLegend: 'Strip legend',
      rlState: 'Reported state', rlRep: 'Reporting status',
      Faulted: 'Faulted', Stopped: 'Stopped', Running: 'Running', Unknown: 'Unknown',
      Silent: 'Silent', Quiet: 'Quiet', Reporting: 'Reporting', 'Not listening': 'Not listening',
      hFaulted: 'Reported state: active fault code', hStopped: 'Reported state: says not moving',
      hRunning: 'Reported state: says moving', hUnknown: 'Reported state: Silent or no usable state',
      hSilent: 'Reporting status: reports not reaching us', hQuiet: 'Reporting status: connected, no changes',
      hReporting: 'Reporting status: changes arriving', hNotListening: 'Reporting status: Embodiq not listening',
      countsNote: 'Counts are filters. Click one to dim the rest. Board order never changes: area, then line.',
      all: function (n) { return 'Showing all ' + num(n) + ' machine' + (n === 1 ? '' : 's') + '.'; },
      none: function (f, n) { return 'No machines are ' + f + ' right now. 0 of ' + num(n) + '. Click the card again to clear.'; },
      some: function (m, f, n) { return 'Showing ' + num(m) + ' ' + f + ' of ' + num(n) + '. Others dimmed, order kept. Click the card again to clear.'; },
      warned: 'early warning', calloutHead: 'Early warning · inference',
      forTime: function (d) { return 'for ' + d; }, lastHeard: function (at) { return 'last heard ' + at; },
      investigate: function (name, what) { return name + ': ' + what + '. Investigate this change'; },
      stripAria: function (name, minutes, from, to) { return name + ', state over the last ' + num(minutes) + ' min, ' + from + ' to ' + to; },
      inBands: 'Within its healthy baseline bands', inference: function (text) { return 'Inference: ' + text; },
      openEpisode: 'Open warning episode: ask why before the stop',
      pick: function (name) { return 'Show ' + name + ' in the panels below; click again to unpin'; },
      pinned: 'Pinned',
      lhTitle: function (n) { return 'Last heard · ' + num(n) + ' Silent machine' + (n === 1 ? '' : 's'); },
      thMachine: 'Machine', thArea: 'Area', thHeard: 'Last heard', thState: 'Last reported state', thValue: 'Value',
      stale: 'stale', strips: 'Strips:',
      stripWindow: function (minutes, from, to) { return 'last ' + num(minutes) + ' min, ' + from + '–' + to + ', on cards not Running. Click a mark or a machine to investigate it.'; },
      kStop: 'Stopped · stripes', kFault: 'Faulted · solid', kSilent: 'Silent · bold hatch, outlined',
      kGap: 'Embodiq not listening · fine cross-hatch',
      outageSub: 'Our collector received no reports in this interval. This is not a machine event; machines are not counted as Silent for it.',
      foot: 'Embodiq shows what machines report. It does not establish why.',
      updated: function (at) { return 'updated ' + at; }, notUpdated: 'not updated', error: 'Error',
      what: 'no machine states are shown', retry: 'Retrying every 2 s.'
    },
    de: {
      live: 'Live', counts: 'Zählungen', panels: 'Ausgewählte Maschine', stripLegend: 'Legende der Streifen',
      rlState: 'Gemeldeter Zustand', rlRep: 'Meldestatus',
      Faulted: 'Störung', Stopped: 'Gestoppt', Running: 'Läuft', Unknown: 'Unbekannt',
      Silent: 'Stumm', Quiet: 'Ruhig', Reporting: 'Meldet', 'Not listening': 'Hört nicht zu',
      hFaulted: 'Gemeldeter Zustand: aktiver Störcode', hStopped: 'Gemeldeter Zustand: meldet Stillstand',
      hRunning: 'Gemeldeter Zustand: meldet Bewegung', hUnknown: 'Gemeldeter Zustand: stumm oder kein verwertbarer Zustand',
      hSilent: 'Meldestatus: Meldungen erreichen uns nicht', hQuiet: 'Meldestatus: verbunden, keine Änderungen',
      hReporting: 'Meldestatus: Änderungen treffen ein', hNotListening: 'Meldestatus: Embodiq hört nicht zu',
      countsNote: 'Die Zählungen sind Filter. Ein Klick blendet die übrigen ab. Die Reihenfolge bleibt: Bereich, dann Linie.',
      all: function (n) { return 'Alle ' + num(n) + ' Maschinen angezeigt.'; },
      none: function (f, n) { return 'Derzeit keine Maschine mit „' + f + '“. 0 von ' + num(n) + '. Karte erneut klicken zum Aufheben.'; },
      some: function (m, f, n) { return num(m) + ' mit „' + f + '“ von ' + num(n) + ' angezeigt. Übrige abgeblendet, Reihenfolge bleibt. Karte erneut klicken zum Aufheben.'; },
      warned: 'Frühwarnung', calloutHead: 'Frühwarnung · Inferenz',
      forTime: function (d) { return 'seit ' + d; }, lastHeard: function (at) { return 'zuletzt empfangen ' + at; },
      investigate: function (name, what) { return name + ': ' + what + '. Diese Änderung untersuchen'; },
      stripAria: function (name, minutes, from, to) { return name + ', Zustand der letzten ' + num(minutes) + ' min, ' + from + ' bis ' + to; },
      inBands: 'Innerhalb seiner gesunden Basisbänder', inference: function (text) { return 'Inferenz: ' + text; },
      openEpisode: 'Warnepisode öffnen: vor dem Stillstand nachfragen',
      pick: function (name) { return name + ' unten in den Feldern zeigen; erneut klicken löst die Fixierung'; },
      pinned: 'Fixiert',
      lhTitle: function (n) { return 'Zuletzt empfangen · ' + num(n) + ' stumme Maschine' + (n === 1 ? '' : 'n'); },
      thMachine: 'Maschine', thArea: 'Bereich', thHeard: 'Zuletzt empfangen', thState: 'Zuletzt gemeldeter Zustand', thValue: 'Wert',
      stale: 'veraltet', strips: 'Streifen:',
      stripWindow: function (minutes, from, to) { return 'letzte ' + num(minutes) + ' min, ' + from + '–' + to + ', auf Karten, die nicht laufen. Eine Markierung oder Maschine anklicken, um sie zu untersuchen.'; },
      kStop: 'Gestoppt · Streifen', kFault: 'Störung · voll', kSilent: 'Stumm · kräftige Schraffur, umrandet',
      kGap: 'Embodiq hört nicht zu · feine Kreuzschraffur',
      outageSub: 'Unser Collector hat in diesem Zeitraum keine Meldungen erhalten. Das ist kein Maschinenereignis; Maschinen zählen dafür nicht als stumm.',
      foot: 'Embodiq zeigt, was Maschinen melden. Es stellt nicht fest, warum.',
      updated: function (at) { return 'aktualisiert ' + at; }, notUpdated: 'nicht aktualisiert', error: 'Fehler',
      what: 'werden keine Maschinenzustände angezeigt', retry: 'Neuer Versuch alle 2 s.'
    }
  });

  function duration(from, to) {
    var s = Math.max(0, Math.round((new Date(to) - new Date(from)) / 1000));
    if (s < 60) return num(s) + ' s';
    if (s < 3600) return num(Math.floor(s / 60)) + ' min';
    return num(Math.floor(s / 3600)) + ' h ' + num(Math.floor(s % 3600 / 60)) + ' min';
  }

  // The server returns time segments; here they only become marks, never narrower than MIN_MARK_PX.
  var MIN_MARK_PX = 4;

  var filter = null; // the pressed count card: a Reported state or a Reporting status; view state only

  // Investigate opens on one machine's change; the board filter rides along so "Back to board" restores it.
  function investigateHref(machine, at) {
    return '/investigate?machine=' + encodeURIComponent(machine) + '&at=' + encodeURIComponent(at) +
      (filter ? '&f=' + encodeURIComponent(filter) : '');
  }

  function strip(machine, window) {
    var from = new Date(window.start), span = new Date(window.end) - from;
    var node = el('div', 'strip');
    node.setAttribute('role', 'group');
    node.setAttribute('aria-label', t('stripAria', machine.name, window.minutes, clock(window.start), clock(window.end)));
    machine.strip.forEach(function (s) {
      var mark = el('a', 'seg s-' + (MARK[s.state] || 'unknown'));
      var left = (new Date(s.start) - from) / span * 100, width = (new Date(s.end) - new Date(s.start)) / span * 100;
      mark.style.left = 'min(' + left.toFixed(3) + '%, calc(100% - ' + MIN_MARK_PX + 'px))';
      mark.style.width = 'max(' + MIN_MARK_PX + 'px, ' + width.toFixed(3) + '%)';
      mark.dataset.machine = machine.id;
      mark.dataset.state = s.state;
      mark.dataset.changedAt = s.changed_at; // with the machine id, what Investigate opens on
      mark.title = s.label + ' · ' + clock(s.start) + '–' + clock(s.end) + ' · at ' + clock(s.changed_at);
      mark.setAttribute('aria-label', t('investigate', machine.name, mark.title));
      mark.href = investigateHref(machine.id, s.changed_at);
      node.appendChild(mark);
    });
    return node;
  }

  // What a tile pulses on: its reported state, whether it has an early warning, and a new open episode (#89). Not its
  // reporting status (Quiet and Reporting take turns in normal running) nor the warning's numbers (they move with
  // every forecast).
  var drawn = {}; // machine id -> its look on the last redraw
  function changed(machine) {
    var look = machine.reported_state + '|' + Boolean(machine.early_warning) + '|' +
      (machine.episode ? machine.episode.id : ''), before = drawn[machine.id];
    drawn[machine.id] = look;
    return before !== undefined && before !== look;
  }

  // The state pill: its colour, mark and word. Our outage and Silent come first: the reported state is then unknown.
  function pill(machine) {
    var kind, word;
    if (machine.reporting_status === 'Not listening') { kind = 'gap'; word = t('Not listening'); }
    else if (machine.reporting_status === 'Silent') { kind = 'silent'; word = t('Silent'); }
    else {
      kind = MARK[machine.reported_state] || 'unknown';
      word = t(machine.reported_state);
      if (machine.reported_state === 'Faulted' && machine.fault_code != null) word += ' ' + machine.fault_code;
      if (machine.reported_state === 'Running' && machine.early_warning) { kind = 'warn'; word += ' · ' + t('warned'); }
    }
    var node = el('span', 'pill ' + kind);
    if (kind === 'fault') node.appendChild(el('b', 'bang', '!'));
    node.appendChild(el('span', 'pw', word));
    node.title = word;
    return node;
  }

  function line(cls, text, inference) {
    var node = el('span', cls, text);
    node.title = inference ? t('inference', inference) : text;
    return node;
  }

  // Long texts that fit (#98): a card shows each item's short label; its full text opens on a tap, a click or
  // Enter (a button), shows on hover (its title), and stays open across redraws. `opened`: machine|role keys.
  var opened = {};
  function more(machine, role, cls, shorts, fulls, inference) {
    var key = machine.id + '|' + role, open = Boolean(opened[key]), id = 'full-' + role + '-' + machine.id;
    var button = el('button', 'more ' + cls);
    button.type = 'button';
    button.dataset.machine = machine.id;
    button.dataset.role = role;
    button.setAttribute('aria-expanded', String(open));
    button.setAttribute('aria-controls', id);
    shorts.forEach(function (part) { button.appendChild(el('span', part[0], part[1])); });
    var texts = fulls.filter(Boolean).concat(inference ? [t('inference', inference)] : []);
    button.title = texts.join('\n');
    var full = el('div', role === 'warn-more' ? 'c-full' : 't-full');
    full.id = id;
    full.hidden = !open;
    texts.forEach(function (text) { full.appendChild(el('p', null, text)); });
    return [button, full];
  }

  // The amber callout under a warned machine (#95, as in the concept): the warning, an inference, and its episode.
  function callout(machine) {
    var warning = machine.early_warning, node = el('div', 'callout');
    node.appendChild(el('span', 'c-eye', t('calloutHead')));
    var shorts = [['t-warn', warning.short_label || warning.label]];
    if (warning.cause_short) shorts.push(['t-warn-detail', warning.cause_short]);
    more(machine, 'warn-more', 'c-more', shorts, [warning.label, warning.detail, warning.cause], warning.inference)
      .forEach(function (part) { node.appendChild(part); });
    if (warning.episode) {  // its warning episode in the workspace (#75): why, and questions, before the stop
      var episode = el('a', 't-warn-episode', t('openEpisode'));
      episode.href = warning.episode.href;
      node.appendChild(episode);
    }
    return node;
  }

  function tile(machine, now, window) {
    var node = el('article', 'tile');
    if (changed(machine)) node.classList.add('changed'); // one pulse, on this redraw only (CSS; off with reduced motion)
    node.dataset.machine = machine.id;
    node.dataset.state = machine.reported_state;
    node.dataset.reporting = machine.reporting_status;
    if (machine.episode) node.dataset.episode = machine.episode.id; // its open warning or incident episode (#98)
    if (selected && selected.machine === machine.id) {
      node.dataset.selected = 'true';
      node.setAttribute('aria-current', 'true');
    }
    var head = el('div', 't-head');
    if (machine.since) {
      var open = el('a', 't-name t-open', machine.name);
      open.dataset.machine = machine.id;
      open.dataset.changedAt = machine.since;
      open.href = investigateHref(machine.id, machine.since);
      open.setAttribute('aria-label', t('investigate', machine.name, machine.label));
      head.appendChild(open);
    } else head.appendChild(el('span', 't-name', machine.name));
    head.appendChild(line('t-src', machine.source_label));
    // A click on the card (this button's hit area covers it) shows the machine in the panels and pins it (#98).
    var pick = el('button', 't-pick', pinned === machine.id ? t('pinned') : '');
    pick.type = 'button';
    pick.dataset.machine = machine.id;
    pick.dataset.role = 'pick';
    pick.setAttribute('aria-pressed', String(pinned === machine.id));
    pick.setAttribute('aria-label', t('pick', machine.name));
    head.appendChild(pick);
    node.appendChild(head);
    var row = el('div', 't-row');
    row.appendChild(pill(machine));
    row.appendChild(el('span', 't-last', t('lastHeard', clock(machine.last_heard))));
    node.appendChild(row);
    // The server's own words for the state, when they say more than the pill (a fault's motion, a robot's word).
    // (German, #96: the plain state word, "Läuft", says no more than the pill either.)
    var plain = latest && latest.words ? latest.words.reported_state[machine.reported_state] : null;
    if (machine.label !== machine.reported_state && machine.label !== plain) node.appendChild(line('t-main', machine.label));
    var sub = [];
    if (machine.since && !machine.stale) sub.push(t('forTime', duration(machine.since, now)));
    sub.push(machine.reporting_label);
    node.appendChild(line('t-sub', sub.join(' · ')));
    // Model output, an inference: one short line each, the full texts on demand (#98).
    var shorts = [], fulls = [], models = [];
    (machine.deviations || []).forEach(function (deviation) {
      shorts.push(['t-dev', deviation.short_label || deviation.label]);
      fulls.push(deviation.label);
      models.push(deviation.inference);
    });
    if (machine.health_score) {
      var banded = (machine.deviations || []).some(function (d) { return d.model && d.model.id === 'healthy-bands'; });
      if (!banded) { shorts.push(['t-dev', t('inBands')]); fulls.push(t('inBands')); }
      shorts.push(['t-health', machine.health_score.short_label || machine.health_score.label]);
      fulls.push(machine.health_score.label);
      models.push(machine.health_score.inference);
    }
    if (shorts.length) {
      models = models.filter(function (m, i) { return m && models.indexOf(m) === i; });
      more(machine, 'more', 't-more', shorts, fulls, models.join(' · '))
        .forEach(function (part) { node.appendChild(part); });
    }
    if (machine.early_warning) {
      node.dataset.warning = 'true'; // the card's amber edge: an inference, its reported state keeps its pill word
      node.appendChild(callout(machine));
    }
    if (machine.show_strip) node.appendChild(strip(machine, window));
    return node;
  }

  // A callout hangs under its card; the row keeps room for the tallest one, and a card in the right half opens its
  // callout leftwards so it stays on the page.
  function placeCallouts(machines) {
    machines.querySelectorAll('.tiles').forEach(function (row) {
      var room = 0, half = row.getBoundingClientRect().left + row.clientWidth / 2;
      row.querySelectorAll('.callout').forEach(function (node) {
        if (getComputedStyle(node).position !== 'absolute') return;
        if (node.parentNode.getBoundingClientRect().left > half) node.dataset.end = 'true';
        room = Math.max(room, node.offsetHeight + 16);
      });
      row.style.marginBottom = room ? room + 'px' : '';
    });
  }

  function show(kind) {
    var status = document.getElementById('live-status');
    status.replaceChildren();
    if (kind) {
      var message = E.messages(t('what'), t('retry'))[kind];
      status.appendChild(el('h2', null, message[0]));
      status.appendChild(el('p', null, message[1]));
    }
    status.hidden = !kind;
  }

  // The team store could not be read: the board still shows the machines, and says its episode links are missing
  // (neutral, as every error: an icon and the word, never red).
  function episodeLinks(missing) {
    var line = document.getElementById('episode-links');
    line.replaceChildren();
    if (missing) {
      line.appendChild(el('span', 'error-mark', '✕')).setAttribute('aria-hidden', 'true');
      line.appendChild(el('strong', 'error-word', t('error')));
      line.appendChild(document.createTextNode(' ' + missing.label));
    }
    line.hidden = !missing;
  }

  // One band for our own outage, whatever the number of machines it covers.
  function outage(intervals) {
    var labels = document.getElementById('outage-labels');
    labels.replaceChildren.apply(labels, intervals.map(function (o) { return el('strong', null, o.label); }));
    document.getElementById('outage').hidden = !intervals.length;
  }

  function lastHeard(silent) {
    document.getElementById('lh-title').textContent = t('lhTitle', silent.length);
    var rows = document.getElementById('lh-rows');
    rows.replaceChildren.apply(rows, silent.map(function (m) {
      var row = el('tr');
      [m.name, m.place, clock(m.last_heard), m.last_reported_state || '—'].forEach(function (text) {
        row.appendChild(el('td', null, text));
      });
      var value = el('td');
      if (m.stale) value.appendChild(el('span', 'stale', t('stale')));
      row.appendChild(value);
      return row;
    }));
    document.getElementById('last-heard').hidden = !silent.length;
  }

  function area(a, byId, now, window) {
    var node = el('section', 'area');
    node.dataset.area = a.name;
    var head = el('header', 'area-h');
    head.appendChild(el('h2', null, a.name));
    head.appendChild(el('span', 'area-n', num(a.machine_count)));
    head.appendChild(el('p', 'area-sum', a.summary));
    node.appendChild(head);
    a.lines.forEach(function (l) {
      if (l.name) node.appendChild(el('div', 'line-h', l.name));
      var list = el('div', 'tiles');
      l.machines.forEach(function (id) { list.appendChild(tile(byId[id], now, window)); });
      node.appendChild(list);
    });
    return node;
  }

  function applyFilter(board) {
    var total = board && board.machines ? board.machines.length : 0;
    var matched = 0;
    document.querySelectorAll('.card[data-f]').forEach(function (card) {
      card.setAttribute('aria-pressed', String(card.dataset.f === filter));
    });
    document.querySelectorAll('#machines .tile').forEach(function (node) {
      var match = node.dataset.state === filter || node.dataset.reporting === filter;
      if (match) matched++;
      if (filter) node.dataset.match = String(match); else delete node.dataset.match;
    });
    document.querySelectorAll('#machines a[data-changed-at]').forEach(function (link) {
      link.href = investigateHref(link.dataset.machine, link.dataset.changedAt);
    });
    var out = document.getElementById('filt');
    if (!filter) out.textContent = t('all', total);
    else if (!matched) out.textContent = t('none', t(filter), total);
    else out.textContent = t('some', matched, t(filter), total);
  }

  // The selected machine (#98, for the panels of #89–#91): the pinned one; else it stays on the machine whose open
  // episode it shows while that episode is open, so a warning that comes and goes, or a newer episode elsewhere,
  // never moves the view; else the machine with the newest open episode. View state only; the server names the
  // episodes (`episode` on each machine, `newest_episode`).
  // The URL hash keeps the selection (#89): "#machine=<id>", with "&pin" when pinned, so a reload or a shared link
  // opens the same machine. A hash machine that is not pinned is kept by the same rule as any selection.
  var pinned = null, selected = null; // selected: {machine, episode}
  function fromHash() {
    var asked = new URLSearchParams(location.hash.slice(1));
    return asked.get('machine') ? {machine: asked.get('machine'), pin: asked.has('pin')} : null;
  }
  var hashed = fromHash();
  function choose(board) {
    var byId = {};
    (board.machines || []).forEach(function (m) { byId[m.id] = m; });
    var episode = function (m) { return m.episode ? m.episode.id : null; };
    if (hashed && byId[hashed.machine]) {
      pinned = hashed.pin ? hashed.machine : null;
      selected = {machine: hashed.machine, episode: episode(byId[hashed.machine])};
    }
    hashed = null;
    if (pinned && !byId[pinned]) pinned = null;
    var current = selected && byId[selected.machine];
    if (pinned) selected = {machine: pinned, episode: episode(byId[pinned])};
    else if (current && selected.episode && episode(current) === selected.episode) return;
    else if (board.newest_episode) selected = {machine: board.newest_episode.machine, episode: board.newest_episode.id};
    else if (!current) selected = null; // nothing open: keep what is shown
  }
  function keepHash() {
    var hash = selected ? '#machine=' + encodeURIComponent(selected.machine) + (pinned ? '&pin' : '') : '';
    if (location.hash !== hash) history.replaceState(null, '', location.pathname + location.search + hash);
  }
  window.addEventListener('hashchange', function () { // a link edited or pasted in this tab
    hashed = fromHash();
    if (latest) render(latest);
  });

  var latest = null;

  function render(board) {
    latest = board;
    if (board.status === 'ok') { choose(board); keepHash(); }
    var panels = document.getElementById('panels');
    if (selected) panels.dataset.machine = selected.machine; else delete panels.dataset.machine;
    E.panels.show(board.status === 'ok' ? board : null, selected && selected.machine);
    document.getElementById('updated').textContent = t('updated', clock(board.generated_at));
    var ready = board.status === 'ok';
    show(ready ? null : board.status);
    outage(ready ? board.not_listening : []);
    episodeLinks(ready && board.episode_links);
    lastHeard(ready ? board.machines.filter(function (m) { return m.reporting_status === 'Silent'; }) : []);
    document.getElementById('counts').hidden = document.getElementById('filt-row').hidden = !ready;
    document.querySelectorAll('.card[data-f]').forEach(function (card) {
      var totals = board.totals.reported_state[card.dataset.f] != null ?
        board.totals.reported_state : board.totals.reporting_status;
      var count = totals[card.dataset.f] || 0;
      card.querySelector('.n').textContent = num(count);
      card.dataset.zero = String(!count); // the Faulted count is red only when a machine is faulted, grey at 0
    });
    var byId = {};
    board.machines.forEach(function (m) { byId[m.id] = m; });
    var machines = document.getElementById('machines'), kept = focusKey(machines);
    machines.replaceChildren.apply(machines, ready ? board.areas.map(function (a) {
      return area(a, byId, board.generated_at, board.window);
    }) : []);
    placeCallouts(machines);
    document.getElementById('strip-window').textContent =
      t('stripWindow', board.window.minutes, clock(board.window.start), clock(board.window.end));
    document.getElementById('strip-key').hidden = !ready;
    applyFilter(board);
    refocus(machines, kept);
  }

  // A redraw replaces the tiles, so keyboard focus moves to the same mark or tile link in the new board; when that
  // change is no longer drawn, to the machine's tile link.
  function focusKey(machines) {
    var n = document.activeElement;
    if (!machines.contains(n) || !n.dataset.machine) return null;
    return {machine: n.dataset.machine, at: n.dataset.changedAt, seg: n.classList.contains('seg'), role: n.dataset.role};
  }

  function refocus(machines, key) {
    if (!key) return;
    if (key.role) { // a pick or full-text button: the same one in the new board
      var button = [].filter.call(machines.querySelectorAll('button[data-role]'), function (b) {
        return b.dataset.machine === key.machine && b.dataset.role === key.role;
      })[0];
      if (button) return button.focus({preventScroll: true});
    }
    var links = [].filter.call(machines.querySelectorAll('a[data-machine]'), function (a) {
      return a.dataset.machine === key.machine;
    });
    var same = links.filter(function (a) { return a.classList.contains('seg') === key.seg && a.dataset.changedAt === key.at; });
    var next = same[0] || links.filter(function (a) { return a.classList.contains('t-open'); })[0];
    if (next) next.focus({preventScroll: true});
  }

  var FILTERS = [].map.call(document.querySelectorAll('.card[data-f]'), function (card) { return card.dataset.f; });
  var asked = new URLSearchParams(location.search).get('f'); // kept in the URL, so Investigate can come back to it
  if (FILTERS.indexOf(asked) >= 0) filter = asked;

  document.querySelectorAll('.card[data-f]').forEach(function (card) {
    card.addEventListener('click', function () {
      filter = filter === card.dataset.f ? null : card.dataset.f;
      history.replaceState(null, '', (filter ? '/live?f=' + encodeURIComponent(filter) : '/live') + location.hash);
      applyFilter(latest);
    });
  });

  // Tiles are redrawn on every poll, so their buttons are handled here, once. A pick pins (or unpins) a machine; a
  // full-text button opens or closes its text in place.
  document.getElementById('machines').addEventListener('click', function (event) {
    var button = event.target.closest('button[data-role]');
    if (!button) return;
    var id = button.dataset.machine, role = button.dataset.role;
    if (role === 'pick') {
      pinned = pinned === id ? null : id;
      selected = pinned ? selected : null;
      if (latest) render(latest);
      return;
    }
    var key = id + '|' + role, open = !opened[key];
    if (open) opened[key] = true; else delete opened[key];
    button.setAttribute('aria-expanded', String(open));
    document.getElementById(button.getAttribute('aria-controls')).hidden = !open;
    placeCallouts(document.getElementById('machines'));
  });

  var failed = null;
  function fail(kind) {
    failed = kind;
    latest = null;
    document.getElementById('updated').textContent = t('notUpdated');
    show(kind);
    outage([]);
    episodeLinks(null);
    lastHeard([]);
    document.getElementById('counts').hidden = document.getElementById('filt-row').hidden = true;
    document.getElementById('strip-key').hidden = true;
    document.getElementById('machines').replaceChildren();
    E.panels.show(null);
  }

  // A new language redraws the last board in it at once; the server's texts follow on the next poll (#96).
  E.onLanguage(function () {
    if (latest) render(latest); else if (failed) fail(failed);
  });

  function poll() {
    // The server's own texts in the header's language (#96); none picked: the site's.
    var language = window.Embodiq && window.Embodiq.language ? window.Embodiq.language() : null;
    fetch('/api/live' + (language ? '?lang=' + encodeURIComponent(language) : ''), {cache: 'no-store'}).then(function (response) {
      if (response.status === 503) return fail('unavailable');
      if (!response.ok) return fail('unreachable');
      return response.json().then(function (board) { failed = null; render(board); });
    }).catch(function () { fail('unreachable'); }).then(function () { setTimeout(poll, POLL_MS); });
  }

  poll();
})();
