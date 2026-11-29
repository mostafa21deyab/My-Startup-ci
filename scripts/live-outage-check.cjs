// Served Chromium check of the Live board counts during our outage (desktop and 390 px), run by
// tests/test_live_browser.py. Argument: a board where both collectors stopped at 10:00:03 and are still stopped.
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
    const machines = await page.locator('.tile').count();
    assert.equal(machines, 2);

    const count = async f => Number(await page.locator('.card[data-f="' + f + '"] .n').innerText());
    assert.equal(await count('Not listening'), 2, 'every machine is Not listening during our outage');
    let reporting = 0;
    for (const f of ['Reporting', 'Quiet', 'Silent', 'Not listening']) reporting += await count(f);
    assert.equal(reporting, machines, 'reporting-status cards add up to the machine count');
    assert.equal(await count('Silent'), 0, 'our outage is never Silent');
    assert.match(await page.locator('.outage').innerText(), /Embodiq not listening 10:00:03–now/);

    await guard(page);
    assert.deepEqual(errors, []);
    await page.close();
  }
  console.log('live outage check passed');
});
