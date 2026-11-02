// Optional isolated browser QA. The Python application has no Node dependency.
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
    assert.equal(data.investigation.mode, 'recorded');
    assert(data.investigation.sources.some(source => source.observations.length >= 3),
      'Run against a collected conveyor database');
    await page.goto(base + '/evidence');
    await page.waitForFunction(() => !document.getElementById('refresh').disabled);
    assert(await page.getByRole('heading', { name: 'Timeline and missing coverage' }).isVisible());
    assert(await page.locator('.timeline').count() > 0);
    await page.locator('.timeline circle').first().focus();
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => document.getElementById('inspection-data').textContent.includes('decoded_datavalue'));
    await page.getByRole('button', { name: 'Latest recorded window' }).click();
    await page.waitForFunction(() => !document.getElementById('refresh').disabled);
    await page.screenshot({ path: 'docs/images/dashboard.png', fullPage: true });

    const fixture = structuredClone(data);
    const source = fixture.investigation.sources.find(source => source.observations.length >= 3);
    const rows = source.observations.slice(-3).map(row => structuredClone(row));
    rows.forEach((row, index) => { row.signal = ['Running', 'MotorTemperature', 'FaultCode'][index]; row.node_id = 'qa-' + index; });
    rows[0].status_code = 0x80000000;
    rows[0].value_json = 'null';
    rows[0].source_timestamp = null;
    rows[0].server_timestamp = null;
    rows[1].status_code = 0x40000000;
    rows[2].status_code = 0x480;
    source.source = '<img src=x onerror="window.injected=1">';
    rows.forEach(row => { row.source = source.source; });
    source.observations = rows;
    source.gaps = [{
      start: fixture.investigation.window.start, end: fixture.investigation.window.end,
      visible_start: fixture.investigation.window.start, visible_end: fixture.investigation.window.end,
      machine_state: 'unknown', clipped_start: false, open: false
    }];
    fixture.investigation.sources = [source];
    fixture.investigation.window.truncated = true;
    let payload = fixture, failure = false;
    await page.route('**/api/evidence*', route => route.fulfill({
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
    assert((await page.locator('.gap-list').innerText()).includes('Machine behavior unknown'));
    assert(await page.locator('#truncation').isVisible());
    assert.equal(await page.locator('main img').count(), 0, 'Source text must not become HTML');
    assert.equal(await page.evaluate(() => window.injected), undefined);
    await page.screenshot({ path: 'data/qa/dashboard-quality.png', fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'Mobile body overflows');
    await page.screenshot({ path: 'data/qa/dashboard-mobile.png', fullPage: true });

    payload = structuredClone(fixture);
    payload.available = false;
    payload.latest = payload.recent = payload.diagnostics = [];
    payload.investigation.sources = [];
    payload.investigation.window.truncated = false;
    await refresh();
    assert(await page.locator('#empty').isVisible());
    failure = true;
    await refresh();
    assert((await page.locator('#error').innerText()).includes('Evidence unavailable'));
    assert.deepEqual(errors, []);
    const result = { outcome: 'passed', checks: ['recorded timeline rendering', 'decoded source inspection',
      'window refresh', 'collection gaps', 'explicit truncation', 'mobile width', 'bad and uncertain quality',
      'missing timestamps', 'overflow flag', 'source text escaping', 'empty storage', 'API failure',
      'no JavaScript errors'], browser: browser.version() };
    fs.writeFileSync('data/qa/browser-summary.json', JSON.stringify(result, null, 2) + '\n');
    console.log(JSON.stringify(result, null, 2));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
