// Served Chromium check of the EN/DE switch on Live (#95), desktop and 390 px, run by tests/test_live_browser.py.
// Argument: a board whose site default language is German, where the conveyor faulted and the robot stopped.
// The switch changes every UI string the page owns; the server's own texts (state labels, area summaries) follow
// the API's language (#96) and are not checked here.
const assert = require('node:assert/strict');
const {guard} = require('./page-guard.cjs');
const {run} = require('./check-runner.cjs');

// English UI strings Live owns; none of them may stay on the page in German.
const ENGLISH = [/Showing all/, /last heard/, /Reported state/, /Reporting status/, /\bWorkspace\b/, /Times in UTC/,
                 /Read-only/, /Strips:/, /\bfor \d/, /Counts are filters/, /Faulted · solid/, /does not establish why/];
const GERMAN = [/Alle 2 Maschinen angezeigt\./, /zuletzt empfangen 10:00:03/, /Gemeldeter Zustand/, /Meldestatus/,
                /Arbeitsbereich/, /Zeiten in UTC/, /Nur lesen/, /Streifen:/, /seit 3 s/, /Die Zählungen sind Filter/,
                /Störung · voll/, /Es stellt nicht fest, warum\./];

run(async (browser, [board]) => {
  for (const width of [1440, 390]) {
    // A new viewer (a fresh browser context): the site default, German, applies first.
    const context = await browser.newContext({viewport: {width, height: 1000}});
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(board + '/live');
    const de = page.locator('.lang-switch [data-lang="de"]'), en = page.locator('.lang-switch [data-lang="en"]');
    await page.locator('html[lang="de"]').waitFor();
    await page.locator('.tile').nth(1).waitFor();
    const text = () => page.locator('body').innerText();
    const german = async () => {
      assert.equal(await de.getAttribute('aria-pressed'), 'true');
      assert.equal(await en.getAttribute('aria-pressed'), 'false');
      const shown = await text();
      for (const word of GERMAN) assert.match(shown, word);
      for (const word of ENGLISH) assert.doesNotMatch(shown, word);
      assert.match(await page.locator('.tile[data-machine="sim"] .pill').innerText(), /Störung 31/);
      assert.match(await page.locator('.tile[data-machine="robot-sim"] .pill').innerText(), /^Gestoppt$/);
      assert.deepEqual(await page.locator('#counts .card .w').allInnerTexts(),
        ['Störung', 'Gestoppt', 'Läuft', 'Unbekannt', 'Stumm', 'Ruhig', 'Meldet', 'Hört nicht zu']);
      assert.equal(await page.title(), 'Embodiq Live');
      // German number format in UI strings.
      assert.equal(await page.evaluate(() => Embodiq.num(1234.5, 1)), '1.234,5');
    };
    await german();
    await guard(page);

    // The filter's words follow the language too.
    await page.locator('.card[data-f="Faulted"]').click();
    assert.match(await page.locator('#filt').innerText(), /^1 mit „Störung“ von 2 angezeigt\./);
    await page.locator('.card[data-f="Faulted"]').click();

    // English, picked on this device: every UI string switches at once and the choice survives a reload.
    await en.click();
    assert.equal(await page.evaluate(() => document.documentElement.lang), 'en');
    const english = async () => {
      assert.equal(await en.getAttribute('aria-pressed'), 'true');
      const shown = await text();
      assert.match(shown, /Showing all 2 machines\./);
      assert.match(shown, /last heard 10:00:03/);
      assert.match(shown, /Workspace/);
      for (const word of GERMAN) assert.doesNotMatch(shown, word);
      assert.equal(await page.evaluate(() => Embodiq.num(1234.5, 1)), '1,234.5');
    };
    await english();
    await guard(page);
    await page.reload();
    await page.locator('.tile').nth(1).waitFor();
    await page.waitForTimeout(500); // the site default would arrive by now; the kept choice wins
    await english();

    await de.click();
    await german();
    await page.reload();
    await page.locator('.tile').nth(1).waitFor();
    await german();
    assert.deepEqual(errors, []);
    await context.close();
  }
  console.log('live language check passed');
});
