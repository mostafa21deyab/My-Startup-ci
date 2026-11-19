// Investigate: draws what /api/investigate derived for one machine's change, ±10 min, by arrival time.
// No state rules here; the server owns them (embodiq/investigate.py). It does not auto-refresh while open.
(function () {
  'use strict';
  var params = new URLSearchParams(location.search);
  var MACHINE = params.get('machine') || '', AT = params.get('at') || '', FILTER = params.get('f');
  var MESSAGES = {
    starting: ['Embodiq is starting up', 'The collector is not listening yet, so there is nothing to investigate.'],
    unavailable: ['Evidence database unavailable', 'Embodiq cannot read its evidence database. Reload to try again.'],
    unreachable: ['Embodiq is not reachable', 'Investigate cannot reach Embodiq. Reload to try again.']
  };
  var GAP_KIND = {robot_death: 'robot death reported', sequence_gap: 'reports missed (sequence gap)',
                  no_valid_birth: 'no valid birth', coverage_interrupted: 'connection lost'};
  var FILL = {Running: 'run', Stopped: 'stop', Faulted: 'fault', Unknown: 'unknown'};
  var MIN_MARK = 4;

  function clock(iso) { return iso ? new Date(iso).toISOString().slice(11, 19) : '—'; }
  function ms(iso) { return new Date(iso).getTime(); }
  function esc(text) {
    return String(text).replace(/[&<>"]/g, function (c) { return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; });
  }
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  document.getElementById('back').href = FILTER ? '/live?f=' + encodeURIComponent(FILTER) : '/live';
  document.getElementById('nav-live').href = document.getElementById('back').href;
  document.getElementById('nav-inv').href = location.pathname + location.search;

  function show(title, text) {
    var status = document.getElementById('inv-status');
    status.replaceChildren(el('h2', null, title), el('p', null, text));
    status.hidden = false;
    document.getElementById('inv-view').hidden = true;
  }

  // Lanes of the ±10 min timeline, top to bottom. Each draws its own row; gaps are hatched over every row after.
  var LANES = [
    {key: 'reported_state', label: 'reported state', draw: stateLane},
    {key: 'fault_code', label: 'fault code', draw: faultLane}
  ];

  function stateLane(view, g, y, h) {
    var s = '';
    view.lanes.reported_state.forEach(function (seg) {
      if (!FILL[seg.state]) return; // Silent and our outage are drawn as gaps
      var x0 = g.x(seg.start), w = Math.max(MIN_MARK, g.x(seg.end) - x0);
      s += '<rect x="' + x0.toFixed(1) + '" y="' + y + '" width="' + w.toFixed(1) + '" height="' + h +
        '" class="f-' + FILL[seg.state] + '"><title>' + esc(seg.label + ' · ' + clock(seg.start) + '–' +
        clock(seg.end)) + '</title></rect>';
      s += g.label(x0, w, y + 17, seg.state === 'Faulted' ? '! ' + seg.label.split(' · ')[0] : seg.state,
                   seg.state === 'Stopped' ? 'vs' : 'vt');
    });
    return s;
  }

  function faultLane(view, g, y, h) {
    var s = '';
    view.lanes.fault_code.forEach(function (seg) {
      var x0 = g.x(seg.start), w = Math.max(MIN_MARK, g.x(seg.end) - x0);
      if (seg.fault_code) {
        s += '<rect x="' + x0.toFixed(1) + '" y="' + y + '" width="' + w.toFixed(1) + '" height="' + h +
          '" class="f-fault"/>' + g.label(x0 + w + 4, 40, y + 17, String(seg.fault_code), 'vf');
      } else {
        s += '<line x1="' + x0.toFixed(1) + '" y1="' + (y + h / 2) + '" x2="' + (x0 + w).toFixed(1) + '" y2="' +
          (y + h / 2) + '" class="code0"/>' + g.label(x0 + 24, w - 24, y + 9, '0', 'cv'); // clear of a code label
      }
    });
    return s;
  }

  function gapWords(gap) {
    if (gap.side === 'collector') return gap.label;
    return 'Silent · ' + (GAP_KIND[gap.kind] || gap.kind) + ' ' + clock(gap.began_at) + '–' +
      (gap.open ? 'now' : clock(gap.end));
  }

  function timeline(view) {
    var W = 760, LX = 132, RX = 748, PT = 48, LH = 26;
    var A = ms(view.window.start), B = ms(view.window.end), until = ms(view.window.received_until);
    var cursorAt = view.selected.at, cx = LX + (ms(cursorAt) - A) / (B - A) * (RX - LX);
    var gaps = view.lanes.gaps, band = Math.max(1, gaps.length) * 20, top = 16 + band, bot = top + LANES.length * PT;
    var H = bot + 44;
    var g = {
      x: function (iso) { return LX + (ms(iso) - A) / (B - A) * (RX - LX); },
      // A value label inside its mark, kept off the cursor line; dropped when it does not fit.
      label: function (x0, w, y, text, cls) {
        var tw = text.length * 7 + 8, x = x0 + 6;
        if (x < cx + 4 && x + tw > cx - 4) x = cx + 6;
        if (x + tw > x0 + w + (cls === 'vf' ? 40 : 0) || x + tw > RX) return '';
        return '<text x="' + x.toFixed(1) + '" y="' + y + '" class="' + cls + '">' + esc(text) + '</text>';
      }
    };
    var words = gaps.map(gapWords);
    var s = '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-labelledby="tl-t tl-sr">' +
      '<title id="tl-t">' + esc(view.machine.name + ', ' + clock(view.window.start) + ' to ' + clock(view.window.end)) +
      '</title><desc id="tl-sr">' + esc(LANES.length + ' lanes by arrival time. Cursor at ' + clock(cursorAt) + '.' +
      words.map(function (w) { return ' ' + w + ', cross-hatched on every lane.'; }).join('')) + '</desc>';
    var step = 120000;
    for (var t = Math.ceil(A / step) * step; t <= B; t += step) {
      var tx = (LX + (t - A) / (B - A) * (RX - LX)).toFixed(1);
      s += '<line x1="' + tx + '" y1="' + (top - 4) + '" x2="' + tx + '" y2="' + bot + '" class="grid"/>' +
        '<text x="' + tx + '" y="' + (H - 6) + '" class="tick" text-anchor="middle">' +
        new Date(t).toISOString().slice(11, 16) + '</text>';
    }
    if (until < B) {
      var fx = g.x(view.window.received_until);
      s += '<rect x="' + fx.toFixed(1) + '" y="' + (top - 4) + '" width="' + (RX - fx).toFixed(1) + '" height="' +
        (bot - top + 4) + '" class="future"/>';
      if (RX - fx > 130) s += '<text x="' + (RX - 6) + '" y="' + (bot - 8) + '" class="futl" text-anchor="end">' +
        'not yet received</text>';
    }
    gaps.forEach(function (gap, i) { // one labelled band row per gap, above the lanes
      var x0 = g.x(gap.start), w = Math.max(MIN_MARK, g.x(gap.end) - x0), y = 4 + i * 20;
      s += '<rect x="' + x0.toFixed(1) + '" y="' + y + '" width="' + w.toFixed(1) + '" height="14" class="' +
        (gap.side === 'collector' ? 'gband' : 'sband') + '"/>';
      var right = x0 + w + 6;
      s += right + 260 < RX ?
        '<text x="' + right.toFixed(1) + '" y="' + (y + 12) + '" class="note">' + esc(words[i]) + '</text>' :
        '<text x="' + (x0 - 6).toFixed(1) + '" y="' + (y + 12) + '" class="note" text-anchor="end">' + esc(words[i]) + '</text>';
    });
    LANES.forEach(function (lane, i) {
      var y = top + i * PT + 6;
      s += '<g data-lane="' + lane.key + '"><text x="0" y="' + (y + 11) + '" class="ln">' + esc(view.machine.name) +
        '</text><text x="0" y="' + (y + 25) + '" class="ls">' + lane.label + '</text>' +
        '<rect x="' + LX + '" y="' + y + '" width="' + (g.x(view.window.received_until) - LX).toFixed(1) +
        '" height="' + LH + '" class="track"/>' + lane.draw(view, g, y, LH);
      gaps.forEach(function (gap) { // gaps stay hatched on every lane; nothing is drawn over them
        var x0 = g.x(gap.start), w = Math.max(MIN_MARK, g.x(gap.end) - x0);
        s += '<rect x="' + x0.toFixed(1) + '" y="' + y + '" width="' + w.toFixed(1) + '" height="' + LH +
          '" class="' + (gap.side === 'collector' ? 'f-gap' : 'f-silent') + '"><title>' + esc(gapWords(gap)) +
          '</title></rect>';
      });
      s += '</g>';
    });
    s += '<g data-cursor="' + esc(cursorAt) + '"><line x1="' + cx.toFixed(1) + '" y1="' + (top - 6) + '" x2="' +
      cx.toFixed(1) + '" y2="' + bot + '" class="cursor"/><rect x="' + (cx - 40).toFixed(1) + '" y="' + (bot + 1) +
      '" width="80" height="20" rx="3" class="curl"/><text x="' + cx.toFixed(1) + '" y="' + (bot + 15) +
      '" class="curt" text-anchor="middle">' + clock(cursorAt) + '</text></g>';
    return s + '</svg>';
  }

  function facts(view) {
    var m = view.machine, sel = view.selected, rep = m.reporting_status;
    if (m.stale) rep += ' · last heard ' + clock(m.last_heard);
    var rows = [
      ['Change', sel.label + ' at ' + clock(sel.at) + ' by arrival', 'd-change'],
      ['Source', m.source_label],
      ['Area', [m.area, m.line].filter(Boolean).join(' · ')],
      ['Now', m.label],
      ['Reporting', rep],
      ['Window', clock(view.window.start) + ' – ' + clock(view.window.end) + ' (±10 min)' +
        (view.lanes.gaps.length ? ' · ' + view.lanes.gaps.length + ' collection gap' +
          (view.lanes.gaps.length === 1 ? '' : 's') : '') +
        (ms(view.window.received_until) < ms(view.window.end) ? ' · part not yet received' : '')]
    ];
    var list = document.getElementById('facts');
    list.replaceChildren();
    rows.forEach(function (row) {
      var value = el('dd', null, row[1]);
      if (row[2]) value.id = row[2];
      if (row[0] === 'Reporting' && m.stale) value.appendChild(el('span', 'stale', 'stale')).before(' ');
      list.appendChild(el('dt', null, row[0]));
      list.appendChild(value);
    });
  }

  function render(view) {
    var m = view.machine, sel = view.selected;
    document.getElementById('inv-status').hidden = true;
    document.getElementById('inv-view').hidden = false;
    document.title = m.name + ' · Investigate · Embodiq';
    document.getElementById('d-crumb').textContent = m.name + ' · change at ' + clock(sel.at);
    var sw = document.getElementById('d-sw');
    sw.className = 'sw sw-' + m.reported_state;
    sw.replaceChildren();
    if (m.reported_state === 'Faulted') sw.appendChild(el('span', 'bang', '!'));
    document.getElementById('d-h').textContent = m.name;
    var state = document.getElementById('d-state');
    state.className = 'd-state ds-' + m.reported_state;
    state.textContent = m.label;
    facts(view);
    document.getElementById('tl-win').textContent = clock(view.window.start) + '–' + clock(view.window.end) +
      ' · by arrival time';
    var tl = document.getElementById('tl');
    tl.innerHTML = timeline(view);
    var cursor = tl.querySelector('.cursor').getBoundingClientRect(), box = tl.getBoundingClientRect();
    tl.scrollLeft += cursor.left - box.left - box.width / 2; // on a narrow screen, start with the cursor in view
  }

  fetch('/api/investigate?machine=' + encodeURIComponent(MACHINE) + '&at=' + encodeURIComponent(AT),
        {cache: 'no-store'}).then(function (response) {
    if (response.status === 503) return show.apply(null, MESSAGES.unavailable);
    if (response.status === 400 || response.status === 404) {
      return response.json().then(function (body) {
        show(response.status === 404 ? 'Change not found' : 'Cannot open this change', body.error);
      });
    }
    if (!response.ok) return show.apply(null, MESSAGES.unreachable);
    return response.json().then(function (view) {
      if (view.status !== 'ok') return show.apply(null, MESSAGES[view.status] || MESSAGES.unreachable);
      render(view);
    });
  }).catch(function () { show.apply(null, MESSAGES.unreachable); });
})();
