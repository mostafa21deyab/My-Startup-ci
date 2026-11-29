// Served Chromium check of warning episodes (#75) in the Workspace (desktop and 390 px), run by
// tests/test_warning_episodes.py. Arguments: a dashboard with one open warning episode on Pusher P1 (evidence pack
// built, the fake local model and the likely-causes model on) and that episode's id. The Warnings list sits next to Incidents; the episode shows
// the forecast as an inference, its explanation (path named), follow-up questions and the close action.
const assert = require('node:assert/strict');
const {run} = require('./check-runner.cjs');
const {causal} = require('./page-guard.cjs');
run(async (browser, [base, episode]) => {
  for (const width of [1440, 390]) {
    const page = await browser.newPage({viewport: {width, height: 1000}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(`${base}/?view=warnings`);
    // The Warnings list, next to Incidents in the navigation.
    const item = page.locator(`.warning-item[data-event="${episode}"]`);
    await item.waitFor();
    const nav = page.locator('.sidebar nav [data-view="warnings"]');
    assert.equal(await nav.getAttribute('aria-current'), 'page');
    assert.match(await page.locator('.sidebar nav').textContent(), /Incidents[\s\S]*Warnings/);
    assert.match(await item.innerText(), /Early warning · may stop/);
    assert.match(await item.innerText(), /Forecast holds/);
    // The episode: a forecast, not a reported state.
    const detail = page.locator('#detail');
    await detail.locator('.warning-forecast').waitFor();
    assert.equal(await detail.locator('h2').innerText(), 'Early warning · may stop');
    assert.equal(await detail.locator('.warning-forecast').getAttribute('data-state'), 'holds');
    assert.match(await detail.locator('.warning-forecast').innerText(), /When it opened[\s\S]*Early warning · /i);
    assert.match(await detail.locator('.warning-forecast').innerText(), /not a reported state/);
    // No likely cause on a warning episode (spec #83), though the likely-causes model is on: no warning-time model
    // file, so no nearest-match rule either (#85). The page says why.
    assert.equal(await detail.locator('.likely-causes').count(), 0, 'no likely-causes section');
    assert.doesNotMatch(await detail.locator('.warning-forecast').innerText(), /Likely cause|SOP to plan/);
    assert.match(await detail.locator('.likely-causes-off p').innerText(), /^No likely cause named at warning time: no warning-time model file is loaded, so the nearest-match rule is unavailable too/);
    // Its explanation, before the stop, with the path that wrote it named exactly.
    const explained = detail.locator('#incident-explanation');
    await explained.waitFor();
    assert.equal(await explained.locator('h3').first().innerText(), 'Warning explanation');
    assert.equal(await explained.locator('.shown-path').innerText(), 'Template');
    assert.match(await explained.locator('[data-section="what-happened"] li p').first().innerText(),
      /^Pusher P1 may stop within 8 h: the early warning forecasts timeouts\./);
    const explainedCauses = await explained.locator('[data-section="likely-causes"] li p').allInnerTexts();
    assert.equal(explainedCauses.length, 1);
    assert.match(explainedCauses[0], /^This explanation names no likely cause\./);
    // Follow-up questions on the warning's own evidence pack.
    const panel = detail.locator('#follow-up-questions');
    const suggested = panel.locator('.suggested button');
    assert((await suggested.allInnerTexts()).includes('When could it stop?'));
    const answers = () => page.locator('#follow-up-questions .follow-up-answer');
    const before = await answers().count();
    await panel.locator('.suggested button', {hasText: 'When could it stop?'}).click();
    await page.waitForFunction(n => document.querySelectorAll('#follow-up-questions .follow-up-answer').length > n, before);
    const newest = answers().first();
    assert.equal(await newest.getAttribute('data-path'), 'model_answer');
    assert.equal(await newest.locator('.shown-path').innerText(), 'Model answer');
    assert.deepEqual(causal(await detail.innerText()), [], 'no causal wording on the warning episode');
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no horizontal scroll');
    assert.deepEqual(errors, []);
    await page.close();
  }
  // The close action: one of five outcomes, chosen by a person. Other needs a note; then the episode shows the outcome.
  const page = await browser.newPage({viewport: {width: 1440, height: 1000}});
  await page.goto(`${base}/?view=warnings&event=${episode}`);
  const form = page.locator('#close-warning-form');
  await form.waitFor();
  await page.locator('#actor').fill('Technician Bo');
  // The five close outcomes (spec #83), in order, each with its label.
  const offered = await form.locator('input[name="outcome"]').evaluateAll(inputs => inputs.map(input => [input.value, input.parentElement.innerText.trim()]));
  assert.deepEqual(offered, [['fixed', 'Fixed'], ['false_warning', 'False warning'], ['sensor_issue', 'Sensor issue'],
    ['change_of_operation', 'Change of operation'], ['other', 'Other']]);
  await form.locator('input[name="outcome"][value="fixed"]').check();
  assert.equal(await form.locator('[data-when-fixed]').isHidden(), false, 'a fixed warning asks for its cause');
  await form.locator('input[name="outcome"][value="other"]').check();
  await form.locator('button[type="submit"]').click();
  await page.locator('#error').waitFor({state: 'visible'});
  assert.match(await page.locator('#error').innerText(), /Other needs a note/);
  // The same refusal in German for a German viewer (review of spec #83): the server words it from `?lang=`.
  const switchTo = async lang => {
    await page.locator(`header .lang-switch [data-lang="${lang}"]`).click();
    await page.waitForFunction(l => document.documentElement.lang === l, lang);
    // The form is drawn again in the new language once the server's words arrive: act on that one, not the old.
    await form.locator('label', {hasText: lang === 'de' ? 'Sonstiges' : 'Other'}).first().waitFor();
    await form.locator('input[name="outcome"][value="other"]').check();
    if (!await page.locator('#actor').inputValue()) await page.locator('#actor').fill('Technician Bo');
  };
  await switchTo('de');
  await form.locator('button[type="submit"]').click();
  await page.waitForFunction(() => /Sonstiges braucht eine Notiz/.test(document.getElementById('error').innerText),
                             null, {timeout: 10000}).catch(async () => {
    throw new Error('German refusal not shown: ' + await page.locator('#error').innerText());
  });
  await switchTo('en');
  await form.locator('textarea[name="note"]').fill('Line stopped for a changeover');
  await form.locator('button[type="submit"]').click();
  const outcome = page.locator('#warning-outcome');
  await outcome.waitFor();
  assert.equal(await outcome.getAttribute('data-outcome'), 'other');
  assert.match(await outcome.textContent(), /Closed by Technician Bo[\s\S]*Other[\s\S]*Line stopped for a changeover/);
  assert.match(await page.locator(`.warning-item[data-event="${episode}"]`).innerText(), /closed/);
  await page.close();
  console.log('warnings check passed');
});
