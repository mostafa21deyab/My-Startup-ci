// Served Chromium UI for the evidence page's robot panels: combined conveyor/robot timeline (caveat only on
// nearby changes), the "Arrived late" strip, robot collection gaps and outgoing publications.
// Run by tests/test_evidence_browser.py against its retained fixture (desktop and 390 px).
const assert = require('node:assert/strict');
const path = require('node:path');
const {chromium} = require(process.env.EMBODIQ_PLAYWRIGHT_MODULE || 'playwright');
const CAVEAT = 'No causal link established; robot times are publisher-asserted.';
(async () => {
  const [base] = process.argv.slice(2);
  const output = process.env.EMBODIQ_QA_OUTPUT;
  const browser = await chromium.launch({headless:true});
  try {
    for (const [name, viewport] of [['desktop', {width:1440, height:1000}], ['mobile', {width:390, height:844}]]) {
      const page = await browser.newPage({viewport});
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.goto(base + '/evidence');
      const rows = page.locator('#combined-timeline li');
      await rows.nth(3).waitFor();
      assert.equal(await rows.count(), 4, 'held historical reports stay out of the live timeline');
      const sources = await page.locator('#combined-timeline li .source-label').allTextContents();
      assert.deepEqual(sources.map(s => s.trim()),
        ['Conveyor · OPC UA', 'Robot · Sparkplug B over MQTT', 'Conveyor · OPC UA', 'Conveyor · OPC UA']);
      const text = await rows.allInnerTexts();
      assert.match(text[1], /Mode = "faulted", FaultCode = 17/);
      assert.match(text[1], /publisher-asserted/);
      assert.match(text[0], /Source time: not provided/);
      for (const i of [0, 1, 2]) assert(text[i].includes(CAVEAT), 'caveat on nearby change ' + i);
      assert(!text[3].includes(CAVEAT), 'no caveat on lone change');
      assert.match(await page.locator('#combined-order').innerText(), /Ordered by collector receive time/);

      // Arrived late: the held report at the robot's claimed time, with Embodiq's receive time, inside the gap.
      const late = page.locator('#late-strip li');
      await late.first().waitFor();
      assert.equal(await late.count(), 1);
      const lateText = await late.first().innerText();
      assert.match(lateText, /arrived late/i);
      assert.match(lateText, /Claimed 2026-11-05T10:00:25\.000\+00:00 \(time not verified\)/);
      assert.match(lateText, /Received by Embodiq 2026-11-05T10:00:31\+00:00/);
      assert.match(lateText, /inside a recorded collection gap; the gap stays recorded/);

      // Robot collection gaps and outgoing publications render from the public evidence API.
      await page.locator('#robot-coverage-panel summary').click();
      const gap = await page.locator('#robot-coverage tr').allInnerTexts();
      assert.equal(gap.length, 1);
      assert.match(gap[0], /Collector \(Embodiq\)/);
      assert.match(gap[0], /Collection gap: Embodiq was not listening/);
      assert.match(gap[0], /2026-11-05T10:00:20\+00:00/);
      await page.locator('#outgoing-panel summary').click();
      const sent = await page.locator('#outgoing-publications tr').allInnerTexts();
      assert.equal(sent.length, 1);
      assert.match(sent[0], /refused · Device command \(DCMD\) could control machinery/);
      assert.match(sent[0], /not_sent/);

      // Inspect the late report: raw payload and decoded (historical) metrics open below.
      await late.first().getByRole('button', {name: /Inspect late robot report/}).click();
      await page.waitForFunction(() => document.querySelector('#robot-inspection-data')?.textContent.includes('raw_payload_hex'));
      assert.match(await page.locator('#robot-inspection-data').innerText(), /"is_historical": true/);
      // Inspect the robot row from the timeline.
      await rows.nth(1).getByRole('button', {name: /Inspect/}).click();
      await page.waitForFunction(() => document.querySelector('#robot-inspection-data')?.textContent.includes('"is_historical": false'));

      for (const panel of ['#combined-panel', '#late-panel']) {
        await page.locator(panel).scrollIntoViewIfNeeded();
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        assert(overflow <= 0, name + ' horizontal overflow ' + overflow + 'px at ' + panel);
      }
      if (output) {
        await page.locator('#combined-panel').screenshot({path: path.join(output, 'combined-timeline-' + name + '.png')});
        await page.locator('#late-panel').screenshot({path: path.join(output, 'late-strip-' + name + '.png')});
      }
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log('evidence page robot panels browser check passed');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
