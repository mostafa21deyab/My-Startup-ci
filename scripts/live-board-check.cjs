// Served Chromium check of the Live board tiles (desktop and 390 px), run by tests/test_live_browser.py.
// Arguments: a board with both demo machines, then boards that are starting up, have no data, and whose
// evidence database is unavailable.
const assert = require('node:assert/strict');
const {guard} = require('./page-guard.cjs');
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
      // Count cards on both axes, and area columns with a worst-first header.
      const card = f => page.locator('.card[data-f="' + f + '"]');
      for (const [f, n] of [['Faulted', 1], ['Stopped', 1], ['Running', 0], ['Unknown', 0],
                            ['Reporting', 2], ['Quiet', 0], ['Silent', 0]]) {
        assert.equal(await card(f).locator('.n').innerText(), String(n), f + ' count');
      }
      const area = page.locator('.area');
      assert.equal(await area.count(), 1);
      assert.match(await area.locator('.area-sum').innerText(), /^Inbound 1 Faulted · 1 Stopped$/);
      assert.match(await area.locator('.line-h').innerText(), /Line A/);
      const order = () => tiles.evaluateAll(nodes => nodes.map(n => n.dataset.machine));
      const before = await order();
      assert.deepEqual(before, ['robot-sim', 'sim'], 'config order, not state order');
      const filt = page.locator('#filt');
      assert.match(await filt.innerText(), /Showing all 2 machines/);
      await card('Faulted').click();
      assert.equal(await card('Faulted').getAttribute('aria-pressed'), 'true');
      assert.match(await filt.innerText(), /Showing 1 Faulted of 2/);
      assert.equal(await conveyor.getAttribute('data-match'), 'true');
      assert.equal(await robot.getAttribute('data-match'), 'false');
      await page.waitForTimeout(2500); // a poll redraws the board; the filter and order stay
      assert.equal(await card('Faulted').getAttribute('aria-pressed'), 'true');
      assert.equal(await robot.getAttribute('data-match'), 'false');
      assert.deepEqual(await order(), before);
      await card('Running').click();
      assert.equal(await card('Faulted').getAttribute('aria-pressed'), 'false');
      assert.match(await filt.innerText(), /No machines are Running right now\. 0 of 2\./);
      assert.equal(await page.locator('.tile[data-match="true"]').count(), 0);
      assert.equal(await tiles.count(), 2, 'a zero-match filter hides nothing');
      await guard(page);
      await card('Running').press('Enter');
      assert.equal(await card('Running').getAttribute('aria-pressed'), 'false');
      assert.match(await filt.innerText(), /Showing all 2 machines/);
      assert.equal(await page.locator('.tile[data-match]').count(), 0);
      await guard(page);
      // Keyboard focus on a strip mark or a tile survives the 2 s redraw, still visible.
      const focused = () => page.evaluate(() => {
        const n = document.activeElement;
        return n.matches(':focus-visible') ? [n.className, n.dataset.machine, n.dataset.changedAt].join(' ') : 'lost';
      });
      for (const target of [conveyor.locator('.strip .seg').last(), robot.locator('.t-open')]) {
        await page.keyboard.press('Shift');
        await target.focus();
        const before = await focused();
        assert.notEqual(before, 'lost');
        await page.waitForTimeout(2500);
        assert.equal(await focused(), before, 'focus kept across a poll');
      }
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
      await guard(page);
      await page.close();
    }
    console.log('live board check passed');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
