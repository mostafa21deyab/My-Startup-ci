// Explicit external-provider-fixture browser QA; never point this at a live provider.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {chromium} = require(process.env.EMBODIQ_PLAYWRIGHT_MODULE || 'playwright');
(async () => {
  const base = process.env.EMBODIQ_DASHBOARD_URL;
  assert(base,'Set the test-owned automatic fixture dashboard URL');
  const output = process.env.EMBODIQ_QA_OUTPUT || 'data/qa/automatic';
  fs.mkdirSync(output,{recursive:true});
  const browser = await chromium.launch({headless:true});
  const page = await browser.newPage({viewport:{width:1440,height:1100}});
  const errors = []; page.on('pageerror',error => errors.push(error.message));
  try {
    const agents = await (await page.request.get(base+'/api/agents')).json();
    assert.equal(agents.environment,'local_provider_fixture');
    assert.equal(agents.watch.automatic,true); assert.equal(agents.watch.limit,1);
    await page.goto(base+'/?view=notifications');
    await page.locator('.notification').first().waitFor({timeout:30000});
    const factual = await (await page.request.get(base+'/api/incidents')).json();
    assert.equal(factual.notifications.length,2);
    assert(factual.notifications.every(item => item.summary.includes('Physical cause is unresolved')));
    const ids = factual.notifications.map(item => item.id);
    await page.locator('.notification h3 a').first().click();
    await page.locator('#investigation-panel [role=status]').filter({hasText:'running'}).waitFor();
    await page.screenshot({path:output+'/automatic-facts-first.png',fullPage:true});
    await page.getByRole('link',{name:'Report & activity →',exact:true}).click();
    await page.getByRole('heading',{name:'Model report',exact:true}).waitFor();
    assert(await page.getByLabel('Automatically investigate new eligible live episodes').isChecked());
    assert((await page.locator('.watch-controls').innerText()).includes('1 attempts used · 0 remaining · 1 total'));
    await page.screenshot({path:output+'/automatic-completed.png',fullPage:true});
    const updated = await (await page.request.get(base+'/api/incidents')).json();
    assert.deepEqual(updated.notifications.map(item => item.id),ids);
    assert(updated.notifications.every(item => item.investigation.status==='completed'));
    await page.reload();
    await page.getByRole('heading',{name:'Model report',exact:true}).waitFor();
    const runs = await (await page.request.get(base+'/api/agents')).json();
    assert.equal(runs.runs.length,1);
    await page.setViewportSize({width:390,height:844});
    assert(await page.evaluate(() => document.documentElement.scrollWidth<=innerWidth));
    await page.screenshot({path:output+'/automatic-mobile.png',fullPage:true});
    assert.deepEqual(errors,[]);
    console.log('Automatic fixture browser QA passed: facts-first alerts, one asynchronous validated run, persistent visible allowance, same notifications, reload and mobile.');
  } finally {await browser.close();}
})().catch(error => {console.error(error);process.exitCode=1;});
