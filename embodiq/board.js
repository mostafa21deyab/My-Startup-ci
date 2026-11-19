// Shared by the Live board and Investigate: clock, element builder, page messages, and the mark class per state.
// No state rules here; the server owns them (embodiq/live_board.py, embodiq/investigate.py).
window.Embodiq = (function () {
  'use strict';
  function clock(iso) { return iso ? new Date(iso).toISOString().slice(11, 19) : '—'; }
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }
  // What a page says when it has nothing to draw. retry is how that page tries again.
  function messages(what, retry) {
    return {
      starting: ['Embodiq is starting up', 'The collector is not listening yet, so ' + what + '. This is not a collection gap.'],
      no_data: ['No reports yet', 'Collection is running, but no machine has sent a report. This is not a collection gap.'],
      unavailable: ['Evidence database unavailable', 'Embodiq cannot read its evidence database, so ' + what + '. ' + retry],
      unreachable: ['Embodiq is not reachable', 'This page cannot reach Embodiq, so ' + what + '. ' + retry]
    };
  }
  // Mark class per reported state or reporting status. Silent and our outage are gap marks, not states.
  var MARK = {Running: 'run', Stopped: 'stop', Faulted: 'fault', Unknown: 'unknown', Silent: 'silent',
              'Not listening': 'gap'};
  var GAP_MARKS = {silent: true, gap: true};
  return {clock: clock, el: el, messages: messages, MARK: MARK, GAP_MARKS: GAP_MARKS};
})();
