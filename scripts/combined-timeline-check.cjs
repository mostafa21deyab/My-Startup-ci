// Public HTTP + actual served Chromium UI for the combined conveyor/robot timeline.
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
      assert.equal(await rows.count(), 4);
      const sources = await page.locator('#combined-timeline li .source-label').allTextContents();
      assert.deepEqual(sources.map(s => s.trim()),
        ['Conveyor · OPC UA', 'Robot · Sparkplug B over MQTT', 'Conveyor · OPC UA', 'Conveyor · OPC UA']);
      const text = await rows.allInnerTexts();
      assert.match(text[1], /Mode = "faulted", FaultCode = 17/);
      assert.match(text[1], /publisher-asserted/);
      assert.match(text[0], /Source time: not provided/);
      for (const i of [0, 1, 2]) assert(text[i].includes(CAVEAT), 'caveat on nearby row ' + i);
      assert(!text[3].includes(CAVEAT), 'no caveat on lone row');
      assert.match(await page.locator('#combined-order').innerText(), /Ordered by collector receive time/);
      // Inspect the robot row from the timeline: raw payload and decoded metrics open below.
      await rows.nth(1).getByRole('button', {name: /Inspect/}).click();
      await page.waitForFunction(() => document.querySelector('#robot-inspection-data')?.textContent.includes('raw_payload_hex'));
      await page.locator('#combined-panel').scrollIntoViewIfNeeded();
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      assert(overflow <= 0, name + ' horizontal overflow ' + overflow + 'px');
      if (output) await page.locator('#combined-panel').screenshot({path: path.join(output, 'combined-timeline-' + name + '.png')});
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log('combined timeline browser check passed');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
