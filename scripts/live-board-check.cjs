// Served Chromium check of the Live board tiles (desktop and 390 px), run by tests/test_live_browser.py.
// Arguments: a board with both demo machines, then boards that are starting up, have no data, and whose
// evidence database is unavailable.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.EMBODIQ_PLAYWRIGHT_MODULE || 'playwright');
(async () => {
  const [board, starting, noData, unavailable] = process.argv.slice(2);
  const browser = await chromium.launch({headless: true});
  try {
    for (const viewport of [{width: 1440, height: 1000}, {width: 390, height: 844}]) {
      const page = await browser.newPage({viewport});
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      let polls = 0;
      page.on('request', request => { if (new URL(request.url()).pathname === '/api/live') polls++; });
      await page.goto(board + '/live');
      const tiles = page.locator('.tile');
      await tiles.nth(1).waitFor();
      assert.equal(await tiles.count(), 2);
      const conveyor = page.locator('.tile[data-machine="sim"]');
      const robot = page.locator('.tile[data-machine="robot-sim"]');
      assert.equal(await conveyor.getAttribute('data-state'), 'Faulted');
      assert.equal(await conveyor.getAttribute('data-reporting'), 'Reporting');
      const conveyorText = await conveyor.innerText();
      assert.match(conveyorText, /Faulted 31 · still reports running/);
      assert.match(conveyorText, /Conveyor · OPC UA/);
      assert.match(conveyorText, /for 1 s/);
      assert.match(conveyorText, /Reporting/);
      assert.equal(await robot.getAttribute('data-state'), 'Stopped');
      const robotText = await robot.innerText();
      assert.match(robotText, /Stopped \(robot says idle\)/);
      assert.match(robotText, /for 3 s/);
      assert.match(robotText, /last heard 10:00:03/);
      assert.equal(await conveyor.locator('.bang').count(), 1, 'Faulted carries "!" beside its colour');
      const body = await page.locator('body').innerText();
      assert.equal((body.match(/Times in UTC/g) || []).length, 1, 'one time zone, stated once');
      for (const word of [/caused/i, /because/i, /root cause/i, /→/]) assert.doesNotMatch(body, word);
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
             'no horizontal scroll at ' + viewport.width + ' px');
      await page.waitForTimeout(4500);
      assert(polls >= 3, 'polls every 2 s, saw ' + polls + ' requests');
      assert.deepEqual(errors, []);
      await page.close();
    }
    for (const [base, heading] of [[starting, /Embodiq is starting up/], [noData, /No reports yet/],
                                   [unavailable, /Evidence database unavailable/]]) {
      const page = await browser.newPage({viewport: {width: 390, height: 844}});
      await page.goto(base + '/live');
      await page.locator('#live-status h2').waitFor();
      assert.match(await page.locator('#live-status').innerText(), heading);
      assert.equal(await page.locator('.tile').count(), 0);
      await page.close();
    }
    console.log('live board check passed');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
