// The scorecard page's own words in English and German (#102), for ui.js's EN/DE switch. The page is written by the
// server (embodiq/scorecard.py), which carries this script inline; section titles, measures and columns are the
// card's own labels and follow the server's language (#96).
(function (E) {
  'use strict';
  E.words({
    en: {scorecard: 'Scorecard', faultScenario: 'Fault scenario', seed: 'Seed', machineTime: 'Machine time',
         runTime: 'Run time', ended: 'Ended', tracks: 'Tracks', measuredOnly: 'Measured values only.',
         simulatedCell: 'Simulated packaging cell',
         notEvidence: 'experimental input, not evidence about a real machine.', none: 'None in this run'},
    de: {scorecard: 'Auswertung', faultScenario: 'Fehlerszenario', seed: 'Seed', machineTime: 'Maschinenzeit',
         runTime: 'Laufzeit', ended: 'Beendet', tracks: 'Datensätze', measuredOnly: 'Nur gemessene Werte.',
         simulatedCell: 'Simulierte Verpackungszelle',
         notEvidence: 'experimentelle Eingabe, kein Nachweis über eine reale Maschine.', none: 'Keine in diesem Lauf'}
  });
  // The card's labels are the server's, in the language the page was asked in (#104): when the header's language
  // is another, the page is asked again in it (?lang=). A standalone file says no language and stays as it is.
  var asked = document.documentElement.dataset.cardLanguage;
  function follow(code) {
    if (!asked || code === asked) return;
    var url = new URL(location.href);
    url.searchParams.set('lang', code);
    location.replace(url.toString());
  }
  E.onLanguage(follow);
  // The page is a finished run's record: nothing to update, so the header's "Loading…" goes.
  document.addEventListener('DOMContentLoaded', function () {
    var updated = document.getElementById('updated');
    if (updated) updated.textContent = '';
    var kept = E.keptLanguage();
    if (kept) follow(kept); // picked on this device earlier; otherwise the site's default arrives as a switch
  });
})(window.Embodiq);
