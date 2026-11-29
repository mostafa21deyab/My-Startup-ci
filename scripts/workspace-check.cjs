// Public browser seam. Run against a real collected downstream scenario database.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { chromium } = require(process.env.EMBODIQ_PLAYWRIGHT_MODULE || 'playwright');

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const base = process.env.EMBODIQ_DASHBOARD_URL || 'http://127.0.0.1:8080';
  const output = process.env.EMBODIQ_QA_OUTPUT || 'data/qa/workspace';
  fs.mkdirSync(output, { recursive: true });
  try {
    const response = await page.request.get(base + '/api/workspace');
    assert.equal(response.status(), 200);
    const data = await response.json();
    const rule = data.events.find(event => event.kind === 'rule');
    assert(rule, 'Collect the downstream scenario before browser QA');
    await page.goto(base + '/?view=recorded&event=' + encodeURIComponent(rule.id));
    await page.getByRole('heading', { name: rule.title, exact: true }).last().waitFor({ timeout: 5000 });
    assert(await page.getByText('Location not configured', { exact: true }).last().isVisible());
    assert(await page.getByRole('heading', { name: 'Event log', exact: true }).isVisible());
    assert((await page.locator('.summary').innerText()).length < 200);
    await page.screenshot({ path: output + '/desktop.png', fullPage: true });
    const search = page.getByRole('searchbox', { name: 'Search recorded events' });
    await search.fill('no-such-source');
    assert(await page.getByText('No matching recorded events.').isVisible());
    await search.fill('');
    const filter = page.getByRole('combobox', { name: 'Event type' });
    await filter.selectOption('rule');
    assert.equal(await page.locator('.event').count(), data.events.filter(event => event.kind === 'rule').length);
    await filter.selectOption('');
    await page.locator('.event').first().focus();
    await page.keyboard.press('ArrowDown');
    assert.equal(await page.locator('.event[aria-current="true"]').getAttribute('data-event'), data.events[Math.min(1, data.events.length - 1)].id);
    await page.keyboard.press('Home');
    assert.equal(await page.locator('.event[aria-current="true"]').getAttribute('data-event'), data.events[0].id);
    await page.keyboard.press('End');
    assert.equal(await page.locator('.event[aria-current="true"]').getAttribute('data-event'), data.events.at(-1).id);
    await page.getByRole('link', { name: 'Overview', exact: true }).click();
    assert(await page.getByRole('heading', { name: 'Operations overview', exact: true }).isVisible());
    await page.goBack();
    assert(await page.getByRole('heading', { name: 'Event log', exact: true }).isVisible());
    const selectedURL = page.url();
    await page.reload();
    assert.equal(page.url(), selectedURL);
    await page.getByRole('heading', { name: 'Event log', exact: true }).waitFor();
    await page.getByRole('link', { name: 'Agents', exact: true }).click();
    assert(await page.getByText('Not configured', { exact: true }).isVisible());
    assert.equal(await page.getByRole('button', { name: /investigate|run agent/i }).count(), 0);
    for (const view of ['Plans', 'Checklists']) {
      await page.getByRole('link', { name: view, exact: true }).click();
      await page.getByRole('heading', {name: view === 'Plans' ? 'Incident response plans' : 'Shared incident checklists', exact:true}).waitFor();
      assert(await page.getByRole('searchbox', {name:'Search incidents'}).isVisible());
    }
    await page.goto(base + '/?view=recorded&event=' + encodeURIComponent(rule.id));
    await page.getByRole('link', { name: 'Report #' + rule.evidence_ids[0], exact: true }).first().click();
    await page.waitForFunction(() => document.getElementById('inspection-data')?.textContent.includes('decoded_datavalue'));
    assert(new URL(page.url()).pathname === '/evidence');
    await page.getByRole('link', { name: 'Workspace', exact: true }).click(); // the shared header's nav (#102)
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(base + '/?view=recorded&event=' + encodeURIComponent(rule.id));
    await page.getByRole('heading', { name: 'Event log', exact: true }).waitFor();
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'Mobile body overflows');
    await page.screenshot({ path: output + '/mobile.png', fullPage: true });
    assert.deepEqual(errors, []);
    console.log(JSON.stringify({ outcome: 'passed', events: data.events.length, browser: browser.version(),
      checks: ['actual recorded rules', 'shareable selection', 'search', 'type filter', 'arrow selection',
        'browser history', 'reload', 'unconfigured agent and real plan views', 'decoded inspection', 'mobile width', 'no JS errors'],
      screenshots: [output + '/desktop.png', output + '/mobile.png'] }, null, 2));
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
