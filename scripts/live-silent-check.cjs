// Served Chromium check of Silent machines and our outage on the Live board (desktop and 390 px), run by
// tests/test_live_browser.py. Argument: a board where both collectors stopped 10:00:03–10:00:09, then the
// robot died at 10:00:12 (Silent) while the conveyor kept reporting.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.EMBODIQ_PLAYWRIGHT_MODULE || 'playwright');
(async () => {
  const [board] = process.argv.slice(2);
  const browser = await chromium.launch({headless: true});
  try {
    for (const viewport of [{width: 1440, height: 1000}, {width: 390, height: 844}]) {
      const page = await browser.newPage({viewport});
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.goto(board + '/live');
      await page.locator('.tile').nth(1).waitFor();

      const bands = page.locator('.outage');
      assert.equal(await bands.count(), 1, 'one not-listening band, not one per machine');
      assert.match(await bands.innerText(), /Embodiq not listening 10:00:03–10:00:09/);

      const robot = page.locator('.tile[data-machine="robot-sim"]');
      assert.equal(await robot.getAttribute('data-reporting'), 'Silent');
      assert.equal(await robot.getAttribute('data-state'), 'Unknown');
      assert.match(await robot.innerText(), /last said Running · stale/);
      const conveyor = page.locator('.tile[data-machine="sim"]');
      assert.equal(await conveyor.getAttribute('data-reporting'), 'Reporting');

      const table = page.locator('#last-heard');
      assert.match(await table.locator('h2').innerText(), /Last heard · 1 Silent machine\b/);
      const rows = table.locator('tbody tr');
      assert.equal(await rows.count(), 1, 'only Silent machines are listed');
      const cells = await rows.first().locator('td').allInnerTexts();
      assert.deepEqual(cells, ['robot-sim', 'Inbound · Line A', '10:00:01', 'Running', 'stale']);
      for (const header of ['Machine', 'Area', 'Last heard', 'Last reported state']) {
        assert.match(await table.locator('thead').innerText(), new RegExp(header));
      }

      const body = await page.locator('body').innerText();
      for (const word of [/caused/i, /because/i, /root cause/i, /→/]) assert.doesNotMatch(body, word);
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
             'no horizontal scroll at ' + viewport.width + ' px');
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log('live silent check passed');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
