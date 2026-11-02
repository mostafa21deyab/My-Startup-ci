// Served-browser QA. The optional provider endpoint must be a local fixture, not a canned app path.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { chromium } = require(process.env.EMBODIQ_PLAYWRIGHT_MODULE || 'playwright');
(async () => {
  const base = process.env.EMBODIQ_DASHBOARD_URL;
  assert(base, 'Set EMBODIQ_DASHBOARD_URL to the test-owned fixture dashboard');
  const output = process.env.EMBODIQ_QA_OUTPUT || 'data/qa/investigations';
  fs.mkdirSync(output, {recursive:true});
  const browser = await chromium.launch({headless:true});
  const page = await browser.newPage({viewport:{width:1440,height:1100}});
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  try {
    if (process.env.EMBODIQ_UNCONFIGURED_URL) {
      await page.goto(process.env.EMBODIQ_UNCONFIGURED_URL);
      await page.getByRole('button',{name:'Sync reports',exact:true}).click();
      const saved = await (await page.request.get(process.env.EMBODIQ_UNCONFIGURED_URL + '/api/incidents')).json();
      const incident = saved.incidents.find(item => item.kind === 'fault');
      assert(incident, 'QA requires a real collected fault');
      await page.goto(process.env.EMBODIQ_UNCONFIGURED_URL + '/?view=agents&event=' + incident.id);
      await page.locator('#investigation-panel').getByText('Not configured',{exact:true}).waitFor();
      assert(await page.getByRole('button',{name:'Run investigation',exact:true}).isDisabled());
      await page.screenshot({path:output+'/unconfigured.png',fullPage:true});
    }
    await page.goto(base);
    await page.getByRole('button',{name:'Sync reports',exact:true}).click();
    const saved = await (await page.request.get(base + '/api/incidents')).json();
    const incident = saved.incidents.find(item => item.kind === 'fault');
    assert(incident, 'QA requires a real collected fault');
    await page.goto(base + '/?view=incidents&event=' + incident.id);
    await page.getByRole('button',{name:'Run investigation',exact:true}).click();
    await page.locator('#investigation-panel [role="status"]').filter({hasText:/queued|running/}).waitFor();
    await page.screenshot({path:output+'/running.png',fullPage:true});
    await page.getByRole('link',{name:'Report & activity →'}).click();
    await page.getByRole('heading',{name:'Model report',exact:true}).waitFor();
    assert((await page.locator('#investigation-panel').innerText()).includes('Local provider fixture'));
    assert((await page.locator('#investigation-panel').innerText()).includes('Physical cause remains unresolved'));
    await page.getByText('Evidence-linked findings · 1',{exact:true}).click();
    await page.getByRole('button',{name:/Scoped evidence #/}).click();
    await page.waitForFunction(() => document.querySelector('#evidence-json').textContent.includes('decoded_datavalue'));
    await page.getByRole('button',{name:'Close evidence inspection'}).click();
    await page.getByText('Suggested approved-source steps · 1',{exact:true}).click();
    assert((await page.locator('#investigation-panel').innerText()).includes('Awaiting human review and action'));
    await page.getByText('Read activity · 3 receipts',{exact:true}).click();
    await page.screenshot({path:output+'/completed.png',fullPage:true});
    await page.setViewportSize({width:390,height:844});
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.screenshot({path:output+'/mobile.png',fullPage:true});
    await page.setViewportSize({width:1440,height:1100});
    await page.reload();
    await page.getByRole('heading',{name:'Model report',exact:true}).waitFor();
    await page.getByRole('button',{name:'Run new investigation',exact:true}).click();
    await page.locator('#investigation-panel [role="alert"]').filter({hasText:'authentication failed'}).waitFor();
    assert(await page.getByRole('heading',{name:'Model report',exact:true}).count() === 0);
    await page.screenshot({path:output+'/failed.png',fullPage:true});
    await page.getByText('Evidence constraints & run history',{exact:true}).click();
    await page.getByRole('button',{name:'Inspect previous run',exact:true}).click();
    await page.waitForFunction(() => document.querySelector('#evidence-json').textContent.includes('"status": "completed"'));
    assert(!(await page.locator('#evidence-json').innerText()).includes('private-fixture-key'));
    await page.getByRole('button',{name:'Close evidence inspection'}).click();
    assert.deepEqual(errors, []);
    console.log('Browser run/progress/report/citations/procedure/error/reopen/mobile/unconfigured QA passed; provider fixture only.');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
