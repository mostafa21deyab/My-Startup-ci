// Public HTTP + actual served Chromium UI. Source fixtures are retained SQLite reports.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {chromium} = require(process.env.EMBODIQ_PLAYWRIGHT_MODULE || 'playwright');
(async () => {
  const [base, directory] = process.argv.slice(2);
  const browser = await chromium.launch({headless:true});
  const page = await browser.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const signal = name => fs.writeFileSync(directory+'/'+name, 'go');
  const assetSays = text => page.waitForFunction(text => document.querySelector('#overview-assets')?.innerText.includes(text), text, {timeout:12000});
  const assessment = async () => (await (await page.request.get(base+'/api/overview')).json()).assets[0].machine.state;
  try {
    await page.goto(base+'/?view=overview');
    await assetSays('Machine: Running (reported)');
    const token = (await (await page.request.get(base+'/api/incidents')).json()).write_token;
    const enabled = await page.request.post(base+'/api/watch', {headers:{'X-Embodiq-Token':token},data:{enabled:true,automatic:false,limit:1}});
    assert.equal(enabled.status(),200);
    await page.locator('#refresh').click();
    await assetSays('Machine: Running (reported)');
    await page.locator('#actor').fill('Unfinished actor edit');
    signal('fault');
    await assetSays('Machine: Fault reported');
    assert.equal(await assessment(),'fault');
    assert.equal(await page.locator('#actor').inputValue(),'Unfinished actor edit');
    assert(await page.locator('#actor').evaluate(el => el === document.activeElement));
    await page.getByText('New workflow updates · Refresh when ready',{exact:true}).waitFor();
    signal('loss');
    await assetSays('Machine: Unknown');
    assert.equal(await assessment(),'unknown');
    assert(await page.locator('#actor').evaluate(el => el === document.activeElement));
    signal('restore');
    await assetSays('Machine: Running (reported)');
    const overview = await (await page.request.get(base+'/api/overview')).json();
    assert(overview.counts.attention > 0);
    assert.equal(await page.locator('.metric').first().innerText(),'0');
    await page.locator('#actor').blur();
    await page.waitForFunction(count => document.querySelector('.metric')?.innerText === String(count),overview.counts.attention);
    await page.locator('#actor').focus();
    // Keep the overview HTTP response unavailable while the evidence endpoint stays fresh.
    // An old overview snapshot must expire on its own, never borrow evidence's receipt time.
    await page.route('**/api/overview?*', route => route.abort());
    await assetSays('Machine: Unknown');
    assert.equal(await assessment(),'running');
    await page.unroute('**/api/overview?*');
    await assetSays('Machine: Running (reported)');
    signal('expire');
    await assetSays('Machine: Unknown');
    assert.equal(await assessment(),'unknown');
    // An inspection modal must preserve its selected evidence while current assessment changes.
    await page.getByRole('link',{name:/^Incidents/}).click();
    await page.getByLabel('Resolution outcome note').fill('Unfinished team outcome');
    await page.locator('#current-assessment summary').click();
    await page.locator('[data-reference]').first().click();
    await page.waitForFunction(() => document.querySelector('#evidence-json').textContent.includes('report'));
    const inspected = await page.locator('#evidence-json').innerText();
    await page.waitForFunction(() => document.querySelector('#current-assessment')?.innerText.includes('Machine unknown'));
    signal('inspect-restore');
    await page.waitForFunction(() => document.querySelector('#current-assessment')?.innerText.includes('Machine: Running (reported)'));
    signal('inspect-loss');
    await page.waitForFunction(() => document.querySelector('#current-assessment')?.innerText.includes('Machine unknown'));
    assert(await page.locator('#evidence-dialog').evaluate(el => el.open));
    assert.equal(await page.locator('#evidence-json').innerText(),inspected);
    assert.equal(await page.getByLabel('Resolution outcome note').inputValue(),'Unfinished team outcome');
    await page.getByRole('button',{name:'Close evidence inspection'}).click();
    const output = process.env.EMBODIQ_QA_OUTPUT;
    if (output) { fs.mkdirSync(output,{recursive:true}); await page.screenshot({path:output+'/overview-freshness-incident.png',fullPage:true}); }
    assert.deepEqual(errors,[]);
    console.log('Overview freshness passed: focused actor preserved through fault/loss/recovery, unavailable overview and heartbeat expiry; inspection preserved. Retained-source fixtures; no live provider.');
  } finally { await browser.close(); }
})().catch(error => {console.error(error);process.exitCode=1;});
