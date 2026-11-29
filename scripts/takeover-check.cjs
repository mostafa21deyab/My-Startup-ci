// Served Chromium check of a stop after a warning (#87, ADR 0008) in the Workspace (desktop and 390 px), run by
// tests/test_stop_takeover.py. Arguments: a dashboard, then either
//   "takeover" <id>: a warning episode on Pusher P1 that became the incident episode when the station stopped (its
//     stop pack built, one question asked before the stop, the fake local model on);
//   "closed" <incident id> <warning id>: a stop that refers back to a warning episode closed as false warning.
const assert = require('node:assert/strict');
const {run} = require('./check-runner.cjs');
const {causal} = require('./page-guard.cjs');

async function takeover(browser, base, id) {
  for (const width of [1440, 390]) {
    const page = await browser.newPage({viewport: {width, height: 1000}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    // The warning episode's old link opens the record where it is now: the incident episode.
    await page.goto(`${base}/?view=warnings&event=${id}`);
    const detail = page.locator('#detail');
    await detail.locator('#stop-takeover').waitFor();
    assert.equal(new URL(page.url()).searchParams.get('view'), 'incidents');
    assert.equal(await detail.locator('h2').innerText(), 'Fault code 104 reported');
    // Warned N h ahead, and both anchors labelled apart: the warning an inference, the fault report an observation.
    assert.match(await detail.locator('#stop-takeover h3').innerText(), /^Warned \d+(\.\d)? h ahead$/);
    assert.match(await detail.locator('[data-anchor="warning"]').innerText(), /Warning anchor · early warning \(inference, not a reported state\)[\s\S]*Inference/);
    assert.match(await detail.locator('[data-anchor="stop"]').innerText(), /Stop anchor · fault report \(observation\)[\s\S]*Observation/);
    // The explanation rewritten from the stop pack; the earlier one kept, marked "before the stop".
    const now = detail.locator('#incident-explanation');
    assert.equal(await now.locator('h3').first().innerText(), 'Incident explanation');
    assert.match(await now.locator('[data-section="what-happened"] li p').first().innerText(), /^Pusher P1 reported fault code 104\./);
    const earlier = detail.locator('#before-stop-explanation');
    assert.equal(await earlier.locator('h3').first().innerText(), 'Warning explanation');
    assert.match(await earlier.locator('.section-label').innerText(), /Before the stop/);
    assert.match(await earlier.locator('[data-section="what-happened"] li p').first().innerText(), /^Pusher P1 may stop within 8 h/);
    // The question asked before the stop stays in the thread, marked.
    const answers = () => page.locator('#follow-up-questions .follow-up-answer');
    const marked = page.locator('#follow-up-questions .follow-up-answer[data-before-stop="true"]');
    assert.equal(await marked.count(), 1);
    assert.match(await marked.innerText(), /When could it stop\?[\s\S]*Asked before the stop/);
    for (const part of ['#stop-takeover', '#incident-explanation', '#before-stop-explanation', '#follow-up-questions'])
      assert.deepEqual(causal(await detail.locator(part).innerText()), [], `no causal wording in ${part}`);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no horizontal scroll');
    if (width === 1440) {
      // The chat continues on the stop pack: a new question, not marked.
      const before = await answers().count();
      await page.locator('#follow-up-questions .suggested button', {hasText: 'What fault code was reported?'}).click();
      await page.waitForFunction(n => document.querySelectorAll('#follow-up-questions .follow-up-answer').length > n, before);
      assert.equal(await answers().first().getAttribute('data-before-stop'), 'false');
      assert.equal(await answers().first().locator('.asked-before-stop').count(), 0);
      assert.equal(await page.locator('#follow-up-questions .follow-up-answer[data-before-stop="true"]').count(), 1);
    }
    // Listed with the incidents, not the warnings.
    await page.goto(`${base}/?view=warnings`);
    await page.locator('#event-list').waitFor();
    assert.equal(await page.locator(`.warning-item[data-event="${id}"]`).count(), 0);
    assert.deepEqual(errors, []);
    await page.close();
  }
}

async function closed(browser, base, id, warning) {
  const page = await browser.newPage({viewport: {width: 1440, height: 1000}});
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(`${base}/?view=incidents&event=${id}`);
  const back = page.locator('#detail #prior-warning');
  await back.waitFor();
  assert.equal(await back.getAttribute('data-outcome'), 'false_warning');
  assert.match(await back.locator('a').innerText(), /^A warning on this station was closed as False warning .* h earlier →$/);
  assert.equal(await page.locator('#detail #stop-takeover').count(), 0);
  assert.equal(await page.locator('#detail #before-stop-explanation').count(), 0);
  // It leads to the closed warning episode, still closed with its outcome.
  await back.locator('a').click();
  await page.locator('#warning-outcome').waitFor();
  assert.equal(new URL(page.url()).searchParams.get('event'), warning);
  assert.equal(await page.locator('#warning-outcome').getAttribute('data-outcome'), 'false_warning');
  assert.equal(await page.locator('#close-warning-form').count(), 0);
  assert.deepEqual(errors, []);
  await page.close();
}

run(async (browser, [base, mode, ...ids]) => {
  await (mode === 'takeover' ? takeover : closed)(browser, base, ...ids);
  console.log('takeover check passed');
});
