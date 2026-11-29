// Served Chromium check of Investigate's close-in-time panel and ±5 s zoom (desktop and 390 px), run by
// tests/test_investigate_close_browser.py. Argument: a board where the robot faulted 17 at 10:00:30, the conveyor
// faulted 31 at 10:00:31, cleared at 10:00:34.5 and stopped at 10:00:37; then a board where the conveyor faulted
// with the robot (0.0 s), cleared at +0.1 s, faulted again at +0.2 s and cleared at +0.3 s. Now is 10:00:40.
const assert = require('node:assert/strict');
const {guard} = require('./page-guard.cjs');
const {run} = require('./check-runner.cjs');
run(async (browser, [board, near]) => {
  const open = (machine, at) => board + '/investigate?machine=' + machine + '&at=' + encodeURIComponent(at) + '&f=Faulted';
  const noCause = async page => {
    await guard(page);
    const close = await page.locator('#close').innerText() + await page.locator('#zoom').textContent();
    assert.doesNotMatch(close, /\bbefore\b|\bafter\b|\bthen\b|\bled to\b/i);
  };
  for (const viewport of [{width: 1440, height: 1000}, {width: 390, height: 844}]) {
    const page = await browser.newPage({viewport});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(open('robot-sim', '2026-11-05T10:00:30+00:00'));
    await page.locator('#close li').first().waitFor();

    assert.match(await page.locator('#c-h').innerText(), /Close in time · ±5 s/);
    assert.equal(await page.locator('#c-n').innerText(), '1 other machine');
    const items = page.locator('#close li');
    assert.equal(await items.count(), 2);
    const first = await items.nth(0).innerText();
    assert.match(first, /sim/);
    assert.match(first, /Faulted 31 · still reports running/);
    assert.match(first, /\+1\.0 s by arrival · robot time unverified/);
    // The caveat is the server's words, not the page's.
    const caveat = await page.evaluate(async () => {
      const response = await fetch('/api/investigate' + location.search.replace(/&f=[^&]*/, ''));
      return (await response.json()).close_in_time.caveat;
    });
    assert.equal(caveat, 'Close in time; cause not established.');
    assert(first.includes(caveat), 'caveat on each neighbour: ' + first);
    assert.match(await items.nth(1).innerText(), /\+4\.5 s by arrival/);

    // The zoom strip: the selected machine and the listed one, the cursor and signed offset marks.
    assert.match(await page.locator('#zm-win').innerText(), /10:00:25–10:00:35 · by arrival/);
    assert.equal(await page.locator('#zoom [data-zoom-machine]').count(), 2);
    assert.equal(await page.locator('#zoom .cursor-s').count(), 1);
    const zoomText = await page.locator('#zoom svg').textContent();
    assert.match(zoomText, /\+1\.0 s/);
    assert.match(zoomText, /0 s · cursor/);
    const fault = page.locator('#zoom [data-zoom-machine="sim"] .f-fault');
    const box = await fault.boundingBox();
    assert(box && box.width >= 4, 'fault mark visible in zoom: ' + JSON.stringify(box));
    await noCause(page);

    // Put the cursor on the neighbour: the offset is signed from the new selection, and the filter is kept.
    // Each neighbour links to its own raw reports, the filter kept, at a 44 px target.
    const raw = items.nth(0).getByRole('link', { name: 'Raw reports of sim' });
    const rawUrl = new URL(await raw.getAttribute('href'), page.url());
    assert.equal(rawUrl.searchParams.get('machine'), 'sim');
    assert.equal(rawUrl.searchParams.get('tab'), 'raw');
    assert.equal(rawUrl.searchParams.get('f'), 'Faulted');
    const rawBox = await raw.boundingBox();
    assert(rawBox && rawBox.height >= 44, 'raw link target: ' + JSON.stringify(rawBox));

    await items.nth(0).getByRole('link', { name: 'Put cursor on sim' }).click();
    await page.waitForURL(/machine=sim/);
    const url = new URL(page.url());
    assert.equal(url.searchParams.get('at'), '2026-11-05T10:00:31+00:00');
    assert.equal(url.searchParams.get('f'), 'Faulted');
    await page.locator('#close li').first().waitFor();
    assert.equal(await page.locator('#close li').count(), 1);
    assert.match(await page.locator('#close li').innerText(), /robot-sim[\s\S]*−1\.0 s by arrival · robot time unverified/);
    await noCause(page);

    // No other machine changed: say so plainly.
    await page.goto(open('sim', '2026-11-05T10:00:37+00:00'));
    await page.locator('#close .none').waitFor();
    assert.match(await page.locator('#close .none').innerText(), /No other machine changed within ±5 s of 10:00:37/);
    assert.equal(await page.locator('#c-n').innerText(), '0 other machines');
    assert.equal(await page.locator('#zoom [data-zoom-machine]').count(), 1);
    await noCause(page);

    // Changes 0.0 to 0.3 s from the cursor: offset labels stay beside the cursor line, never across it, and never
    // over each other (the guard checks every label pair in the strip).
    await page.goto(near + '/investigate?machine=robot-sim&at=' + encodeURIComponent('2026-11-05T10:00:30+00:00'));
    await page.locator('#close li').nth(3).waitFor();
    assert.deepEqual(await page.locator('#zoom .offl').allTextContents(), ['0.0 s', '+0.1 s', '+0.2 s', '+0.3 s']);
    await guard(page);
    assert.deepEqual(errors, []);
    await page.close();
  }
  console.log('investigate close-in-time check passed');
});
