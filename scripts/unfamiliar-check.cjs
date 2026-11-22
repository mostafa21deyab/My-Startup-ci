// Served Chromium check of the likely-causes section in the incident workspace (desktop and 390 px), run by
// tests/test_likely_causes.py. Arguments: a board whose never-trained timeout has an approved generic first-checks
// SOP, and its incident id; the same with the SOP withdrawn; a board with a known-cause timeout (the air leak).
const assert = require('node:assert/strict');
const {run} = require('./check-runner.cjs');
const MEASURED = /Measured \d+(\.\d)?% on \d+ held-out generated incidents \(95% CI \d+–\d+%\)/;
run(async (browser, [approved, first, withdrawn, second, known, third]) => {
  const open = (url, id) => url + '/?view=incidents&event=' + encodeURIComponent(id);
  for (const viewport of [{width: 1440, height: 1000}, {width: 390, height: 844}]) {
    const page = await browser.newPage({viewport});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));

    await page.goto(open(approved, first));
    const section = page.locator('section.likely-causes');
    await section.waitFor();
    let text = await section.innerText();
    assert.match(text, /^Unfamiliar pattern/);
    assert.match(text, /The evidence fits no known cause/);
    assert.match(text, /outlier p-value [0-9.]+, not a probability/);
    assert.match(text, /Generic first checks · FIKTIV: Erstprüfung nach Störung an einer Pneumatikstation/);
    assert.match(text, /Approved SOP fiktiv-erstpruefung v1\.0/);
    assert.match(text, /SICHERHEIT: Zelle am Hauptschalter stillsetzen/);
    assert.doesNotMatch(text, /Likely causes · confidence level/, 'no known cause is listed');
    assert.equal(await section.locator('.first-checks li').count(), 6);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no horizontal scroll');

    await page.goto(open(withdrawn, second));
    await section.waitFor();
    text = await section.innerText();
    assert.match(text, /^Unfamiliar pattern/);
    assert.match(text, /No approved generic first-checks SOP applies here/);
    assert.equal(await section.locator('.first-checks').count(), 0, 'a withdrawn SOP is never shown');

    await page.goto(open(known, third));
    await section.waitFor();
    text = await section.innerText();
    assert.match(text, /Likely causes · confidence level 90% \(setting\)/);
    assert.match(await section.locator('.measured-confidence').innerText(), MEASURED);
    assert.match(text, /Pusher P1 · fitting leak/);
    assert.doesNotMatch(text, /Unfamiliar pattern/);
    // The per-cause p-value is glossed: a conformal p-value, not the chance that this is the cause.
    assert.match(text, /conformal p-value [0-9.]+ \(not the chance this is the cause\)/);

    assert.deepEqual(errors, []);
    await page.close();
  }
  console.log('unfamiliar pattern check passed');
});
