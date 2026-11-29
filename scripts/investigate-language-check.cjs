// Served Chromium check of the EN/DE switch on Investigate (#99), desktop and 390 px, run by
// tests/test_investigate_browser.py. Argument: a board whose site default language is German, where the robot
// faulted 17 at 10:00:30 and the conveyor faulted 31 at 10:00:31 (+1.0 s), cleared at 10:00:34.5. Now is 10:00:40.
// The switch changes every UI string the page owns; the server's own texts (state labels, offsets with their
// "by arrival", notes, caveat) follow the API's language (#96) and are not checked here.
const assert = require('node:assert/strict');
const {guard} = require('./page-guard.cjs');
const {run} = require('./check-runner.cjs');

// UI strings Investigate owns, in the page text (SVG labels, titles and the hidden raw-reports table included).
const ENGLISH = [/Back to board/, /\bTimeline\b/, /Raw reports/, /around the cursor/, /Close in time · ±5 s/,
                 /other machine/, /Put cursor on/, /Times in UTC/, /\bInvestigate\b/, /reported state/, /fault code/,
                 /Received \(Embodiq\)/, /Signal = value/, /does not establish why/, /\bas of\b/, /Silent \(machine\)/,
                 /Late report · time not verified/, /\bSource\b/, /\bWindow\b/];
const GERMAN = [/Zurück zur Übersicht/, /Zeitachse · ±10 min/, /Rohmeldungen \(2\)/, /±5 s um den Cursor/,
                /Zeitlich nah · ±5 s/, /1 andere Maschine/, /Cursor auf sim setzen/, /Zeiten in UTC/, /Untersuchen/,
                /gemeldeter Zustand/, /Störcode/, /Empfangen \(Embodiq\)/, /Signal = Wert/,
                /Embodiq stellt nicht fest, warum/, /Stand 10:00:40/, /Stumm \(Maschine\)/,
                /Verspätete Meldung · Zeit nicht geprüft/, /Quelle/, /Fenster/];

run(async (browser, [board]) => {
  const at = '2026-11-05T10:00:30+00:00';
  for (const width of [1440, 390]) {
    // A new viewer (a fresh browser context): the site default, German, applies first.
    const context = await browser.newContext({viewport: {width, height: 1000}});
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(board + '/investigate?machine=robot-sim&at=' + encodeURIComponent(at) + '&f=Faulted');
    await page.locator('html[lang="de"]').waitFor();
    await page.locator('#close li').first().waitFor();
    const de = page.locator('.lang-switch [data-lang="de"]'), en = page.locator('.lang-switch [data-lang="en"]');
    const text = () => page.evaluate(() => document.body.textContent + '\n' +
      [...document.querySelectorAll('[aria-label]')].map(n => n.getAttribute('aria-label')).join('\n'));
    const offsets = async () => [await page.locator('#close li .off').first().innerText(),
                                 ...await page.locator('#zoom .offl').allTextContents()];
    const german = async () => {
      assert.equal(await de.getAttribute('aria-pressed'), 'true');
      const shown = await text();
      for (const word of GERMAN) assert.match(shown, word);
      for (const word of ENGLISH) assert.doesNotMatch(shown, word);
      assert.equal(await page.locator('header .nav a[aria-current="page"]').innerText(), 'Untersuchen');
      assert.equal(await page.title(), 'robot-sim · Untersuchen · Embodiq');
      // German number format in UI strings: the signed offsets.
      assert.deepEqual(await offsets(), ['+1,0 s', '+1,0 s', '+4,5 s']);
      assert.equal(await page.getByRole('link', {name: 'Rohmeldungen von sim'}).count(), 2);
    };
    await german();
    await guard(page);

    // English, picked on this device: every UI string switches at once and the choice survives a reload.
    await en.click();
    const english = async () => {
      assert.equal(await en.getAttribute('aria-pressed'), 'true');
      const shown = await text();
      for (const word of [/Back to board/, /Close in time · ±5 s/, /1 other machine/, /Put cursor on sim/,
                          /Received \(Embodiq\)/, /as of 10:00:40/]) assert.match(shown, word);
      for (const word of GERMAN) assert.doesNotMatch(shown, word);
      assert.equal(await page.title(), 'robot-sim · Investigate · Embodiq');
      assert.deepEqual(await offsets(), ['+1.0 s', '+1.0 s', '+4.5 s']);
    };
    await english();
    await guard(page);
    await page.reload();
    await page.locator('#close li').first().waitFor();
    await page.waitForTimeout(500); // the site default would arrive by now; the kept choice wins
    await english();

    // The choice is shared with Live, and the Live link keeps the board filter.
    const live = page.locator('header .nav a', {hasText: 'Live'});
    assert.equal(await live.getAttribute('href'), '/live?f=Faulted');
    await live.click();
    await page.locator('.tile').nth(1).waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.lang), 'en');
    assert.equal(await page.locator('.card[data-f="Faulted"]').getAttribute('aria-pressed'), 'true');

    // A message for a change that is not there, in German after switching back.
    await page.goto(board + '/investigate?machine=sim&at=' + encodeURIComponent('2026-11-05T10:00:04+00:00'));
    await page.locator('#inv-status h2').waitFor();
    assert.equal(await page.locator('#inv-status h2').innerText(), 'Change not found');
    await de.click();
    assert.equal(await page.locator('#inv-status h2').innerText(), 'Änderung nicht gefunden');
    await guard(page);
    assert.deepEqual(errors, []);
    await context.close();
  }
  console.log('investigate language check passed');
});
