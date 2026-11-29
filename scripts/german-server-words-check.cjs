// Served Chromium check that /evidence, the scorecard and Investigate switch the server's own words between English
// and German with the header's EN/DE switch, without a manual reload (#104). Run by
// tests/test_german_remainder_browser.py. Arguments: three dashboards whose site language is English:
//   1. /evidence over a conveyor that ran and reported fault code 31, and a robot that reported;
//   2. a scorecard of an ended air-leak run, one injected fault detected and one missed;
//   3. Investigate over a robot that faulted 17 at 10:00:30 and a conveyor that faulted 31 at 10:00:31.
// /evidence and Investigate ask the server again in place (the page is not reloaded); the scorecard is written by the
// server, so the page asks for itself again with ?lang= (the viewer does nothing more than press the switch).
const assert = require('node:assert/strict');
const {run} = require('./check-runner.cjs');

async function open(browser, url) {
  const context = await browser.newContext({viewport: {width: 1440, height: 1000}});
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(url);
  return {context, page, errors};
}

// Marks the document, so a later check can tell the page was not reloaded.
const mark = page => page.evaluate(() => { window.__sameDocument = true; });
const same = async page => assert.equal(await page.evaluate(() => window.__sameDocument === true), true,
                                        'the page was not reloaded');
const switchTo = (page, code) => page.locator('.lang-switch [data-lang="' + code + '"]').click();

run(async (browser, [evidence, scorecard, investigate]) => {
  // /evidence: the combined timeline's source labels and order note, the rule-free recorded view.
  {
    const {context, page, errors} = await open(browser, evidence + '/evidence');
    const labels = () => page.locator('#combined-timeline .source-label').allInnerTexts();
    await page.locator('#combined-timeline li').nth(4).waitFor();
    assert(new Set(await labels()).has('Conveyor · OPC UA'), 'English source labels first');
    await mark(page);
    await switchTo(page, 'de');
    await page.waitForFunction(() => [...document.querySelectorAll('#combined-timeline .source-label')]
      .some(n => n.textContent === 'Förderband · OPC UA'));
    const german = new Set(await labels());
    assert.deepEqual([...german].sort(), ['Förderband · OPC UA', 'Roboter · Sparkplug B über MQTT']);
    await same(page);
    await switchTo(page, 'en');
    await page.waitForFunction(() => [...document.querySelectorAll('#combined-timeline .source-label')]
      .some(n => n.textContent === 'Conveyor · OPC UA'));
    await same(page);
    assert.deepEqual(errors, []);
    await context.close();
  }

  // The scorecard: its section titles, notes and row words are the card's; the page asks again in the language.
  {
    const {context, page, errors} = await open(browser, scorecard + '/scorecard');
    const title = () => page.locator('h2#incident-episodes').innerText();
    assert.equal(await title(), 'Injected faults vs incident episodes');
    await switchTo(page, 'de');
    await page.waitForURL(/[?&]lang=de\b/);
    await page.locator('h2#incident-episodes').waitFor();
    assert.equal(await title(), 'Eingespeiste Fehler gegenüber Störungsepisoden');
    const section = await page.locator('section[aria-labelledby="incident-episodes"]').innerText();
    assert.match(section, /Erkannt/);
    assert.match(section, /Maschinenstunden bei einer Störungsepisode werden aus ihrer Empfangszeit/);
    assert.equal(await page.locator('main h1').innerText(), 'Auswertung');
    // Kept on this device: the page asked without ?lang= comes in German too.
    await page.goto(scorecard + '/scorecard');
    await page.waitForURL(/[?&]lang=de\b/);
    assert.equal(await title(), 'Eingespeiste Fehler gegenüber Störungsepisoden');
    await switchTo(page, 'en');
    await page.waitForURL(/[?&]lang=en\b/);
    assert.equal(await title(), 'Injected faults vs incident episodes');
    assert.deepEqual(errors, []);
    await context.close();
  }

  // Investigate: the change's labels, the close-in-time note and the raw reports' claimed-time notes.
  {
    const at = encodeURIComponent('2026-11-05T10:00:30+00:00');
    const {context, page, errors} = await open(browser, investigate + '/investigate?machine=robot-sim&at=' + at);
    await page.locator('#close li').first().waitFor();
    const close = () => page.locator('#close').innerText();
    const raw = () => page.locator('#raw').evaluate(n => n.textContent);
    assert.match(await close(), /Close in time; cause not established\./);
    assert.match(await raw(), /unverified publisher-asserted/);
    await mark(page);
    await switchTo(page, 'de');
    await page.waitForFunction(() => /Zeitlich nah; Ursache nicht belegt\./.test(
      document.getElementById('close').textContent));
    assert.match(await close(), /Störung 31 · meldet noch Lauf/);
    assert.doesNotMatch(await close(), /cause not established|still reports running/);
    assert.match(await raw(), /ungeprüft, vom Sender behauptet/);
    assert.doesNotMatch(await raw(), /unverified publisher-asserted/);
    await same(page);
    await switchTo(page, 'en');
    await page.waitForFunction(() => /Close in time; cause not established\./.test(
      document.getElementById('close').textContent));
    await same(page);
    assert.deepEqual(errors, []);
    await context.close();
  }
  console.log('german server words check passed');
});
