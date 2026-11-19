// Served Chromium check of Investigate's close-in-time panel and ±5 s zoom (desktop and 390 px), run by
// tests/test_investigate_close_browser.py. Argument: a board where the robot faulted 17 at 10:00:30, the conveyor
// faulted 31 at 10:00:31, cleared at 10:00:34.5 and stopped at 10:00:37. Now is 10:00:40.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.EMBODIQ_PLAYWRIGHT_MODULE || 'playwright');
(async () => {
  const [board] = process.argv.slice(2);
  const browser = await chromium.launch({headless: true});
  const open = (machine, at) => board + '/investigate?machine=' + machine + '&at=' + encodeURIComponent(at) + '&f=Faulted';
  const noCause = async page => {
    const body = await page.locator('body').innerText();
    for (const word of [/caused/i, /because/i, /root cause/i, /→/, /←/, /⇒/]) assert.doesNotMatch(body, word);
    const close = await page.locator('#close').innerText() + await page.locator('#zoom').textContent();
    assert.doesNotMatch(close, /\bbefore\b|\bafter\b|\bthen\b|\bled to\b/i);
  };
  try {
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
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
             'no horizontal scroll at ' + viewport.width + ' px');

      // Put the cursor on the neighbour: the offset is signed from the new selection, and the filter is kept.
      await items.nth(0).locator('a').click();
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
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log('investigate close-in-time check passed');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
