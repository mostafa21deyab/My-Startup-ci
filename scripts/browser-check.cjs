// Optional isolated browser QA. The Python app itself has no Node dependency.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { chromium } = require(process.env.EMBODIQ_PLAYWRIGHT_MODULE || 'playwright');

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const base = process.env.EMBODIQ_DASHBOARD_URL || 'http://127.0.0.1:8080';
  fs.mkdirSync('docs/images', { recursive: true });
  fs.mkdirSync('data/qa', { recursive: true });
  try {
    const response = await page.request.get(base + '/api/evidence');
    assert.equal(response.status(), 200);
    const data = await response.json();
    assert.equal(data.latest.length, 3, 'Run against a collected conveyor database');
    await page.goto(base);
    await page.waitForFunction(() => document.querySelectorAll('.card').length === 3);
    assert.equal(await page.locator('#recent tr').count(), data.recent.length);
    await page.getByRole('button', { name: 'Refresh evidence' }).click();
    await page.waitForFunction(() => !document.getElementById('refresh').disabled);
    await page.screenshot({ path: 'docs/images/dashboard.png', fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'Mobile body overflows');
    await page.screenshot({ path: 'data/qa/dashboard-mobile.png', fullPage: true });

    const fixture = structuredClone(data);
    fixture.latest[0].status_code = 0x80000000;
    fixture.latest[0].value_json = 'null';
    fixture.latest[0].source_timestamp = null;
    fixture.latest[0].server_timestamp = null;
    fixture.latest[0].source = '<img src=x onerror="window.injected=1">';
    fixture.latest[1].status_code = 0x40000000;
    fixture.latest[2].status_code = 0x480;
    let payload = fixture, failure = false;
    await page.route('**/api/evidence', route => route.fulfill({
      status: failure ? 503 : 200, contentType: 'application/json', body: JSON.stringify(payload)
    }));
    async function refresh() {
      await page.getByRole('button', { name: 'Refresh evidence' }).click();
      await page.waitForFunction(() => !document.getElementById('refresh').disabled);
    }
    await refresh();
    assert.equal(await page.locator('.quality.bad').count(), 1);
    assert.equal(await page.locator('.quality.uncertain').count(), 1);
    assert((await page.locator('#cards').innerText()).includes('No value reported'));
    assert((await page.locator('#cards').innerText()).includes('Source time: not provided'));
    assert((await page.locator('#cards').innerText()).includes('Queue overflow reported'));
    assert.equal(await page.locator('#cards img').count(), 0, 'Source text must not become HTML');
    assert.equal(await page.evaluate(() => window.injected), undefined);
    await page.screenshot({ path: 'data/qa/dashboard-quality.png', fullPage: true });
    payload = { available: false, generated_at: data.generated_at, latest: [], recent: [], diagnostics: [] };
    await refresh();
    assert(await page.locator('#empty').isVisible());
    failure = true;
    await refresh();
    assert((await page.locator('#error').innerText()).includes('Evidence unavailable'));
    assert.deepEqual(errors, []);
    const result = { outcome: 'passed', checks: ['real evidence rendering', 'manual refresh', 'mobile width',
      'bad and uncertain quality', 'missing timestamps', 'overflow flag', 'source text escaping',
      'empty storage', 'API failure', 'no JavaScript errors'], browser: browser.version() };
    fs.writeFileSync('data/qa/browser-summary.json', JSON.stringify(result, null, 2) + '\n');
    console.log(JSON.stringify(result, null, 2));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
