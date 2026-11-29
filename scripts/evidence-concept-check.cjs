// Served Chromium check of the /evidence page in the concept design (#102), run by
// tests/test_scorecard_evidence_browser.py. Argument: a dashboard where the conveyor ran, reported fault code 31 and
// stopped, and the robot reported a fault close in time. The page's own words switch between English and German,
// static and drawn by its script alike; texts the server writes (state labels, summaries) follow #96.
const assert = require('node:assert/strict');
const {run} = require('./check-runner.cjs');
const {red, grey, amber} = require('./colours.cjs');
const {open, header, themes, local, fits} = require('./concept-page.cjs');

// Page-owned words, each on a part of the page that is shown at once (static, live assessment, timeline, cards).
const ENGLISH = ['Conveyor investigation', 'Timeline and missing coverage', 'Refresh evidence', 'Latest recorded window',
                 'Window start', 'Conveyor and robot · one timeline', 'Last reports in the selected window',
                 'Inspect source observations', 'Recorded evidence', 'Source time: not provided', 'Received 2026-',
                 'Collection: ', 'Missing coverage · Machine state unknown', 'Fault code'];
const GERMAN = ['Untersuchung Förderband', 'Zeitachse und fehlende Abdeckung', 'Belege aktualisieren',
                'Letztes aufgezeichnetes Fenster', 'Fensterbeginn', 'Förderband und Roboter · eine Zeitachse',
                'Letzte Meldungen im gewählten Fenster', 'Quellbeobachtungen prüfen', 'Aufgezeichnete Belege',
                'Quellzeit: nicht angegeben', 'Empfangen 2026-', 'Erfassung: ',
                'Fehlende Abdeckung · Maschinenzustand unbekannt', 'Fehlercode'];
// English words that must be gone in German (some English words are also German: Signal, Detail).
const GONE = [/Timeline and missing coverage/, /Refresh evidence/, /Source time:/, /\bReceived 2026-/, /Collection: /,
              /Inspect source observations/, /Last reports in the selected window/, /\bInspect\b/];

run(async (browser, [base]) => {
  for (const viewport of [{width: 1440, height: 1000}, {width: 390, height: 844}]) {
    const {context, page, errors, requests} = await open(browser, base + '/evidence', viewport);
    const ready = async () => {
      await page.locator('#combined-timeline li').nth(4).waitFor();
      await page.locator('#cards .card').first().waitFor();
    };
    await ready();
    await header(page);
    await themes(page, 'main .panel', ready);

    // The same content as before: timeline, combined timeline with its five rows, cards, the closed panels.
    assert(await page.locator('.timeline').count() >= 1, 'a source timeline');
    assert.equal(await page.locator('#combined-timeline li').count(), 5);
    for (const id of ['#raw-evidence', '#robot-evidence', '#robot-coverage-panel', '#outgoing-panel'])
      assert.equal(await page.locator(id).count(), 1, id);

    // The colour rule: a reported fault is red, an ordinary report is not tinted; nothing else on the page is amber
    // (amber is the early warning's only) and no report is drawn in the model's blue.
    for (const theme of ['dark', 'light']) {
      await page.evaluate(t => { document.documentElement.dataset.theme = t; }, theme);
      const dots = await page.locator('.timeline circle').evaluateAll(nodes => nodes.map(n => ({
        fault: n.classList.contains('fault'), fill: getComputedStyle(n).fill})));
      assert(dots.some(d => d.fault), 'the fault code 31 report is marked a fault');
      for (const d of dots) assert(d.fault ? red(d.fill) : grey(d.fill), theme + ' dot ' + JSON.stringify(d));
      const tinted = await page.evaluate(() => [...document.querySelectorAll('main *')].flatMap(n => {
        const s = getComputedStyle(n);
        return [s.color, s.backgroundColor, s.borderLeftColor].filter(c => c !== 'rgba(0, 0, 0, 0)')
          .map(c => ({c, n: n.tagName + '.' + n.className}));
      }));
      const warm = tinted.filter(x => amber(x.c));
      assert.deepEqual(warm, [], theme + ': no amber on /evidence');
    }
    await page.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });

    const text = () => page.locator('main').innerText();
    const words = async (expected, gone) => {
      const shown = await text();
      for (const word of expected) assert(shown.includes(word), 'shows "' + word + '"');
      for (const word of gone || []) assert.doesNotMatch(shown, word);
    };
    await words(ENGLISH);
    await page.locator('.lang-switch [data-lang="de"]').click();
    assert.equal(await page.evaluate(() => document.documentElement.lang), 'de');
    await words(GERMAN, GONE);
    assert.equal(await page.locator('#combined-timeline li').first().getByRole('button', {name: /prüfen$/}).count(), 1);
    await page.reload();
    await ready();
    await words(GERMAN, GONE); // kept on this device
    await page.locator('.lang-switch [data-lang="en"]').click();
    await words(ENGLISH);

    // Errors are neutral (owner, 2026-11-28): an icon and the word "Error" before the message, never red. A source
    // observation the server does not have is a real 404 from the server.
    for (const [lang, word, message] of [['en', 'Error', 'Source observation unavailable'],
                                         ['de', 'Fehler', 'Quellbeobachtung nicht verfügbar']]) {
      await page.locator(`.lang-switch [data-lang="${lang}"]`).click();
      await page.evaluate(() => inspect(987654321));
      const failed = page.locator('#inspection-data .error-line');
      await failed.locator('.error-word', {hasText: word}).waitFor();
      assert.equal(await failed.locator('.error-mark').innerText(), '✕');
      assert.match(await failed.innerText(), new RegExp(word + '\\s*' + message + '$'));
      for (const theme of ['dark', 'light']) {
        await page.evaluate(t => { document.documentElement.dataset.theme = t; }, theme);
        const colours = await failed.evaluate(n => [n, ...n.querySelectorAll('*')].flatMap(x => {
          const s = getComputedStyle(x);
          return [s.color, s.borderLeftColor, s.backgroundColor];
        }));
        assert.deepEqual(colours.filter(c => red(c)), [], lang + ' ' + theme + ': the error is not red');
      }
      await page.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
    }
    await page.locator('.lang-switch [data-lang="en"]').click();
    assert.equal(await page.locator('.error:not(.error-line)').count(), 0, 'no red error style left');

    await fits(page);
    local(base, requests);
    assert.deepEqual(errors, []);
    await context.close();
  }
  console.log('evidence concept check passed');
});
