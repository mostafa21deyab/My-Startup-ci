// Live board: draws what /api/live derived. No state rules here; the server owns them (embodiq/live_board.py).
(function () {
  'use strict';
  var POLL_MS = 2000; // the collector heartbeat interval
  var MESSAGES = {
    starting: ['Embodiq is starting up',
               'The collector is not listening yet, so no machine states are shown. This is not a collection gap.'],
    no_data: ['No reports yet',
              'Collection is running, but no machine has sent a report. This is not a collection gap.'],
    unavailable: ['Evidence database unavailable',
                  'Embodiq cannot read its evidence database, so no machine states are shown. Retrying every 2 s.'],
    unreachable: ['Embodiq is not reachable',
                  'The Live board cannot reach Embodiq, so no machine states are shown. Retrying every 2 s.']
  };
  var REPORTING = {Reporting: 'Reporting', Quiet: 'Quiet · connected, no changes', Silent: 'Silent',
                   'Not listening': 'Embodiq not listening'};

  function clock(iso) { return iso ? new Date(iso).toISOString().slice(11, 19) : '—'; }

  function duration(from, to) {
    var s = Math.max(0, Math.round((new Date(to) - new Date(from)) / 1000));
    if (s < 60) return s + ' s';
    if (s < 3600) return Math.floor(s / 60) + ' min';
    return Math.floor(s / 3600) + ' h ' + Math.floor(s % 3600 / 60) + ' min';
  }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  // The server returns time segments; here they only become marks, never narrower than MIN_MARK_PX.
  var MIN_MARK_PX = 4;
  var MARK = {Running: 'run', Stopped: 'stop', Faulted: 'fault', Unknown: 'unknown', Silent: 'silent',
              'Not listening': 'gap'};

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
    node.setAttribute('aria-label', machine.name + ', state over the last ' + window.minutes + ' min, ' +
                      clock(window.start) + ' to ' + clock(window.end));
    machine.strip.forEach(function (s) {
      var mark = el('a', 'seg s-' + (MARK[s.state] || 'unknown'));
      var left = (new Date(s.start) - from) / span * 100, width = (new Date(s.end) - new Date(s.start)) / span * 100;
      mark.style.left = 'min(' + left.toFixed(3) + '%, calc(100% - ' + MIN_MARK_PX + 'px))';
      mark.style.width = 'max(' + MIN_MARK_PX + 'px, ' + width.toFixed(3) + '%)';
      mark.dataset.machine = machine.id;
      mark.dataset.state = s.state;
      mark.dataset.changedAt = s.changed_at; // with the machine id, what Investigate opens on
      mark.title = s.label + ' · ' + clock(s.start) + '–' + clock(s.end) + ' · at ' + clock(s.changed_at);
      mark.setAttribute('aria-label', machine.name + ': ' + mark.title + '. Investigate this change');
      mark.href = investigateHref(machine.id, s.changed_at);
      node.appendChild(mark);
    });
    return node;
  }

  function tile(machine, now, window) {
    var node = el('article', 'tile');
    node.dataset.machine = machine.id;
    node.dataset.state = machine.reported_state;
    node.dataset.reporting = machine.reporting_status;
    var swatch = el('span', 'sw sw-' + machine.reported_state);
    swatch.setAttribute('aria-hidden', 'true');
    if (machine.reported_state === 'Faulted') swatch.appendChild(el('span', 'bang', '!'));
    var body = el('div', 't-body');
    if (machine.since) {
      var open = el('a', 't-name t-open', machine.name);
      open.dataset.machine = machine.id;
      open.dataset.changedAt = machine.since;
      open.href = investigateHref(machine.id, machine.since);
      open.setAttribute('aria-label', machine.name + ': ' + machine.label + '. Investigate this change');
      body.appendChild(open);
    } else body.appendChild(el('span', 't-name', machine.name));
    body.appendChild(el('span', 't-src', machine.source_label));
    body.appendChild(el('span', 't-main', machine.label));
    var sub = [];
    if (machine.since && !machine.stale) sub.push('for ' + duration(machine.since, now));
    sub.push(REPORTING[machine.reporting_status] || machine.reporting_status);
    sub.push('last heard ' + clock(machine.last_heard));
    body.appendChild(el('span', 't-sub', sub.join(' · ')));
    if (machine.reported_state !== 'Running') body.appendChild(strip(machine, window));
    node.appendChild(swatch);
    node.appendChild(body);
    return node;
  }

  function show(kind) {
    var status = document.getElementById('live-status');
    status.replaceChildren();
    if (kind) {
      status.appendChild(el('h2', null, MESSAGES[kind][0]));
      status.appendChild(el('p', null, MESSAGES[kind][1]));
    }
    status.hidden = !kind;
  }

  // One band for our own outage, whatever the number of machines it covers.
  function outage(intervals) {
    var labels = document.getElementById('outage-labels');
    labels.replaceChildren.apply(labels, intervals.map(function (o) { return el('strong', null, o.label); }));
    document.getElementById('outage').hidden = !intervals.length;
  }

  function lastHeard(silent) {
    document.getElementById('lh-title').textContent =
      'Last heard · ' + silent.length + ' Silent machine' + (silent.length === 1 ? '' : 's');
    var rows = document.getElementById('lh-rows');
    rows.replaceChildren.apply(rows, silent.map(function (m) {
      var row = el('tr');
      var area = [m.area, m.line].filter(Boolean).join(' · ') || 'Unassigned';
      [m.name, area, clock(m.last_heard), m.last_reported_state || '—'].forEach(function (text) {
        row.appendChild(el('td', null, text));
      });
      var value = el('td');
      if (m.stale) value.appendChild(el('span', 'stale', 'stale'));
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
    head.appendChild(el('span', 'area-n', String(a.machine_count)));
    head.appendChild(el('p', 'area-sum', a.summary));
    node.appendChild(head);
    a.lines.forEach(function (line) {
      if (line.name) node.appendChild(el('div', 'line-h', line.name));
      var list = el('div', 'tiles');
      line.machines.forEach(function (id) { list.appendChild(tile(byId[id], now, window)); });
      node.appendChild(list);
    });
    return node;
  }

  function applyFilter(board) {
    var total = board ? board.machines.length : 0;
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
    if (!filter) out.textContent = 'Showing all ' + total + ' machines.';
    else if (!matched) out.textContent = 'No machines are ' + filter + ' right now. 0 of ' + total +
      '. Click the card again to clear.';
    else out.textContent = 'Showing ' + matched + ' ' + filter + ' of ' + total +
      '. Others dimmed, order kept. Click the card again to clear.';
  }

  var latest = null;

  function render(board) {
    latest = board;
    document.getElementById('updated').textContent = 'updated ' + clock(board.generated_at);
    var ready = board.status === 'ok';
    show(ready ? null : board.status);
    outage(ready ? board.not_listening : []);
    lastHeard(ready ? board.machines.filter(function (m) { return m.reporting_status === 'Silent'; }) : []);
    document.getElementById('counts').hidden = !ready;
    document.querySelectorAll('.card[data-f]').forEach(function (card) {
      var totals = board.totals.reported_state[card.dataset.f] != null ?
        board.totals.reported_state : board.totals.reporting_status;
      card.querySelector('.n').textContent = String(totals[card.dataset.f] || 0);
    });
    var byId = {};
    board.machines.forEach(function (m) { byId[m.id] = m; });
    var machines = document.getElementById('machines'), kept = focusKey(machines);
    machines.replaceChildren.apply(machines, ready ? board.areas.map(function (a) {
      return area(a, byId, board.generated_at, board.window);
    }) : []);
    document.getElementById('strip-window').textContent = 'last ' + board.window.minutes + ' min, ' +
      clock(board.window.start) + '–' + clock(board.window.end);
    document.getElementById('strip-key').hidden = !ready;
    applyFilter(board);
    refocus(machines, kept);
  }

  // A redraw replaces the tiles, so keyboard focus moves to the same mark or tile link in the new board; when that
  // change is no longer drawn, to the machine's tile link.
  function focusKey(machines) {
    var n = document.activeElement;
    if (!machines.contains(n) || !n.dataset.machine) return null;
    return {machine: n.dataset.machine, at: n.dataset.changedAt, seg: n.classList.contains('seg')};
  }

  function refocus(machines, key) {
    if (!key) return;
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
      history.replaceState(null, '', filter ? '/live?f=' + encodeURIComponent(filter) : '/live');
      applyFilter(latest);
    });
  });

  function fail(kind) {
    document.getElementById('updated').textContent = 'not updated';
    show(kind);
    outage([]);
    lastHeard([]);
    document.getElementById('counts').hidden = true;
    document.getElementById('strip-key').hidden = true;
    document.getElementById('machines').replaceChildren();
  }

  function poll() {
    fetch('/api/live', {cache: 'no-store'}).then(function (response) {
      if (response.status === 503) return fail('unavailable');
      if (!response.ok) return fail('unreachable');
      return response.json().then(render);
    }).catch(function () { fail('unreachable'); }).then(function () { setTimeout(poll, POLL_MS); });
  }

  poll();
})();
