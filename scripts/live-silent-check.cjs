// Served Chromium check of Silent machines and our outage on the Live board (desktop and 390 px), run by
// tests/test_live_browser.py. Argument: a board where both collectors stopped 10:00:03–10:00:09, then the
// robot died at 10:00:12 (Silent) while the conveyor kept reporting.
const assert = require('node:assert/strict');
const {guard} = require('./page-guard.cjs');
const {run} = require('./check-runner.cjs');
run(async (browser, [board]) => {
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
    // Its pill (#95): the word Silent on a bold hatch, never colour alone.
    const pill = await robot.locator('.t-row .pill').evaluate(n => ({word: n.textContent,
      image: getComputedStyle(n).backgroundImage}));
    assert.equal(pill.word, 'Silent');
    assert.match(pill.image, /repeating-linear-gradient/, 'a Silent pill is hatched');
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

    await guard(page);
    assert.deepEqual(errors, []);
    await page.close();
  }
  console.log('live silent check passed');
});
