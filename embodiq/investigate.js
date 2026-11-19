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
  function fine(iso) { // HH:MM:SS, with tenths when the change was not on a whole second
    var d = new Date(iso), t = d.getUTCMilliseconds();
    return clock(iso) + (t ? '.' + Math.floor(t / 100) : '');
  }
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
    {key: 'fault_code', label: 'fault code', draw: faultLane},
    // Drawn over the gap hatch (never under it, never filling it), and only when there are late reports.
    {key: 'late_reports', label: 'late reports', over: lateLane,
     when: function (view) { return view.lanes.late_reports.length > 0; }}
  ];
  function lanesOf(view) { return LANES.filter(function (lane) { return !lane.when || lane.when(view); }); }

  // Late reports: hollow marks at the claimed (unverified) time, labelled with the time they arrived.
  function lateLane(view, g, y, h) {
    var late = view.lanes.late_reports, s = '', xs = [];
    late.forEach(function (r) {
      var x = g.x(r.claimed_time);
      xs.push(x);
      s += '<circle cx="' + x.toFixed(1) + '" cy="' + (y + h / 2) + '" r="6" class="late" data-claimed="' +
        esc(r.claimed_time) + '"><title>' + esc('Late report at claimed ' + clock(r.claimed_time) + ', ' + r.label) +
        '</title></circle>';
    });
    var arrived = late.map(function (r) { return clock(r.received_at); });
    var first = arrived.reduce(function (a, b) { return b < a ? b : a; }), last = arrived.reduce(function (a, b) {
      return b > a ? b : a; });
    var text = late.length + ' late · time not verified, arrived ' + first + (last !== first ? '–' + last : '');
    var tw = text.length * 6.2 + 8, right = Math.max.apply(null, xs) + 12, left = Math.min.apply(null, xs) - 12;
    var x0 = right + tw <= g.rx ? right : Math.max(g.lx, left - tw);
    return s + '<rect x="' + x0.toFixed(1) + '" y="' + (y + 1) + '" width="' + tw.toFixed(1) + '" height="' + (h - 2) +
      '" class="notebg"/><text x="' + (x0 + 4).toFixed(1) + '" y="' + (y + 17) + '" class="note">' + esc(text) +
      '</text>';
  }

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
    var lanes = lanesOf(view);
    var gaps = view.lanes.gaps, band = Math.max(1, gaps.length) * 20, top = 16 + band, bot = top + lanes.length * PT;
    var H = bot + 44;
    var g = {
      lx: LX, rx: RX,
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
      '</title><desc id="tl-sr">' + esc(lanes.length + ' lanes by arrival time. Cursor at ' + clock(cursorAt) + '.' +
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
    lanes.forEach(function (lane, i) {
      var y = top + i * PT + 6;
      s += '<g data-lane="' + lane.key + '"><text x="0" y="' + (y + 11) + '" class="ln">' + esc(view.machine.name) +
        '</text><text x="0" y="' + (y + 25) + '" class="ls">' + lane.label + '</text>' +
        '<rect x="' + LX + '" y="' + y + '" width="' + (g.x(view.window.received_until) - LX).toFixed(1) +
        '" height="' + LH + '" class="track"/>' + (lane.draw ? lane.draw(view, g, y, LH) : '');
      gaps.forEach(function (gap) { // gaps stay hatched on every lane; only late marks sit over them, unfilled
        var x0 = g.x(gap.start), w = Math.max(MIN_MARK, g.x(gap.end) - x0);
        s += '<rect x="' + x0.toFixed(1) + '" y="' + y + '" width="' + w.toFixed(1) + '" height="' + LH +
          '" class="' + (gap.side === 'collector' ? 'f-gap' : 'f-silent') + '"><title>' + esc(gapWords(gap)) +
          '</title></rect>';
      });
      s += (lane.over ? lane.over(view, g, y, LH) : '') + '</g>';
    });
    s += '<g data-cursor="' + esc(cursorAt) + '"><line x1="' + cx.toFixed(1) + '" y1="' + (top - 6) + '" x2="' +
      cx.toFixed(1) + '" y2="' + bot + '" class="cursor"/><rect x="' + (cx - 40).toFixed(1) + '" y="' + (bot + 1) +
      '" width="80" height="20" rx="3" class="curl"/><text x="' + cx.toFixed(1) + '" y="' + (bot + 15) +
      '" class="curt" text-anchor="middle">' + clock(cursorAt) + '</text></g>';
    return s + '</svg>';
  }

  // Signed seconds from the cursor, as the server words them ("+1.0 s"), without the "by arrival" suffix.
  function shortOffset(n) { return n.offset.replace(/ by arrival$/, ''); }

  function zoom(view) {
    var z = view.close_in_time.zoom, W = 760, LX = 132, RX = 748, top = 30, PT = 34, LH = 20;
    var A = ms(z.start), B = ms(z.end), until = ms(z.received_until), at = view.selected.at;
    var bot = top + z.machines.length * PT, H = bot + 24;
    function x(iso) { return LX + (ms(iso) - A) / (B - A) * (RX - LX); }
    var near = view.close_in_time.neighbours, cx = x(at);
    var s = '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' + esc('Ten seconds around the cursor at ' +
      clock(at) + '. ' + (near.length ? near.map(function (n) { return n.name + ' ' + n.offset; }).join('; ') :
      'No other machine changed') + '.') + '">';
    for (var k = -5; k <= 5; k++) {
      var tx = (LX + (k + 5) / 10 * (RX - LX)).toFixed(1);
      s += '<line x1="' + tx + '" y1="' + (top - 4) + '" x2="' + tx + '" y2="' + bot + '" class="grid"/>' +
        '<text x="' + tx + '" y="' + (H - 6) + '" class="tick" text-anchor="middle">' +
        (k === 0 ? '0 s · cursor' : (k > 0 ? '+' : '\u2212') + Math.abs(k) + ' s') + '</text>';
    }
    if (until < B) s += '<rect x="' + x(z.received_until).toFixed(1) + '" y="' + (top - 4) + '" width="' +
      (RX - x(z.received_until)).toFixed(1) + '" height="' + (bot - top + 4) + '" class="future"/>';
    z.machines.forEach(function (m, i) {
      var y = top + i * PT + 4;
      s += '<g data-zoom-machine="' + esc(m.id) + '"><text x="0" y="' + (y + 15) + '" class="ln">' + esc(m.name) +
        '</text>';
      m.segments.forEach(function (seg) {
        var cls = FILL[seg.state] || (seg.state === 'Silent' ? 'silent' : 'gap');
        var x0 = x(seg.start), w = Math.max(MIN_MARK, x(seg.end) - x0);
        s += '<rect x="' + x0.toFixed(1) + '" y="' + y + '" width="' + w.toFixed(1) + '" height="' + LH +
          '" class="f-' + cls + '"><title>' + esc(seg.label + ' · ' + clock(seg.start) + '–' + clock(seg.end)) +
          '</title></rect>';
        var text = seg.state === 'Faulted' ? '! ' + seg.label.split(' · ')[0] : seg.state;
        var tx = x0 + 8, tw = text.length * 7 + 8;
        if (tx < cx + 4 && tx + tw > cx - 4) tx = cx + 6; // kept off the cursor line; dropped when it does not fit
        if (FILL[seg.state] && tx + tw <= x0 + w) s += '<text x="' + tx.toFixed(1) + '" y="' + (y + 14) +
          '" class="' + (seg.state === 'Stopped' ? 'vs' : 'vt') + '">' + esc(text) + '</text>';
      });
      s += '</g>';
    });
    var lastX = -1e9, row = 0;
    near.forEach(function (n) { // a dashed line at each listed change, labelled with its signed offset
      var nx = x(n.at);
      row = nx - lastX < 48 ? 1 - row : 0;
      lastX = nx;
      // The label is centred on its line, but never crosses the cursor: it moves to the side the change is on.
      var label = shortOffset(n), half = label.length * 3.8, lx = nx, anchor = 'middle';
      if (nx >= cx && nx - half < cx + 4) { lx = cx + 4; anchor = 'start'; }
      if (nx < cx && nx + half > cx - 4) { lx = cx - 4; anchor = 'end'; }
      s += '<line x1="' + nx.toFixed(1) + '" y1="' + (16 + row * 12) + '" x2="' + nx.toFixed(1) + '" y2="' + bot +
        '" class="nbl"/><text x="' + lx.toFixed(1) + '" y="' + (13 + row * 12) + '" class="offl" ' +
        'text-anchor="' + anchor + '">' + esc(label) + '</text>';
    });
    return s + '<line x1="' + cx.toFixed(1) + '" y1="16" x2="' + cx.toFixed(1) + '" y2="' + bot +
      '" class="cursor-s"/></svg>';
  }

  function closeInTime(view) {
    var close = view.close_in_time, near = close.neighbours, list = document.getElementById('close');
    var machines = near.reduce(function (ids, n) { if (ids.indexOf(n.machine) < 0) ids.push(n.machine); return ids; }, []);
    document.getElementById('c-n').textContent = machines.length + ' other machine' + (machines.length === 1 ? '' : 's');
    list.replaceChildren();
    if (!near.length) {
      list.appendChild(el('p', 'none', 'No other machine changed within ±' + close.seconds + ' s of ' +
        clock(view.selected.at) + ' by arrival.'));
      return;
    }
    var ol = el('ol');
    near.forEach(function (n) {
      var li = el('li'), who = el('span');
      li.appendChild(el('span', 'sw sw-' + (n.state === 'Silent' ? 'Silent' : n.state), null)).setAttribute('aria-hidden', 'true');
      who.appendChild(el('span', 'who', n.name));
      who.appendChild(document.createTextNode(' '));
      who.appendChild(el('span', 'muted', n.source_label + (n.area ? ' · ' + n.area : '')));
      who.appendChild(el('br'));
      who.appendChild(el('span', 'what', n.label + ' at ' + fine(n.at)));
      li.appendChild(who);
      li.appendChild(el('span', 'off', shortOffset(n)));
      li.appendChild(el('span', 'rule', [n.offset, n.time_note, close.caveat].filter(Boolean).join(' · ')));
      var act = el('span', 'act'), link = el('a', 'btn', 'Put cursor on ' + n.name);
      link.href = '/investigate?machine=' + encodeURIComponent(n.machine) + '&at=' + encodeURIComponent(n.at) +
        (FILTER ? '&f=' + encodeURIComponent(FILTER) : '');
      act.appendChild(link);
      li.appendChild(act);
      ol.appendChild(li);
    });
    list.appendChild(ol);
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
    document.getElementById('zm-win').textContent = clock(view.close_in_time.zoom.start) + '–' +
      clock(view.close_in_time.zoom.end) + ' · by arrival';
    document.getElementById('zoom').innerHTML = zoom(view);
    closeInTime(view);
    var tl = document.getElementById('tl');
    tl.innerHTML = timeline(view);
    var cursor = tl.querySelector('.cursor').getBoundingClientRect(), box = tl.getBoundingClientRect();
    tl.scrollLeft += cursor.left - box.left - box.width / 2; // on a narrow screen, start with the cursor in view
    var zm = document.getElementById('zoom'), zc = zm.querySelector('.cursor-s').getBoundingClientRect();
    zm.scrollLeft += zc.left - zm.getBoundingClientRect().left - zm.getBoundingClientRect().width / 2;
    raw.view = view;
    raw.rows = view.reports.reports.slice();
    raw.page = view.reports;
    drawRaw();
  }

  // Raw reports: this machine's reports received in the window, newest first, one page at a time. Received time and
  // the claimed or source time stay in separate columns. A cut page is a notice with Load more, never a gap.
  var raw = {view: null, rows: [], page: null};

  function stamp(iso, beside) {
    var t = new Date(iso).toISOString();
    return (beside && new Date(beside).toISOString().slice(0, 10) !== t.slice(0, 10) ? t.slice(0, 10) + ' ' : '') +
      t.slice(11, 23);
  }

  function claimed(row) {
    if (!row.claimed_time) return el('td', 'muted', 'none');
    var basis = row.late ? 'time not verified' : row.source_kind === 'sparkplug' ? row.claimed_time_basis : 'source';
    return el('td', 'mono', stamp(row.claimed_time, row.received_at) + ' · ' + basis);
  }

  function drawRaw() {
    var rows = raw.rows, page = raw.page, view = raw.view;
    document.getElementById('raw-n').textContent = rows.length;
    var box = document.getElementById('raw');
    if (!rows.length) {
      box.replaceChildren(el('div', 'empty-box', 'No reports from ' + view.machine.name + ' received in ' +
        clock(view.window.start) + '–' + clock(view.window.received_until) + '.'));
    } else {
      var table = el('table'), head = el('tr'), body = el('tbody');
      var robot = view.machine.source_kind === 'sparkplug';
      table.appendChild(el('caption', 'muted', 'Newest first by received time · ' + rows.length + ' reports · ' +
        clock(view.window.start) + '–' + clock(view.window.received_until) +
        (robot ? ' · robot claimed times are unverified publisher-asserted' : '')));
      ['Received (Embodiq)', 'Signal = value', 'Claimed time (source)', 'Quality', 'Note'].forEach(function (h) {
        var th = el('th', null, h);
        th.scope = 'col';
        head.appendChild(th);
      });
      table.appendChild(el('thead')).appendChild(head);
      rows.forEach(function (row) {
        var tr = el('tr', row.late ? 'latr' : row.received_at === view.selected.at ? 'cur' : null);
        var when = el('td', 'mono link'), link = el('a', null, stamp(row.received_at));
        link.href = row.inspect;
        when.appendChild(link);
        tr.appendChild(when);
        tr.appendChild(el('td', 'mono', row.summary));
        tr.appendChild(claimed(row));
        tr.appendChild(row.quality ? el('td', null, row.quality) : el('td', 'muted', 'not reported'));
        var note = el('td');
        if (row.late) note.appendChild(el('span', 'late-tag', 'Late report'));
        else if (row.received_at === view.selected.at) note.appendChild(el('b', null, 'at cursor'));
        tr.appendChild(note);
        body.appendChild(tr);
      });
      table.appendChild(body);
      box.replaceChildren(table);
    }
    var trunc = document.getElementById('trunc');
    trunc.replaceChildren();
    if (page.truncated) {
      var notice = el('div', 'trunc');
      notice.setAttribute('role', 'note');
      var more = el('button', 'btn sm', 'Load more');
      more.type = 'button';
      more.addEventListener('click', function () { loadMore(more); });
      notice.append(el('span', null, 'Showing newest ' + rows.length + ' reports. Older ones in this window not shown.'),
                    more);
      trunc.appendChild(notice);
    }
  }

  function loadMore(button) {
    if (button.getAttribute('aria-busy')) return;
    button.setAttribute('aria-busy', 'true');
    button.textContent = 'Loading…';
    fetch(raw.page.more, {cache: 'no-store'}).then(function (response) {
      if (!response.ok) throw new Error('Load more failed');
      return response.json();
    }).then(function (page) {
      raw.rows = raw.rows.concat(page.reports);
      raw.page = page;
      drawRaw();
    }).catch(function () {
      button.removeAttribute('aria-busy');
      button.textContent = 'Load more (failed, try again)';
    });
  }

  function setTab(rawTab) {
    var tl = document.getElementById('tab-tl'), tr = document.getElementById('tab-raw');
    tl.setAttribute('aria-selected', String(!rawTab));
    tr.setAttribute('aria-selected', String(rawTab));
    tl.tabIndex = rawTab ? -1 : 0;
    tr.tabIndex = rawTab ? 0 : -1;
    document.getElementById('p-tl').hidden = rawTab;
    document.getElementById('p-raw').hidden = !rawTab;
  }
  document.getElementById('tab-tl').addEventListener('click', function () { setTab(false); });
  document.getElementById('tab-raw').addEventListener('click', function () { setTab(true); });
  document.getElementById('tabs').addEventListener('keydown', function (event) {
    if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return;
    var toRaw = document.getElementById('tab-raw').getAttribute('aria-selected') !== 'true';
    setTab(toRaw);
    document.getElementById(toRaw ? 'tab-raw' : 'tab-tl').focus();
  });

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
