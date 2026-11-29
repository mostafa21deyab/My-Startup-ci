// Served Chromium check of the incident explanation (#53), run by tests/test_incident_explanation.py.
// Arguments: a dashboard with one explained fault 104 incident episode on Pusher P1 (air leak), and its id.
const assert = require('node:assert/strict');
const {run} = require('./check-runner.cjs');
const {causal} = require('./page-guard.cjs');
const {safetyMarked} = require('./workspace-page.cjs');
run(async (browser, [base, incident]) => {
  for (const width of [1440, 390]) {
    const page = await browser.newPage({viewport: {width, height: 1000}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(`${base}/?view=incidents&event=${incident}`);
    const panel = page.locator('#incident-explanation');
    await panel.waitFor();

    // The fixed template's four sections, labelled as the template's wording of the evidence pack.
    assert.deepEqual(await panel.locator('h4').allInnerTexts(),
      ['What happened', 'Likely causes · confidence level 90% (setting)', 'Where to fix', 'Incident checklist']);
    const text = await panel.innerText();
    assert.equal(await panel.locator('.shown-path').innerText(), 'Template');
    assert.equal(await panel.getAttribute('data-path'), 'template');
    for (const shown of ['Pusher P1 reported fault code 104.',
                         'fitting P1-F2: behind guard door 2 (Pusher P1).', 'Confidence level configured: 90%; measured on',
                         'From approved SOP fiktiv-p-verschraubung version 1.1', 'An inference from the evidence, not a confirmed cause.'])
      assert(text.includes(shown), shown + ' in ' + text);
    assert.deepEqual(causal(text), [], 'no causal wording in the incident explanation');

    // The checklist: SOP steps verbatim in the manufacturer's language, the two safety steps marked as the approved
    // German wording (English viewer, spec story 33).
    const steps = panel.locator('.sop-steps');
    assert.equal(await steps.getAttribute('lang'), 'de');
    assert.equal(await steps.locator('li').count(), 5);
    assert.equal(await steps.locator('li.safety').count(), 2);
    assert.match(await steps.locator('li.safety').first().innerText(), /⚠\uFE0E? Safety — approved wording \(German\)\s+SICHERHEIT: Zelle am Hauptschalter/);
    // Safety steps stand out without red: bold, a thick neutral edge, the '⚠' label (owner, 2026-11-28).
    await safetyMarked(steps, 'Safety — approved wording (German)', 'an explanation step at ' + width + ' px');

    // Every statement cites evidence; a citation opens the signature-checked original report.
    const items = panel.locator('[data-section] > ul > li');
    const count = await items.count();
    for (let i = 0; i < count; i++) assert(await items.nth(i).locator('.citations button').count() >= 1, 'line ' + i + ' cites');
    await panel.locator('[data-section="what-happened"] li').nth(1).locator('.citations button').first().click();
    const dialog = page.locator('#evidence-dialog');
    await dialog.getByText('"StrokeTime"').first().waitFor();
    assert.equal(await page.locator('#inspection-title').innerText(), 'Verified source evidence');
    await dialog.getByRole('button', {name: 'Close evidence inspection'}).click();

    // The panel fits the page at this width.
    const box = await panel.boundingBox();
    assert(box.x >= 0 && box.x + box.width <= width + 0.5, 'explanation panel inside the page at ' + width + ' px');
    assert.deepEqual(errors, []);
    await page.close();
  }
});
