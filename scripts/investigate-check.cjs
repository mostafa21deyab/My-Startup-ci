// Served Chromium check of Investigate opened from the Live board (desktop and 390 px), run by
// tests/test_investigate_browser.py. Argument: a board where both collectors stopped 10:00:03–10:00:09, the conveyor
// then faulted 31 for 1 s (10:00:10–10:00:11) and stopped, and the robot died at 10:00:12 (Silent). Now is 10:00:13.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.EMBODIQ_PLAYWRIGHT_MODULE || 'playwright');
(async () => {
  const [board] = process.argv.slice(2);
  const browser = await chromium.launch({headless: true});
  const noCause = async page => {
    const body = await page.locator('body').innerText();
    for (const word of [/caused/i, /because/i, /root cause/i, /→/]) assert.doesNotMatch(body, word);
  };
  try {
    for (const viewport of [{width: 1440, height: 1000}, {width: 390, height: 844}]) {
      const page = await browser.newPage({viewport});
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.goto(board + '/live');
      await page.locator('.tile').nth(1).waitFor();

      // Filter the board, then click the 1-second fault mark on the conveyor's strip.
      await page.locator('.card[data-f="Stopped"]').click();
      const mark = page.locator('.tile[data-machine="sim"] .strip .seg[data-state="Faulted"]');
      await mark.click();
      await page.waitForURL(/\/investigate\?/);
      const url = new URL(page.url());
      assert.equal(url.searchParams.get('machine'), 'sim');
      assert.equal(url.searchParams.get('at'), '2026-11-05T10:00:10+00:00');
      assert.equal(url.searchParams.get('f'), 'Stopped');

      const view = async () => {
        const cursor = page.locator('#tl .cursor');
        await page.locator('#tl [data-cursor]').waitFor();

        assert.equal(await page.locator('#tl [data-cursor]').getAttribute('data-cursor'), '2026-11-05T10:00:10+00:00');
        const box = await cursor.boundingBox();
        assert(box && box.height > 20, 'cursor line visible: ' + JSON.stringify(box));
        assert.match(await page.locator('#d-h').innerText(), /sim/);
        assert.match(await page.locator('#d-change').innerText(), /Faulted 31 · still reports running at 10:00:10/);
        assert.match(await page.locator('#tl-win').innerText(), /09:50:10–10:10:10/);
        const svgText = await page.locator('#tl svg').textContent();
        assert.match(svgText, /reported state/);
        assert.match(svgText, /fault code/);
        assert.match(svgText, /10:00:10/);
        assert.match(svgText, /Embodiq not listening 10:00:03–10:00:09/);
        // Our outage stays hatched on every lane: one fine cross-hatch per lane, no outline, never filled.
        const lanes = await page.locator('#tl [data-lane]').count();
        assert.equal(lanes, 2);
        const gaps = page.locator('#tl [data-lane] .f-gap');
        assert.equal(await gaps.count(), lanes);
        for (const fill of await gaps.evaluateAll(nodes => nodes.map(n => getComputedStyle(n).fill)))
          assert.match(fill, /url\(/, 'gap is a hatch pattern');
        assert.match(await page.locator('#tl-sr').textContent(), /cross-hatched on every lane/);
        await noCause(page);
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
               'no horizontal scroll at ' + viewport.width + ' px');
      };
      await view();

      // The URL is shareable: a fresh page on it shows the same change.
      const shared = await browser.newPage({viewport});
      shared.on('pageerror', error => errors.push(error.message));
      await shared.goto(url.href);
      await shared.locator('#tl [data-cursor]').waitFor();
      assert.equal(await shared.locator('#tl [data-cursor]').getAttribute('data-cursor'), '2026-11-05T10:00:10+00:00');
      await shared.close();

      // Back to the board keeps the filter.
      await page.locator('#back').click();
      await page.waitForURL(/\/live\?f=Stopped$/);
      await page.locator('.tile').nth(1).waitFor();
      assert.equal(await page.locator('.card[data-f="Stopped"]').getAttribute('aria-pressed'), 'true');
      assert.match(await page.locator('#filt').innerText(), /Showing 1 Stopped of 2/);

      // A tile opens on the change that started its current state: the robot's Silent period at 10:00:12.
      await page.locator('.tile[data-machine="robot-sim"] .t-open').click();
      await page.waitForURL(/machine=robot-sim/);
      await page.locator('#tl [data-cursor]').waitFor();
      assert.equal(await page.locator('#tl [data-cursor]').getAttribute('data-cursor'), '2026-11-05T10:00:12+00:00');
      assert.match(await page.locator('#d-change').innerText(), /Silent at 10:00:12/);
      assert.equal(await page.locator('#tl [data-lane="reported_state"] .f-silent').count(), 1);
      await noCause(page);
      assert.deepEqual(errors, []);
      await page.close();
    }

    // A change that is not in the evidence says so plainly.
    const page = await browser.newPage();
    await page.goto(board + '/investigate?machine=sim&at=' + encodeURIComponent('2026-11-05T10:00:04+00:00'));
    await page.locator('#inv-status h2').waitFor();
    assert.match(await page.locator('#inv-status').innerText(), /No change of sim at 2026-11-05T10:00:04\+00:00/);
    assert.equal(await page.locator('#tl svg').count(), 0);
    await page.close();
    console.log('investigate check passed');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
