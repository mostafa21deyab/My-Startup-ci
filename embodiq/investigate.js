// Investigate: draws what /api/investigate derived for one machine's change, ±10 min, by arrival time.
// No state rules here; the server owns them (embodiq/investigate.py). It does not auto-refresh while open.
// UI words in English and German (#99); the server's own texts (state labels, offsets, notes) follow its language (#96).
(function () {
  'use strict';
  var params = new URLSearchParams(location.search);
  var MACHINE = params.get('machine') || '', AT = params.get('at') || '', FILTER = params.get('f');
  var E = window.Embodiq, clock = E.clock, el = E.el, MARK = E.MARK, GAP_MARKS = E.GAP_MARKS, t = E.t, num = E.num;
  var MIN_MARK = 4;

  E.words({
    en: {
      back: 'Back to board', evidence: 'Evidence', timeline: 'Timeline', rawReports: 'Raw reports',
      tlHead: 'Timeline · ±10 min', zoomHead: '±5 s around the cursor', closeHead: 'Close in time · ±5 s',
      legend: 'Legend', lgRun: 'Running', lgStop: 'Stopped', lgFault: 'Faulted', lgSilent: 'Silent (machine)',
      lgGap: 'Embodiq not listening', lgLate: 'Late report · time not verified',
      foot: 'Facts reported by machines. Embodiq does not establish why a change happened.',
      what: 'there is nothing to investigate', retry: 'Reload to try again.',
      notFound: 'Change not found', cannotOpen: 'Cannot open this change',
      asOf: function (at) { return 'as of ' + at; }, notLoaded: 'not loaded',
      docTitle: function (name) { return name + ' · Investigate · Embodiq'; },
      crumb: function (name, at) { return name + ' · change at ' + at; },
      byArrivalTime: 'by arrival time', byArrival: 'by arrival',
      // the ±10 min timeline
      laneState: 'reported state', laneCode: 'fault code', laneLate: 'late reports', notYet: 'not yet received',
      lateMark: function (at, label) { return 'Late report at claimed ' + at + ', ' + label; },
      lateNote: function (n, arrived) { return num(n) + ' late · time not verified, arrived ' + arrived; },
      tlTitle: function (name, from, to) { return name + ', ' + from + ' to ' + to; },
      tlDesc: function (n, at) { return num(n) + ' lanes by arrival time. Cursor at ' + at + '.'; },
      gapDesc: function (words) { return words + ', cross-hatched on every lane.'; },
      // the ±5 s strip and the close-in-time list
      cursorTick: '0 s · cursor',
      zoomAria: function (at, list) { return 'Ten seconds around the cursor at ' + at + '. ' + list + '.'; },
      noneChanged: 'No other machine changed',
      others: function (n) { return num(n) + ' other machine' + (n === 1 ? '' : 's'); },
      noneNear: function (seconds, at) {
        return 'No other machine changed within ±' + num(seconds) + ' s of ' + at + ' by arrival.'; },
      changeAt: function (label, at) { return label + ' at ' + at; },
      putCursor: function (name) { return 'Put cursor on ' + name; },
      rawOf: function (name) { return 'Raw reports of ' + name; },
      // facts
      fChange: 'Change', fSource: 'Source', fArea: 'Area', fNow: 'Now', fReporting: 'Reporting', fWindow: 'Window',
      changeFact: function (label, at) { return label + ' at ' + at + ' by arrival'; },
      lastHeard: function (at) { return 'last heard ' + at; }, stale: 'stale',
      windowFact: function (from, to) { return from + ' – ' + to + ' (±10 min)'; },
      gaps: function (n) { return num(n) + ' collection gap' + (n === 1 ? '' : 's'); },
      partNotYet: 'part not yet received',
      // raw reports
      noReports: function (name, from, to) { return 'No reports from ' + name + ' received in ' + from + '–' + to + '.'; },
      caption: function (n, from, to) { return 'Newest first by received time · ' + num(n) + ' reports · ' + from + '–' + to; },
      robotNote: 'robot claimed times are unverified publisher-asserted',
      thReceived: 'Received (Embodiq)', thSignal: 'Signal = value', thClaimed: 'Claimed time (source)',
      thQuality: 'Quality', thNote: 'Note', none: 'none', notReported: 'not reported', lateReport: 'Late report',
      atCursor: 'at cursor',
      showingNewest: function (n) { return 'Showing newest ' + num(n) + ' reports. Older ones in this window not shown.'; },
      loadMore: 'Load more', loadFailed: 'Load more (failed, try again)'
    },
    de: {
      back: 'Zurück zur Übersicht', evidence: 'Belege', timeline: 'Zeitachse', rawReports: 'Rohmeldungen',
      tlHead: 'Zeitachse · ±10 min', zoomHead: '±5 s um den Cursor', closeHead: 'Zeitlich nah · ±5 s',
      legend: 'Legende', lgRun: 'Läuft', lgStop: 'Gestoppt', lgFault: 'Störung', lgSilent: 'Stumm (Maschine)',
      lgGap: 'Embodiq hört nicht zu', lgLate: 'Verspätete Meldung · Zeit nicht geprüft',
      foot: 'Von Maschinen gemeldete Fakten. Embodiq stellt nicht fest, warum sich etwas geändert hat.',
      what: 'gibt es nichts zu untersuchen', retry: 'Zum erneuten Versuch neu laden.',
      notFound: 'Änderung nicht gefunden', cannotOpen: 'Diese Änderung lässt sich nicht öffnen',
      asOf: function (at) { return 'Stand ' + at; }, notLoaded: 'nicht geladen',
      docTitle: function (name) { return name + ' · Untersuchen · Embodiq'; },
      crumb: function (name, at) { return name + ' · Änderung um ' + at; },
      byArrivalTime: 'nach Eingangszeit', byArrival: 'nach Eingang',
      laneState: 'gemeldeter Zustand', laneCode: 'Störcode', laneLate: 'verspätete Meldungen', notYet: 'noch nicht empfangen',
      lateMark: function (at, label) { return 'Verspätete Meldung, angegeben ' + at + ', ' + label; },
      lateNote: function (n, arrived) { return num(n) + ' verspätet · Zeit nicht geprüft, eingegangen ' + arrived; },
      tlTitle: function (name, from, to) { return name + ', ' + from + ' bis ' + to; },
      tlDesc: function (n, at) { return num(n) + ' Spuren nach Eingangszeit. Cursor bei ' + at + '.'; },
      gapDesc: function (words) { return words + ', auf jeder Spur kreuzschraffiert.'; },
      cursorTick: '0 s · Cursor',
      zoomAria: function (at, list) { return 'Zehn Sekunden um den Cursor bei ' + at + '. ' + list + '.'; },
      noneChanged: 'Keine andere Maschine hat sich geändert',
      others: function (n) { return num(n) + ' andere Maschine' + (n === 1 ? '' : 'n'); },
      noneNear: function (seconds, at) {
        return 'Keine andere Maschine hat sich innerhalb von ±' + num(seconds) + ' s um ' + at + ' nach Eingang geändert.'; },
      changeAt: function (label, at) { return label + ' um ' + at; },
      putCursor: function (name) { return 'Cursor auf ' + name + ' setzen'; },
      rawOf: function (name) { return 'Rohmeldungen von ' + name; },
      fChange: 'Änderung', fSource: 'Quelle', fArea: 'Bereich', fNow: 'Jetzt', fReporting: 'Meldestatus', fWindow: 'Fenster',
      changeFact: function (label, at) { return label + ' um ' + at + ' nach Eingang'; },
      lastHeard: function (at) { return 'zuletzt empfangen ' + at; }, stale: 'veraltet',
      windowFact: function (from, to) { return from + ' – ' + to + ' (±10 min)'; },
      gaps: function (n) { return num(n) + ' Erfassungslücke' + (n === 1 ? '' : 'n'); },
      partNotYet: 'teils noch nicht empfangen',
      noReports: function (name, from, to) { return 'Keine Meldungen von ' + name + ' empfangen in ' + from + '–' + to + '.'; },
      caption: function (n, from, to) { return 'Neueste zuerst nach Eingangszeit · ' + num(n) + ' Meldungen · ' + from + '–' + to; },
      robotNote: 'vom Roboter angegebene Zeiten sind ungeprüfte Angaben des Senders',
      thReceived: 'Empfangen (Embodiq)', thSignal: 'Signal = Wert', thClaimed: 'Angegebene Zeit (Quelle)',
      thQuality: 'Qualität', thNote: 'Hinweis', none: 'keine', notReported: 'nicht gemeldet', lateReport: 'Verspätete Meldung',
      atCursor: 'am Cursor',
      showingNewest: function (n) { return 'Die neuesten ' + num(n) + ' Meldungen. Ältere in diesem Fenster nicht angezeigt.'; },
      loadMore: 'Mehr laden', loadFailed: 'Mehr laden (fehlgeschlagen, erneut versuchen)'
    }
  });

  function fine(iso) { // HH:MM:SS, with tenths when the change was not on a whole second
    var d = new Date(iso), tenths = d.getUTCMilliseconds();
    return clock(iso) + (tenths ? (E.language() === 'de' ? ',' : '.') + Math.floor(tenths / 100) : '');
  }
  function ms(iso) { return new Date(iso).getTime(); }
  function esc(text) {
    return String(text).replace(/[&<>"]/g, function (c) { return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; });
  }
  document.getElementById('back').href = FILTER ? '/live?f=' + encodeURIComponent(FILTER) : '/live';

  // What the page shows now: a view, or a message (its title and text as functions of the language).
  var shown = {view: null, message: null};

  function updated(text) {
    var node = document.getElementById('updated');
    if (node) node.textContent = text;
  }

  function show(message) {
    shown.message = message;
    var status = document.getElementById('inv-status');
    status.replaceChildren(el('h2', null, message()[0]), el('p', null, message()[1]));
    status.hidden = false;
    document.getElementById('inv-view').hidden = true;
    updated(t('notLoaded'));
  }
  function standard(kind) { // a page message from board.js, worded in the language shown at the time
    return function () { var all = E.messages(t('what'), t('retry')); return all[kind] || all.unreachable; };
  }

  // Lanes of the ±10 min timeline, top to bottom. Each draws its own row; gaps are hatched over every row after.
  var LANES = [
    {key: 'reported_state', label: 'laneState', draw: stateLane},
    {key: 'fault_code', label: 'laneCode', draw: faultLane},
    // Drawn over the gap hatch (never under it, never filling it), and only when there are late reports.
    {key: 'late_reports', label: 'laneLate', over: lateLane,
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
        esc(r.claimed_time) + '"><title>' + esc(t('lateMark', clock(r.claimed_time), r.label)) + '</title></circle>';
    });
    var arrived = late.map(function (r) { return clock(r.received_at); });
    var first = arrived.reduce(function (a, b) { return b < a ? b : a; }), last = arrived.reduce(function (a, b) {
      return b > a ? b : a; });
    var text = t('lateNote', late.length, first + (last !== first ? '–' + last : ''));
    var tw = text.length * 6.2 + 8, right = Math.max.apply(null, xs) + 12, left = Math.min.apply(null, xs) - 12;
    var x0 = right + tw <= g.rx ? right : Math.max(g.lx, left - tw);
    return s + '<rect x="' + x0.toFixed(1) + '" y="' + (y + 1) + '" width="' + tw.toFixed(1) + '" height="' + (h - 2) +
      '" class="notebg"/><text x="' + (x0 + 4).toFixed(1) + '" y="' + (y + 17) + '" class="note">' + esc(text) +
      '</text>';
  }

  function stateLane(view, g, y, h) {
    var s = '';
    view.lanes.reported_state.forEach(function (seg) {
      var mark = MARK[seg.state];
      if (GAP_MARKS[mark]) return; // Silent and our outage are drawn as gaps
      var x0 = g.x(seg.start), w = Math.max(MIN_MARK, g.x(seg.end) - x0);
      s += '<rect x="' + x0.toFixed(1) + '" y="' + y + '" width="' + w.toFixed(1) + '" height="' + h +
        '" class="f-' + mark + '"><title>' + esc(seg.label + ' · ' + clock(seg.start) + '–' +
        clock(seg.end)) + '</title></rect>';
      s += g.label(x0, w, y + 17, (mark === 'fault' ? '! ' : '') + seg.short_label, mark === 'stop' ? 'vs' : 'vt');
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

  function gapWords(gap) { return gap.label; }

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
      '<title id="tl-t">' + esc(t('tlTitle', view.machine.name, clock(view.window.start), clock(view.window.end))) +
      '</title><desc id="tl-sr">' + esc([t('tlDesc', lanes.length, clock(cursorAt))].concat(words.map(function (w) {
        return t('gapDesc', w); })).join(' ')) + '</desc>';
    var step = 120000;
    for (var k = Math.ceil(A / step) * step; k <= B; k += step) {
      var tx = (LX + (k - A) / (B - A) * (RX - LX)).toFixed(1);
      s += '<line x1="' + tx + '" y1="' + (top - 4) + '" x2="' + tx + '" y2="' + bot + '" class="grid"/>' +
        '<text x="' + tx + '" y="' + (H - 6) + '" class="tick" text-anchor="middle">' +
        new Date(k).toISOString().slice(11, 16) + '</text>';
    }
    if (until < B) {
      var fx = g.x(view.window.received_until);
      s += '<rect x="' + fx.toFixed(1) + '" y="' + (top - 4) + '" width="' + (RX - fx).toFixed(1) + '" height="' +
        (bot - top + 4) + '" class="future"/>';
      if (RX - fx > 130) s += '<text x="' + (RX - 6) + '" y="' + (bot - 8) + '" class="futl" text-anchor="end">' +
        esc(t('notYet')) + '</text>';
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
        '</text><text x="0" y="' + (y + 25) + '" class="ls">' + esc(t(lane.label)) + '</text>' +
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

  // Signed seconds from the cursor by arrival ("+1.0 s", "+1,0 s" in German), rounded half away from zero to 0.1 s
  // as the server rounds its own offset text. Built from the number, so it does not depend on the server's words.
  function shortOffset(n) {
    var tenths = Math.floor((Math.round(Math.abs(n.offset_seconds) * 1000) + 50) / 100);
    return (tenths === 0 ? '' : n.offset_seconds > 0 ? '+' : '−') + num(tenths / 10, 1) + ' s';
  }

  // The ±5 s strip's offset labels: each centred on its line, moved beside the cursor when it would cross it, then
  // put in the first row where it overlaps no other label (#99). Changes with the same offset share one label.
  var OFFSET_CHAR = 7.4, OFFSET_GAP = 6, OFFSET_ROW = 18;
  function offsetLabels(near, x, cx, width) {
    var rows = [], seen = {};
    return near.filter(function (n) {
      var text = shortOffset(n);
      return seen[text] ? false : (seen[text] = true);
    }).map(function (n) {
      var nx = x(n.at), text = shortOffset(n), w = text.length * OFFSET_CHAR, left = nx - w / 2;
      if (nx >= cx && left < cx + 4) left = cx + 4;
      if (nx < cx && left + w > cx - 4) left = cx - 4 - w;
      left = Math.max(0, Math.min(width - w, left));
      var row = 0;
      while ((rows[row] || []).some(function (r) { return left < r[1] + OFFSET_GAP && r[0] < left + w + OFFSET_GAP; })) row++;
      (rows[row] = rows[row] || []).push([left, left + w]);
      return {text: text, left: left, row: row};
    });
  }

  function zoom(view) {
    var z = view.close_in_time.zoom, W = 760, LX = 132, RX = 748, PT = 34, LH = 20;
    var A = ms(z.start), B = ms(z.end), until = ms(z.received_until), at = view.selected.at;
    function x(iso) { return LX + (ms(iso) - A) / (B - A) * (RX - LX); }
    var near = view.close_in_time.neighbours, cx = x(at), labels = offsetLabels(near, x, cx, W);
    var rows = labels.reduce(function (most, l) { return Math.max(most, l.row + 1); }, 1);
    var top = 18 + rows * OFFSET_ROW, bot = top + z.machines.length * PT, H = bot + 24;
    var s = '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' + esc(t('zoomAria', clock(at),
      near.length ? near.map(function (n) { return n.name + ' ' + n.offset; }).join('; ') : t('noneChanged'))) + '">';
    for (var k = -5; k <= 5; k++) {
      var tx = (LX + (k + 5) / 10 * (RX - LX)).toFixed(1);
      s += '<line x1="' + tx + '" y1="' + (top - 4) + '" x2="' + tx + '" y2="' + bot + '" class="grid"/>' +
        '<text x="' + tx + '" y="' + (H - 6) + '" class="tick" text-anchor="middle">' +
        esc(k === 0 ? t('cursorTick') : (k > 0 ? '+' : '−') + Math.abs(k) + ' s') + '</text>';
    }
    if (until < B) s += '<rect x="' + x(z.received_until).toFixed(1) + '" y="' + (top - 4) + '" width="' +
      (RX - x(z.received_until)).toFixed(1) + '" height="' + (bot - top + 4) + '" class="future"/>';
    z.machines.forEach(function (m, i) {
      var y = top + i * PT + 4;
      s += '<g data-zoom-machine="' + esc(m.id) + '"><text x="0" y="' + (y + 15) + '" class="ln">' + esc(m.name) +
        '</text>';
      m.segments.forEach(function (seg) {
        var cls = MARK[seg.state];
        var x0 = x(seg.start), w = Math.max(MIN_MARK, x(seg.end) - x0);
        s += '<rect x="' + x0.toFixed(1) + '" y="' + y + '" width="' + w.toFixed(1) + '" height="' + LH +
          '" class="f-' + cls + '"><title>' + esc(seg.label + ' · ' + clock(seg.start) + '–' + clock(seg.end)) +
          '</title></rect>';
        var text = (cls === 'fault' ? '! ' : '') + seg.short_label;
        var tx = x0 + 8, tw = text.length * 7 + 8;
        if (tx < cx + 4 && tx + tw > cx - 4) tx = cx + 6; // kept off the cursor line; dropped when it does not fit
        if (!GAP_MARKS[cls] && tx + tw <= x0 + w) s += '<text x="' + tx.toFixed(1) + '" y="' + (y + 14) +
          '" class="' + (cls === 'stop' ? 'vs' : 'vt') + '">' + esc(text) + '</text>';
      });
      s += '</g>';
    });
    near.forEach(function (n) { // a dashed line at each listed change, from its signed offset label's row down
      var row = labels.filter(function (l) { return l.text === shortOffset(n); })[0].row, nx = x(n.at).toFixed(1);
      s += '<line x1="' + nx + '" y1="' + (17 + row * OFFSET_ROW) + '" x2="' + nx + '" y2="' + bot + '" class="nbl"/>';
    });
    labels.forEach(function (l) {
      s += '<text x="' + l.left.toFixed(1) + '" y="' + (13 + l.row * OFFSET_ROW) + '" class="offl">' + esc(l.text) +
        '</text>';
    });
    return s + '<line x1="' + cx.toFixed(1) + '" y1="4" x2="' + cx.toFixed(1) + '" y2="' + bot +
      '" class="cursor-s"/></svg>';
  }

  // A change's dot, as on Live: the reported state's colour or pattern; Silent and our outage are hatched.
  function dot(state) {
    var node = el('span', 'dot m-' + (MARK[state] || 'unknown'));
    node.setAttribute('aria-hidden', 'true');
    return node;
  }

  function closeInTime(view) {
    var close = view.close_in_time, near = close.neighbours, list = document.getElementById('close');
    var machines = near.reduce(function (ids, n) { if (ids.indexOf(n.machine) < 0) ids.push(n.machine); return ids; }, []);
    document.getElementById('c-n').textContent = t('others', machines.length);
    list.replaceChildren();
    if (!near.length) {
      list.appendChild(el('p', 'none', t('noneNear', close.seconds, clock(view.selected.at))));
      return;
    }
    var ol = el('ol');
    near.forEach(function (n) {
      var li = el('li'), who = el('span');
      li.dataset.state = n.state;
      li.appendChild(dot(n.state));
      who.appendChild(el('span', 'who', n.name));
      who.appendChild(document.createTextNode(' '));
      who.appendChild(el('span', 'muted', n.source_label + (n.area ? ' · ' + n.area : '')));
      who.appendChild(el('br'));
      who.appendChild(el('span', 'what', t('changeAt', n.label, fine(n.at))));
      li.appendChild(who);
      li.appendChild(el('span', 'off', shortOffset(n)));
      li.appendChild(el('span', 'rule', [n.offset, n.time_note, close.caveat].filter(Boolean).join(' · ')));
      var act = el('span', 'act'), link = el('a', 'btn', t('putCursor', n.name));
      link.href = '/investigate?machine=' + encodeURIComponent(n.machine) + '&at=' + encodeURIComponent(n.at) +
        (FILTER ? '&f=' + encodeURIComponent(FILTER) : '');
      act.appendChild(link);
      var rawLink = el('a', 'btn', t('rawReports'));
      rawLink.href = n.raw + (FILTER ? '&f=' + encodeURIComponent(FILTER) : '');
      rawLink.setAttribute('aria-label', t('rawOf', n.name));
      act.appendChild(rawLink);
      li.appendChild(act);
      ol.appendChild(li);
    });
    list.appendChild(ol);
  }

  function facts(view) {
    var m = view.machine, sel = view.selected, rep = m.reporting_label;
    if (m.stale) rep += ' · ' + t('lastHeard', clock(m.last_heard));
    var rows = [
      ['fChange', t('changeFact', sel.label, clock(sel.at)), 'd-change'],
      ['fSource', m.source_label],
      ['fArea', m.place],
      ['fNow', m.label],
      ['fReporting', rep],
      ['fWindow', [t('windowFact', clock(view.window.start), clock(view.window.end))].concat(
        view.lanes.gaps.length ? [t('gaps', view.lanes.gaps.length)] : [],
        ms(view.window.received_until) < ms(view.window.end) ? [t('partNotYet')] : []).join(' · ')]
    ];
    var list = document.getElementById('facts');
    list.replaceChildren();
    rows.forEach(function (row) {
      var value = el('dd', null, row[1]);
      if (row[2]) value.id = row[2];
      if (row[0] === 'fReporting' && m.stale) value.appendChild(el('span', 'stale', t('stale'))).before(' ');
      list.appendChild(el('dt', null, t(row[0])));
      list.appendChild(value);
    });
  }

  // The machine's state now, as a pill like Live's: Silent or our outage first, then the reported state ("!" on a fault).
  function statePill(m) {
    var kind = m.reporting_status === 'Not listening' ? 'gap' : m.reporting_status === 'Silent' ? 'silent' :
      MARK[m.reported_state] || 'unknown';
    var node = document.getElementById('d-state');
    node.className = 'pill ' + kind;
    node.replaceChildren();
    if (kind === 'fault') node.appendChild(el('b', 'bang', '!'));
    node.appendChild(el('span', 'pw', m.label));
    node.title = m.label;
  }

  // `again`: the same change asked again in another language; the scroll stays, the raw reports restart at their
  // first page (older pages are asked again with Load more, in the new language).
  function render(view, again) {
    shown.view = view;
    shown.message = null;
    raw.view = view;
    raw.rows = view.reports.reports.slice();
    raw.page = view.reports;
    raw.loading = raw.failed = false;
    draw();
    if (again) return;
    var tl = document.getElementById('tl');
    var cursor = tl.querySelector('.cursor').getBoundingClientRect(), box = tl.getBoundingClientRect();
    tl.scrollLeft += cursor.left - box.left - box.width / 2; // on a narrow screen, start with the cursor in view
    var zm = document.getElementById('zoom'), zc = zm.querySelector('.cursor-s').getBoundingClientRect();
    zm.scrollLeft += zc.left - zm.getBoundingClientRect().left - zm.getBoundingClientRect().width / 2;
  }

  // Draws the view in the language shown now; a language switch draws it again, keeping loaded rows and scroll.
  function draw() {
    var view = shown.view, m = view.machine, sel = view.selected;
    document.getElementById('inv-status').hidden = true;
    document.getElementById('inv-view').hidden = false;
    document.title = t('docTitle', m.name);
    updated(t('asOf', clock(view.generated_at)));
    document.getElementById('d-crumb').textContent = t('crumb', m.name, clock(sel.at));
    document.getElementById('d-h').textContent = m.name;
    statePill(m);
    facts(view);
    document.getElementById('tl-win').textContent = clock(view.window.start) + '–' + clock(view.window.end) +
      ' · ' + t('byArrivalTime');
    document.getElementById('zm-win').textContent = clock(view.close_in_time.zoom.start) + '–' +
      clock(view.close_in_time.zoom.end) + ' · ' + t('byArrival');
    var zm = document.getElementById('zoom'), tl = document.getElementById('tl');
    var zs = zm.scrollLeft, ts = tl.scrollLeft;
    zm.innerHTML = zoom(view);
    closeInTime(view);
    tl.innerHTML = timeline(view);
    zm.scrollLeft = zs;
    tl.scrollLeft = ts;
    drawRaw();
  }

  // Raw reports: this machine's reports received in the window, newest first, one page at a time. Received time and
  // the claimed or source time stay in separate columns. A cut page is a notice with Load more, never a gap.
  var raw = {view: null, rows: [], page: null, loading: false, failed: false};

  function stamp(iso, beside) {
    var s = new Date(iso).toISOString();
    return (beside && new Date(beside).toISOString().slice(0, 10) !== s.slice(0, 10) ? s.slice(0, 10) + ' ' : '') +
      s.slice(11, 23);
  }

  function claimed(row) {
    if (!row.claimed_time) return el('td', 'muted', t('none'));
    return el('td', 'mono', stamp(row.claimed_time, row.received_at) + ' · ' + row.claimed_time_note);
  }

  function drawRaw() {
    var rows = raw.rows, page = raw.page, view = raw.view;
    document.getElementById('raw-n').textContent = num(rows.length);
    var box = document.getElementById('raw');
    if (!rows.length) {
      box.replaceChildren(el('div', 'empty-box', t('noReports', view.machine.name, clock(view.window.start),
                                                   clock(view.window.received_until))));
    } else {
      var table = el('table'), head = el('tr'), body = el('tbody');
      var robot = view.machine.source_kind === 'sparkplug';
      table.appendChild(el('caption', 'muted', [t('caption', rows.length, clock(view.window.start),
        clock(view.window.received_until))].concat(robot ? [t('robotNote')] : []).join(' · ')));
      ['thReceived', 'thSignal', 'thClaimed', 'thQuality', 'thNote'].forEach(function (h) {
        var th = el('th', null, t(h));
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
        tr.appendChild(row.quality ? el('td', null, row.quality) : el('td', 'muted', t('notReported')));
        var note = el('td');
        if (row.late) note.appendChild(el('span', 'late-tag', t('lateReport')));
        else if (row.received_at === view.selected.at) note.appendChild(el('b', null, t('atCursor')));
        tr.appendChild(note);
        body.appendChild(tr);
      });
      table.appendChild(body);
      box.replaceChildren(table);
    }
    var trunc = document.getElementById('trunc');
    trunc.replaceChildren();
    if (view.late_reports.truncated) { // too many late reports: a notice, never a gap
      var late = el('div', 'trunc', view.late_reports.notice);
      late.setAttribute('role', 'note');
      late.dataset.trunc = 'late';
      trunc.appendChild(late);
    }
    if (page.truncated) {
      var notice = el('div', 'trunc');
      notice.setAttribute('role', 'note');
      notice.dataset.trunc = 'raw';
      var more = el('button', 'btn sm', raw.loading ? t('loading') : raw.failed ? t('loadFailed') : t('loadMore'));
      more.type = 'button';
      if (raw.loading) more.setAttribute('aria-busy', 'true');
      more.addEventListener('click', loadMore);
      notice.append(el('span', null, t('showingNewest', rows.length)), more);
      trunc.appendChild(notice);
    }
  }

  function loadMore() {
    if (raw.loading) return;
    raw.loading = true;
    drawRaw();
    var view = raw.view; // a page asked for a view since replaced (another language) is not added to it
    fetch(raw.page.more, {cache: 'no-store'}).then(function (response) {
      if (!response.ok) throw new Error('Load more failed');
      return response.json();
    }).then(function (page) {
      if (raw.view !== view) return;
      raw.rows = raw.rows.concat(page.reports);
      raw.page = page;
      raw.loading = raw.failed = false;
      drawRaw();
    }).catch(function () {
      if (raw.view !== view) return;
      raw.loading = false;
      raw.failed = true;
      drawRaw();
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
  if (params.get('tab') === 'raw') setTab(true); // a neighbour's Raw reports link opens here
  document.getElementById('tab-tl').addEventListener('click', function () { setTab(false); });
  document.getElementById('tab-raw').addEventListener('click', function () { setTab(true); });
  document.getElementById('tabs').addEventListener('keydown', function (event) {
    if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return;
    var toRaw = document.getElementById('tab-raw').getAttribute('aria-selected') !== 'true';
    setTab(toRaw);
    document.getElementById(toRaw ? 'tab-raw' : 'tab-tl').focus();
  });

  // The server's own words in the header's language (#96). A language switch redraws the page's words at once and
  // asks for the change again in the new language (#104); only the newest ask is drawn.
  var asked = 0;
  function load(again) {
    var mine = ++asked;
    var current = function (then) { return function (value) { return mine === asked ? then(value) : null; }; };
    fetch('/api/investigate?machine=' + encodeURIComponent(MACHINE) + '&at=' + encodeURIComponent(AT) +
          '&lang=' + encodeURIComponent(E.language()), {cache: 'no-store'}).then(current(function (response) {
      if (response.status === 503) return show(standard('unavailable'));
      if (response.status === 400 || response.status === 404) {
        return response.json().then(current(function (body) {
          var title = response.status === 404 ? 'notFound' : 'cannotOpen';
          show(function () { return [t(title), body.error]; });
        }));
      }
      if (!response.ok) return show(standard('unreachable'));
      return response.json().then(current(function (view) {
        if (view.status !== 'ok') return show(standard(view.status));
        render(view, again);
      }));
    })).catch(current(function () { if (!again || !shown.view) show(standard('unreachable')); }));
  }
  E.onLanguage(function () {
    if (shown.view) draw();
    else if (shown.message) show(shown.message);
    load(true);
  });
  load(false);
})();
