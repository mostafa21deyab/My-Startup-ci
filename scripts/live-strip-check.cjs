// Served Chromium check of the 15-minute state strips on the Live board (desktop and 390 px), run by
// tests/test_live_browser.py. Arguments: (1) a board where both collectors stopped 10:00:03–10:00:09, the conveyor
// then faulted for 1 s (10:00:10–10:00:11) and stopped, and the robot died at 10:00:12 (Silent); (2) a board where
// the conveyor ends Running.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.EMBODIQ_PLAYWRIGHT_MODULE || 'playwright');
(async () => {
  const [board, running] = process.argv.slice(2);
  const browser = await chromium.launch({headless: true});
  try {
    for (const viewport of [{width: 1440, height: 1000}, {width: 390, height: 844}]) {
      const page = await browser.newPage({viewport});
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.goto(board + '/live');
      await page.locator('.tile').nth(1).waitFor();

      const conveyor = page.locator('.tile[data-machine="sim"]');
      assert.equal(await conveyor.getAttribute('data-state'), 'Stopped');
      const strip = conveyor.locator('.strip');
      assert.equal(await strip.count(), 1, 'a tile not Running shows a strip');
      assert.match(await strip.getAttribute('aria-label'), /last 15 min, 09:45:13 to 10:00:13/);

      const fault = strip.locator('.seg[data-state="Faulted"]');
      assert.equal(await fault.count(), 1);
      const box = await fault.boundingBox();
      assert(box && box.width >= 4 && box.height > 0, 'a 1-second fault is at least 4 px wide: ' + JSON.stringify(box));
      const stripBox = await strip.boundingBox();
      assert(box.x >= stripBox.x - 0.5 && box.x + box.width <= stripBox.x + stripBox.width + 0.5, 'mark inside its strip');
      assert.equal(await fault.getAttribute('data-machine'), 'sim');
      assert.equal(await fault.getAttribute('data-changed-at'), '2026-11-05T10:00:10+00:00');
      assert.match(await fault.getAttribute('title'), /Faulted 31 .* at 10:00:10/);

      const ours = strip.locator('.seg[data-state="Not listening"]');
      const silent = page.locator('.tile[data-machine="robot-sim"] .strip .seg[data-state="Silent"]');
      assert.equal(await ours.count(), 1);
      assert.equal(await silent.count(), 1);
      const look = locator => locator.evaluate(node => {
        const style = getComputedStyle(node);
        return {image: style.backgroundImage, shadow: style.boxShadow};
      });
      const [o, s] = [await look(ours), await look(silent)];
      assert.equal(o.shadow, 'none', 'our outage has no outline');
      assert.notEqual(s.shadow, 'none', 'a Silent period has a strong outline');
      assert.notEqual(o.image, s.image, 'our outage and a Silent period never look alike');

      const key = page.locator('.strip-key');
      assert.match(await key.innerText(), /Silent · bold hatch, outlined/);
      assert.match(await key.innerText(), /Embodiq not listening · fine cross-hatch/);

      const body = await page.locator('body').innerText();
      for (const word of [/caused/i, /because/i, /root cause/i, /→/]) assert.doesNotMatch(body, word);
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
             'no horizontal scroll at ' + viewport.width + ' px');
      assert.deepEqual(errors, []);
      await page.close();
    }
    const page = await browser.newPage();
    await page.goto(running + '/live');
    const tile = page.locator('.tile[data-machine="sim"]');
    await tile.waitFor();
    assert.equal(await tile.getAttribute('data-state'), 'Running');
    assert.equal(await tile.locator('.strip').count(), 0, 'a Running tile has no strip');
    await page.close();
    console.log('live strip check passed');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
