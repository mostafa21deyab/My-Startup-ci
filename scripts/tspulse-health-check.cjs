// Served Chromium check of the TSPulse health score beside the band verdict (desktop and 390 px), run by
// tests/test_tspulse_browser.py. Arguments: a calm board (healthy pusher strokes), a slowed board (slow strokes,
// then fault 104), and the slowed board's fault incident id.
const assert = require('node:assert/strict');
const {guard} = require('./page-guard.cjs');
const {run} = require('./check-runner.cjs');
const SCORE = /TSPulse health score \d+(\.\d)? \(healthy runs ≤ 1\) at \d\d:\d\d:\d\d, most unusual (StrokeTime|InletPressure) /;
run(async (browser, [calm, slowed, incident]) => {
  for (const viewport of [{width: 1440, height: 1000}, {width: 390, height: 844}]) {
    const page = await browser.newPage({viewport});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));

    await page.goto(calm + '/live');
    const tile = page.locator('.tile[data-machine="pusher-sim"]');
    await tile.locator('.t-health').waitFor();
    assert.match(await tile.locator('.t-dev').innerText(), /^Within its healthy baseline bands$/);
    const score = tile.locator('.t-health');
    assert.match(await score.innerText(), SCORE);
    assert.match(await score.innerText(), /score 0(\.\d)? /, 'healthy strokes score under 1');
    assert.equal(await score.getAttribute('title'), 'Inference: TSPulse health score · fake scorer');
    await guard(page);

    await page.goto(slowed + '/live');
    await tile.locator('.t-health').waitFor();
    const lines = await tile.locator('.t-dev').allInnerTexts();
    assert(lines.some(line => line.startsWith('Deviation · StrokeTime ')), 'the band verdict: ' + lines);
    assert(lines.some(line => line.startsWith('Deviation · TSPulse health score ')), 'the TSPulse deviation: ' + lines);
    assert.match(await tile.locator('.t-health').innerText(), SCORE);
    await guard(page);

    await page.goto(slowed + '/?view=incidents&event=' + encodeURIComponent(incident));
    const section = page.locator('section.deviations');
    await section.waitFor();
    const text = await section.innerText();
    assert.match(text, /Deviation · StrokeTime \d+(\.\d+)? ms, /);
    assert.match(text, /Deviation · TSPulse health score \d+(\.\d)? \(healthy runs ≤ 1\)/);
    assert.match(text, SCORE);
    assert.match(text, /when this incident opened/);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no horizontal scroll');

    assert.deepEqual(errors, []);
    await page.close();
  }
  console.log('tspulse health check passed');
});
