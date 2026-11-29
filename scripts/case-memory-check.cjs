// Served Chromium check of case memory (#58) on the incident episode (desktop and 390 px), run by
// tests/test_case_memory.py. Arguments: a board whose second valve episode matches the case confirmed for the first
// (its incident id and case number), a board whose second episode is like one resolved with no cause found, and the
// matched board's episodes again with case memory below its wrong-match level (no case match shown, said so).
const assert = require('node:assert/strict');
const {run} = require('./check-runner.cjs');
run(async (browser, [matched, incident, caseNumber, similar, later, weak, weakIncident]) => {
  for (const viewport of [{width: 1440, height: 1000}, {width: 390, height: 844}]) {
    const page = await browser.newPage({viewport});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));

    await page.goto(matched + '/?view=incidents&event=' + encodeURIComponent(incident));
    const section = page.locator('section.case-memory');
    await section.waitFor();
    const text = await section.innerText();
    assert.match(text, /Case memory/);
    assert.match(text, /Inference/);
    assert.match(text, new RegExp(`Matches case #${caseNumber} · Case sealer S1 · valve sticking`));
    assert.match(text, /Fix: Cleaned and lubricated the valve · 25 min · episode opened /);
    assert.match(await section.locator('.recurrence').innerText(),
                 new RegExp(`^Same pattern returned \\d+(\\.\\d)? machine hours after case #${caseNumber}'s fix`));
    assert.match(text, /Evidence features · .*fallback: TSPulse not loaded/);
    assert.match(text, /Threshold [\d.]+ \(setting: at most 10% wrong case matches on calibration incidents\)/);
    assert.match(text, /Measured on \d+ held-out generated incidents[^]*Baseline rule: [^]*Simulated incidents, not a real factory\./);
    assert.match(text, /Inferred from the evidence; not a confirmed cause\./);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no horizontal scroll');
    assert.doesNotMatch(text, /caused|because|root cause|→/i, 'no causal wording');

    await page.goto(similar + '/?view=incidents&event=' + encodeURIComponent(later));
    const other = page.locator('section.case-memory');
    await other.waitFor();
    const shown = await other.innerText();
    assert.match(shown, /Similar episode · no cause found last time/);
    assert.match(shown, /Restarted, no cause found/);
    assert.doesNotMatch(shown, /Matches case|Same pattern returned/);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no horizontal scroll');

    await page.goto(weak + '/?view=incidents&event=' + encodeURIComponent(weakIncident));
    const below = page.locator('section.case-memory');
    await below.waitFor();
    const said = await below.innerText();
    assert.match(await below.locator('.below-level').innerText(),
                 /^Case memory did not reach the 10% level: 31\.1% wrong \(best over ≥20 calibration pairs\)\. Case matches are not shown; similar episodes are shown as context only\.$/);
    assert.match(said, /Threshold [\d.]+ \(setting; did not reach the 10% level: 31\.1% wrong on calibration incidents\)/);
    assert.doesNotMatch(said, /Matches case|Same pattern returned|at most 10% wrong/);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no horizontal scroll');

    assert.deepEqual(errors, []);
    await page.close();
  }
  console.log('case memory check passed');
});
