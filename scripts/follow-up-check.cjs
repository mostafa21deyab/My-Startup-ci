// Served Chromium check of follow-up questions (#56), run by tests/test_follow_up.py.
// Arguments: a dashboard, one fault 104 incident episode on Pusher P1 (air leak) with its evidence pack, and the
// path the fake local model takes: "model" (grounded answers) or "fallback" (every answer invents 2345 ms).
const assert = require('node:assert/strict');
const {run} = require('./check-runner.cjs');
const {causal} = require('./page-guard.cjs');
run(async (browser, [base, incident, path]) => {
  for (const width of [1440, 390]) {
    const page = await browser.newPage({viewport: {width, height: 1000}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(`${base}/?view=incidents&event=${incident}`);
    const panel = page.locator('#follow-up-questions');
    await panel.waitFor();
    // Three suggested questions from the evidence pack, each one click.
    const suggested = panel.locator('.suggested button');
    assert.deepEqual(await suggested.allInnerTexts(), ['How sure is the list of likely causes?',
      'How far was StrokeTime outside its healthy band?', 'What are the safety steps?']);
    const answers = () => page.locator('#follow-up-questions .follow-up-answer');
    const before = await answers().count();
    await suggested.nth(2).click();
    await page.waitForFunction(n => document.querySelectorAll('#follow-up-questions .follow-up-answer').length > n, before);
    const newest = answers().first();
    assert.equal(await newest.locator('h4').innerText(), 'What are the safety steps?');
    if (path === 'model') {
      assert.equal(await newest.getAttribute('data-answerer'), 'model');
      assert.equal(await newest.getAttribute('data-path'), 'model_answer');
      assert.equal(await newest.locator('.shown-path').innerText(), 'Model answer');
      // The safety steps exactly as approved, in the SOP's language.
      assert.equal(await newest.locator('.sop-steps li.safety').count(), 2);
      assert.match(await newest.locator('.sop-steps li.safety').first().innerText(), /SICHERHEIT: Zelle am Hauptschalter/);
      // A citation opens the signature-checked original report.
      await newest.locator('.citations button').first().click();
      await page.locator('#evidence-dialog[open]').waitFor();
      await page.keyboard.press('Escape');
    } else {
      assert.equal(await newest.getAttribute('data-answerer'), 'retrieval');
      assert.equal(await newest.getAttribute('data-path'), 'evidence_lines_rejected');
      // The exact path name, with the reason (owner decision J8); never a bare "fallback".
      assert.match(await newest.locator('.shown-path').innerText(),
        /^Evidence lines \(model answer rejected: numbers, units and IDs: not in the pack: 2345.*\)$/);
      assert(!(await newest.innerText()).includes('2345 ms.'), 'rejected model text hidden');
    }
    // A typed question the pack cannot answer: "not in the evidence".
    const count = await answers().count();
    await panel.locator('#follow-up-text').fill('What was the motor temperature?');
    await panel.locator('#follow-up-form button[type=submit]').click();
    await page.waitForFunction(n => document.querySelectorAll('#follow-up-questions .follow-up-answer').length > n, count);
    const refused = answers().first();
    assert.equal(await refused.getAttribute('data-status'), 'not_in_evidence');
    assert.equal(await refused.getAttribute('data-path'), 'not_in_evidence');
    assert.match(await refused.locator('.shown-path').innerText(), /^Not in the evidence/);
    for (const name of await panel.locator('.shown-path').allInnerTexts())
      assert(!/fallback/i.test(name), 'no bare fallback label: ' + name);
    const text = await panel.innerText();
    assert.deepEqual(causal(text), [], 'no causal wording in follow-up answers');
    const box = await panel.boundingBox();
    assert(box.x >= 0 && box.x + box.width <= width + 0.5, 'follow-up panel inside the page at ' + width + ' px');
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no horizontal scroll');
    assert.deepEqual(errors, []);
    await page.close();
  }
});
