// Served-browser seam against a real simulator capture and a fresh workflow file.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { chromium } = require(process.env.EMBODIQ_PLAYWRIGHT_MODULE || 'playwright');
(async () => {
  const base = process.env.EMBODIQ_DASHBOARD_URL;
  assert(base, 'Set EMBODIQ_DASHBOARD_URL to your test-owned dashboard');
  const output = process.env.EMBODIQ_QA_OUTPUT || 'data/qa/checklists';
  fs.mkdirSync(output, {recursive:true});
  const catalogPath = process.env.EMBODIQ_QA_CATALOG;
  const original = catalogPath ? fs.readFileSync(catalogPath, 'utf8') : null;
  const browser = await chromium.launch({headless:true});
  const page = await browser.newPage({viewport:{width:1440,height:1100}});
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  try {
    await page.goto(base);
    await page.getByRole('button',{name:'Sync reports',exact:true}).click();
    await page.getByRole('link',{name:'Open response plan →'}).waitFor();
    await page.getByRole('link',{name:'Open response plan →'}).click();
    await page.getByRole('button',{name:'Create shared checklist'}).waitFor();
    await page.getByText('Read source instructions & applicability').click();
    assert(await page.getByText(/FICTIONAL DEMO: inspect/).isVisible());
    await page.screenshot({path:output+'/source-review.png',fullPage:true});
    await page.getByRole('button',{name:'Create shared checklist'}).click();
    await page.getByRole('alert').filter({hasText:'Enter your local actor label'}).waitFor();
    await page.getByRole('textbox',{name:'Local actor label'}).fill('Operator Ada');
    await page.getByRole('button',{name:'Create shared checklist'}).click();
    await page.getByRole('heading',{name:'Shared checklist',exact:true}).waitFor();
    await page.getByRole('button',{name:'Inspect retained procedure source'}).click();
    await page.waitForFunction(()=>document.querySelector('#evidence-json').textContent.includes('embodiq-fictional-handbook'));
    assert((await page.locator('#evidence-json').innerText()).includes('source_signature'));
    await page.getByRole('button',{name:'Close evidence inspection'}).click();
    await page.locator('[data-reference]').first().click();
    await page.waitForFunction(()=>document.querySelector('#evidence-json').textContent.includes('dataset_id'));
    assert((await page.locator('#evidence-json').innerText()).includes('report'));
    await page.getByRole('button',{name:'Close evidence inspection'}).click();
    const peer = await browser.newPage({viewport:{width:1440,height:1100}});
    peer.on('pageerror',error=>errors.push(error.message));
    await peer.goto(page.url());
    await peer.getByRole('heading',{name:'Shared checklist',exact:true}).waitFor();
    await peer.getByRole('textbox',{name:'Local actor label'}).fill('Technician Bo');
    await page.getByRole('combobox',{name:'State for review-source',exact:true}).selectOption('in-progress');
    await page.locator('[data-step="review-source"]').getByRole('button').click();
    await page.waitForFunction(()=>document.querySelector('.procedure-card')?.textContent.includes('Checklist version 2'));
    await peer.getByRole('combobox',{name:'State for review-source',exact:true}).selectOption('complete');
    await peer.locator('[data-step="review-source"]').getByRole('button').click();
    await peer.getByRole('alert').filter({hasText:'Checklist changed'}).waitFor();
    await peer.screenshot({path:output+'/conflict.png',fullPage:true});
    await peer.getByRole('button',{name:/Refresh/}).click();
    await peer.waitForFunction(()=>document.querySelector('.procedure-card')?.textContent.includes('Checklist version 2'));
    await peer.getByRole('combobox',{name:'State for review-source',exact:true}).selectOption('complete');
    await peer.locator('[data-step="review-source"]').getByRole('button').click();
    await peer.waitForFunction(()=>document.querySelector('.procedure-card')?.textContent.includes('Checklist version 3'));
    const deep = peer.url();
    await peer.reload();
    await peer.getByRole('heading',{name:'Shared checklist',exact:true}).waitFor();
    assert.equal(peer.url(),deep);
    assert.equal(await peer.getByRole('combobox',{name:'State for review-source',exact:true}).inputValue(),'complete');
    await peer.getByText('Team activity · 3 actions').click();
    assert(await peer.locator('.checklist-history').getByText(/Technician Bo/).isVisible());
    assert(await peer.locator('.checklist-history').getByText(/Operator Ada/).first().isVisible());
    await peer.getByRole('link',{name:'Shared checklist →',exact:true}).click();
    await peer.getByRole('heading',{name:'Shared incident checklists',exact:true}).waitFor();
    await peer.getByRole('heading',{name:'Shared checklist',exact:true}).waitFor();
    await peer.screenshot({path:output+'/desktop.png',fullPage:true});
    if (catalogPath) {
      const catalog = JSON.parse(original);
      catalog.procedures[0].version = '2.0';
      catalog.procedures[0].steps[0].instruction = 'NEW VERSION MUST NOT REWRITE SAVED STEPS';
      fs.writeFileSync(catalogPath,JSON.stringify(catalog));
      await peer.getByRole('button',{name:/Refresh/}).click();
      await peer.getByText(/Current catalog source unavailable/).waitFor();
      assert(await peer.getByText(/FICTIONAL DEMO: inspect/).isVisible());
      assert.equal(await peer.getByText('NEW VERSION MUST NOT REWRITE SAVED STEPS').count(),0);
      await peer.screenshot({path:output+'/retained-source.png',fullPage:true});
      fs.writeFileSync(catalogPath,JSON.stringify({procedures:[]}));
      const workflow = await (await peer.request.get(base+'/api/incidents')).json();
      const other = workflow.incidents.find(item=>item.id !== new URL(peer.url()).searchParams.get('event'));
      if (other) {
        await page.goto(base+'/?view=checklists&event='+other.id);
        await page.getByRole('heading',{name:'Review task for the response team'}).waitFor();
        assert(await page.getByText('Procedure needed',{exact:true}).first().isVisible());
        await page.screenshot({path:output+'/procedure-needed.png',fullPage:true});
      }
    }
    await peer.setViewportSize({width:390,height:844});
    await peer.screenshot({path:output+'/mobile.png',fullPage:true});
    assert(await peer.evaluate(()=>document.documentElement.scrollWidth <= innerWidth+1),'No page-level horizontal overflow');
    assert.deepEqual(errors,[]);
    console.log('Checklist source review, create, two actors, stale conflict, reload, navigation, source/evidence inspection and mobile passed.');
  } finally {
    if (original) fs.writeFileSync(catalogPath,original);
    await browser.close();
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
