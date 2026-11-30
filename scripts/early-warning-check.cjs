// Served Chromium check of the early warning (#57) on the Live tile, the overview asset card and the incident
// episode (desktop and 390 px), run by tests/test_early_warning_browser.py. Arguments: a slowing board (strokes
// rising, no fault yet), a faulted board (the same strokes, then fault 104) and the faulted board's incident id.
const assert = require('node:assert/strict');
const {guard} = require('./page-guard.cjs');
const {run} = require('./check-runner.cjs');
// Owner decision Q3: the straight-line estimate is the headline; Chronos beside it, its chance marked not calibrated.
const LABEL = /^Early warning · timeouts in ~\d+(\.\d)? h on the straight-line trend$/;
// The signal-only gate (review S1/S2): the straight line's path chance, Chronos's path-chance bounds.
const DETAIL = /^Straight-line trend over the last 4 h: ~\d+(\.\d)? h, chance of a timeout at any point within 8 h: \d+% \(bootstrapped residuals, not calibrated\) · beside it, for comparison: Chronos median ~\d+(\.\d)? h \(10–90%: .+\), chance of a timeout at any point \(bounds from its quantiles\) within 4 h: [<≥]?\d+(–[<≥]?\d+)?%, within 8 h: [<≥]?\d+(–[<≥]?\d+)?% \(Chronos forecast, not calibrated\)$/;
run(async (browser, [slowing, faulted, incident]) => {
  for (const viewport of [{width: 1440, height: 1000}, {width: 390, height: 844}]) {
    const page = await browser.newPage({viewport});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));

    await page.goto(slowing + '/live');
    const tile = page.locator('.tile[data-machine="pusher-sim"]');
    await tile.locator('.t-warn').waitFor();
    assert.equal(await tile.getAttribute('data-state'), 'Running', 'a warning is not a fault');
    assert.match(await tile.locator('.t-warn').innerText(), LABEL);
    assert.match(await tile.locator('.t-warn-detail').first().innerText(), DETAIL);
    assert.match(await tile.locator('.t-warn').getAttribute('title'), /^Inference: forecast of the stroke times by .*not a reported state$/);
    await guard(page);

    await page.goto(slowing + '/?view=overview');
    const card = page.locator('.asset-warning');
    await card.waitFor();
    assert.match(await card.locator('.early-warning').innerText(), LABEL);
    assert.match(await card.getAttribute('title'), /^Inference: /);
    assert.match(await page.locator('.data-availability').textContent(), /Early warning runs: 1 early warning · straight-line trend and Chronos/);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no horizontal scroll');

    await page.goto(faulted + '/?view=incidents&event=' + encodeURIComponent(incident));
    const section = page.locator('section.early-warning-section');
    await section.waitFor();
    const text = await section.innerText();
    assert.match(text, /Early warning before this incident · /);
    assert.match(text, /straight-line trend · \d+(\.\d)? h ahead · /);
    assert.match(text, /fake forecaster · \d+(\.\d)? h ahead · /);
    assert(text.indexOf('straight-line trend · ') < text.indexOf('fake forecaster · '), 'the straight line first');
    assert.match(text, /Chronos forecast \(comparison\) · timeouts likely .*\(Chronos forecast, not calibrated\)/);
    assert.match(text, /Inference/);
    assert.match(text, /not a reported state/);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no horizontal scroll');

    assert.deepEqual(errors, []);
    await page.close();
  }
  console.log('early warning check passed');
});
