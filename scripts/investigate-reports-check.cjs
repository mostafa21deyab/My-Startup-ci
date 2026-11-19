// Served Chromium check of late reports, raw reports and the truncation notice in Investigate (desktop and 390 px),
// run by tests/test_investigate_reports_browser.py. Arguments: a case and its board. Case held: both collectors
// stopped 10:00:03–10:00:09 and the robot's two held reports (claimed 10:00:04 and 10:00:06) arrived late at
// 10:00:10. Case busy: the conveyor sent 505 reports in the window, more than one page of 500.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.EMBODIQ_PLAYWRIGHT_MODULE || 'playwright');
(async () => {
  const [kind, board] = process.argv.slice(2);
  const browser = await chromium.launch({headless: true});
  const open = (board, machine, at) =>
    board + '/investigate?machine=' + machine + '&at=' + encodeURIComponent(at);
  const checks = async page => {
    const body = await page.locator('body').innerText();
    for (const word of [/caused/i, /because/i, /root cause/i, /→/]) assert.doesNotMatch(body, word);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
           'no horizontal scroll at ' + page.viewportSize().width + ' px');
  };
  const cases = {
    held: async page => {
      // Late reports: hollow marks on their own lane at the claimed time; the gap stays hatched under them.
      await page.goto(open(board, 'robot-sim', '2026-11-05T10:00:03+00:00'));
      await page.locator('#tl [data-cursor]').waitFor();
      const lane = page.locator('#tl [data-lane="late_reports"]');
      assert.match(await lane.textContent(), /late reports/);
      const marks = lane.locator('circle.late');
      assert.equal(await marks.count(), 2);
      assert.deepEqual(await marks.evaluateAll(nodes => nodes.map(n => n.getAttribute('data-claimed'))),
                       ['2026-11-05T10:00:04.000+00:00', '2026-11-05T10:00:06.000+00:00']);
      for (const style of await marks.evaluateAll(nodes => nodes.map(n => getComputedStyle(n).fill)))
        assert.equal(style, 'rgb(255, 255, 255)', 'late mark is hollow');
      assert.match(await marks.first().locator('title').textContent(), /time not verified, arrived 10:00:10/);
      assert.match(await lane.textContent(), /2 late · time not verified, arrived 10:00:10/);
      const lanes = await page.locator('#tl [data-lane]').count();
      assert.equal(lanes, 3);
      assert.equal(await page.locator('#tl [data-lane] .f-gap').count(), lanes, 'gap hatched on every lane');
      // The hatch is drawn before the marks, so the marks sit on it and never cover it with a fill.
      assert(await lane.evaluate(g => {
        const gap = g.querySelector('.f-gap'), mark = g.querySelector('circle.late');
        return gap.compareDocumentPosition(mark) & Node.DOCUMENT_POSITION_FOLLOWING;
      }), 'late marks drawn over the hatch');
      assert.match(await page.locator('.legend').innerText(), /Late report · time not verified/);
      assert.equal(await page.locator('#trunc .trunc').count(), 0);

      // Raw reports: one click; received and claimed time in separate columns; late reports marked.
      await page.locator('#tab-raw').click();
      const table = page.locator('#p-raw table');
      await table.waitFor();
      assert.equal(await page.locator('#p-tl').isHidden(), true);
      assert.deepEqual(await table.locator('thead th').allInnerTexts(),
                       ['Received (Embodiq)', 'Signal = value', 'Claimed time (source)', 'Quality', 'Note']);
      const rows = table.locator('tbody tr');
      assert.equal(await rows.count(), 4);
      assert.match(await page.locator('#tab-raw').innerText(), /Raw reports \(4\)/);
      const late = table.locator('tbody tr.latr');
      assert.equal(await late.count(), 2);
      assert.match(await late.first().innerText(), /10:00:10\.000[\s\S]*10:00:06\.000 · time not verified[\s\S]*Late report/);
      assert.match(await rows.first().innerText(), /10:00:11\.000[\s\S]*10:00:10\.900 · unverified publisher-asserted/);
      assert.match(await rows.first().locator('a').getAttribute('href'), /^\/api\/robot-reports\/\d+$/);
      await checks(page);
      await page.locator('#tab-tl').click();
      assert.equal(await page.locator('#p-tl').isVisible(), true);
    },
    busy: async page => {
      // Truncation: a notice, not a gap; Load more fetches the older reports in the window.
      await page.goto(open(board, 'sim', '2026-11-05T10:00:01+00:00'));
      await page.locator('#tl [data-cursor]').waitFor();
      const notice = page.locator('#trunc .trunc');
      assert.match(await notice.innerText(),
                   /Showing newest 500 reports\. Older ones in this window not shown\.\s*Load more/);
      assert.equal(await page.locator('#tl .f-gap, #tl .f-silent').count(), 0, 'truncation is never a gap');
      assert.equal(await page.locator('#tl [data-lane="late_reports"]').count(), 0);
      await page.locator('#tab-raw').click();
      assert.equal(await page.locator('#p-raw tbody tr').count(), 500);
      await notice.getByRole('button', {name: 'Load more'}).click();
      await page.waitForFunction(() => document.querySelectorAll('#p-raw tbody tr').length === 505);
      assert.equal(await page.locator('#trunc .trunc').count(), 0);
      assert.match(await page.locator('#tab-raw').innerText(), /Raw reports \(505\)/);
      assert.match(await page.locator('#p-raw tbody tr').last().innerText(),
                   /10:00:01\.000[\s\S]*Running = true[\s\S]*none[\s\S]*Good/);
      await checks(page);
    }
  };
  assert(cases[kind], "case is held or busy: " + kind);
  try {
    for (const viewport of [{width: 1440, height: 1000}, {width: 390, height: 844}]) {
      const errors = [];
      const page = await browser.newPage({viewport});
      page.on('pageerror', error => errors.push(error.message));

      await cases[kind](page);
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log('investigate reports check passed: ' + kind);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
