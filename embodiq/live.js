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

  function tile(machine, now) {
    var node = el('article', 'tile');
    node.dataset.machine = machine.id;
    node.dataset.state = machine.reported_state;
    node.dataset.reporting = machine.reporting_status;
    var swatch = el('span', 'sw sw-' + machine.reported_state);
    swatch.setAttribute('aria-hidden', 'true');
    if (machine.reported_state === 'Faulted') swatch.appendChild(el('span', 'bang', '!'));
    var body = el('div', 't-body');
    body.appendChild(el('span', 't-name', machine.name));
    body.appendChild(el('span', 't-src', machine.source_label));
    body.appendChild(el('span', 't-main', machine.label));
    var sub = [];
    if (machine.since && !machine.stale) sub.push('for ' + duration(machine.since, now));
    sub.push(REPORTING[machine.reporting_status] || machine.reporting_status);
    sub.push('last heard ' + clock(machine.last_heard));
    body.appendChild(el('span', 't-sub', sub.join(' · ')));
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

  function render(board) {
    document.getElementById('updated').textContent = 'updated ' + clock(board.generated_at);
    var ready = board.status === 'ok';
    show(ready ? null : board.status);
    outage(ready ? board.not_listening : []);
    lastHeard(ready ? board.machines.filter(function (m) { return m.reporting_status === 'Silent'; }) : []);
    var machines = document.getElementById('machines');
    machines.replaceChildren.apply(machines, ready ? board.machines.map(function (m) {
      return tile(m, board.generated_at);
    }) : []);
  }

  function fail(kind) {
    document.getElementById('updated').textContent = 'not updated';
    show(kind);
    outage([]);
    lastHeard([]);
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
