// Shared by the Live board and Investigate: clock, element builder, page messages, and the mark class per state.
// No state rules here; the server owns them (embodiq/live_board.py, embodiq/investigate.py). Loaded after ui.js.
window.Embodiq = Object.assign(window.Embodiq || {}, (function (t) {
  'use strict';
  function clock(iso) { return iso ? new Date(iso).toISOString().slice(11, 19) : '—'; }
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }
  window.Embodiq.words({
    en: {mStarting: 'Embodiq is starting up', mNoData: 'No reports yet', mUnavailable: 'Evidence database unavailable',
         mUnreachable: 'Embodiq is not reachable',
         mStartingText: function (what) { return 'The collector is not listening yet, so ' + what + '. This is not a collection gap.'; },
         mNoDataText: 'Collection is running, but no machine has sent a report. This is not a collection gap.',
         mUnavailableText: function (what, retry) { return 'Embodiq cannot read its evidence database, so ' + what + '. ' + retry; },
         mUnreachableText: function (what, retry) { return 'This page cannot reach Embodiq, so ' + what + '. ' + retry; }},
    de: {mStarting: 'Embodiq startet', mNoData: 'Noch keine Meldungen', mUnavailable: 'Evidenzdatenbank nicht verfügbar',
         mUnreachable: 'Embodiq ist nicht erreichbar',
         mStartingText: function (what) { return 'Der Collector hört noch nicht zu, daher ' + what + '. Das ist keine Erfassungslücke.'; },
         mNoDataText: 'Die Erfassung läuft, aber noch keine Maschine hat gemeldet. Das ist keine Erfassungslücke.',
         mUnavailableText: function (what, retry) { return 'Embodiq kann seine Evidenzdatenbank nicht lesen, daher ' + what + '. ' + retry; },
         mUnreachableText: function (what, retry) { return 'Diese Seite erreicht Embodiq nicht, daher ' + what + '. ' + retry; }}
  });
  // What a page says when it has nothing to draw, in the viewer's language. retry is how that page tries again.
  function messages(what, retry) {
    return {
      starting: [t('mStarting'), t('mStartingText', what)],
      no_data: [t('mNoData'), t('mNoDataText')],
      unavailable: [t('mUnavailable'), t('mUnavailableText', what, retry)],
      unreachable: [t('mUnreachable'), t('mUnreachableText', what, retry)]
    };
  }
  // Mark class per reported state or reporting status. Silent and our outage are gap marks, not states.
  var MARK = {Running: 'run', Stopped: 'stop', Faulted: 'fault', Unknown: 'unknown', Silent: 'silent',
              'Not listening': 'gap'};
  var GAP_MARKS = {silent: true, gap: true};
  return {clock: clock, el: el, messages: messages, MARK: MARK, GAP_MARKS: GAP_MARKS};
})(window.Embodiq.t));
