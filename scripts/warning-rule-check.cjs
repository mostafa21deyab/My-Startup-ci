// Served Chromium check of the warning-time likely cause named by the nearest-match rule (#85, owner 2026-11-28),
// run by tests/test_warning_causes.py. Arguments: a dashboard with one open warning on Pusher P1 whose warning-time
// model is off (its rule names guide friction; rule top pick 76 %, share listed 94 %, N = 100), and that warning
// episode's id. The Live tile and the episode name the rule's pick as an inference, the simple rule, with its numbers.
const assert = require('node:assert/strict');
const {run} = require('./check-runner.cjs');
run(async (browser, [base, episode]) => {
  for (const width of [1440, 390]) {
    const page = await browser.newPage({viewport: {width, height: 1000}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(`${base}/live`);
    const tile = page.locator('.tile[data-machine="pusher-sim"][data-warning]');
    await tile.waitFor();
    // The callout's short line names the pick (#98); its full text says who named it, with the rule's numbers.
    assert.equal(await tile.locator('.t-warn-detail').innerText(), 'Likely: guide friction');
    const more = tile.locator('[data-role="warn-more"]');
    await more.click();
    const cause = tile.locator('.c-full p', {hasText: 'Likely causes'});
    const said = await cause.innerText();
    assert.match(said, /^Likely causes \(inference, nearest-match rule, the simple rule, not a confirmed cause\): Pusher P1 · guide friction/);
    assert.match(said, /top pick 76%/);
    assert.match(said, /share listed 94%/);
    assert.match(said, /100 held-out/);
    assert.match(await tile.locator('.c-full p').last().innerText(), /^Inference: /);
    assert.match(await more.getAttribute('title'), /nearest-match rule, the simple rule/);

    await page.goto(`${base}/?view=warnings&event=${episode}`);
    const section = page.locator('#detail .likely-causes.warning-time');
    await section.waitFor();
    assert.equal(await section.locator('h3').innerText(),
      'Warning-time likely causes · inference · nearest-match rule (the simple rule)');
    assert.match(await section.locator('.section-label').innerText(), /Inference/);
    assert.match(await section.locator('.measured-confidence').innerText(), /top pick 76%.*share listed 94%/);
    assert.deepEqual(await section.locator('li p').allInnerTexts(), ['Pusher P1 · guide friction']);
    assert.match(await section.locator('.warning-time-note').innerText(), /while the warning-time model is off.*p < 0\.05/);
    assert.equal(await page.locator('#detail .likely-causes-off').count(), 0);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no horizontal scroll');
    assert.deepEqual(errors, []);
    await page.close();
  }
  console.log('warning rule check passed');
});
