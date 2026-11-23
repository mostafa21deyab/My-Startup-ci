// Served Chromium check of who wrote the incident explanation (#54), run by tests/test_model_explanation.py.
// Arguments: a dashboard, one fault 104 incident episode on Pusher P1 (air leak) whose explanation run finished, and
// the path that ran: "model" (the local model's checked text is shown) or "fallback" (the template, with the reason).
const assert = require('node:assert/strict');
const {run} = require('./check-runner.cjs');
const {causal} = require('./page-guard.cjs');
run(async (browser, [base, incident, path]) => {
  for (const width of [1440, 390]) {
    const page = await browser.newPage({viewport: {width, height: 1000}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(`${base}/?view=incidents&event=${incident}`);
    const panel = page.locator('#incident-explanation');
    await panel.waitFor();
    const text = await panel.innerText();
    if (path === 'model') {
      assert.equal(await panel.getAttribute('data-writer'), 'model');
      assert.equal(await panel.getAttribute('data-path'), 'model_text');
      assert.equal(await panel.locator('.shown-path').innerText(), 'Model text');
      for (const shown of ['Worded by the local model',
                           'Check fitting P1-F2 on the Pusher P1: behind guard door 2.'])
        assert(text.includes(shown), shown + ' in ' + text);
    } else {
      assert.equal(await panel.getAttribute('data-writer'), 'template');
      assert.equal(await panel.getAttribute('data-path'), 'template_rejected');
      for (const shown of ['Written by a fixed template from the evidence pack', 'the local model\'s text was rejected by the check',
                           'fitting P1-F2: behind guard door 2 (Pusher P1).'])
        assert(text.includes(shown), shown + ' in ' + text);
      // The exact path name, with the reason (owner decision J8); never a bare "fallback".
      assert.match(await panel.locator('.shown-path').innerText(),
        /^Template \(model text rejected: numbers, units and IDs: not in the pack: 2345.*\)$/);
      // The rejected text itself is never shown, only why it was rejected.
      assert(!text.includes('It peaked at 2345 ms'), 'rejected model text hidden');
    }
    assert(!/fallback/i.test(await panel.locator('.shown-path').innerText()), 'no bare fallback label');
    // Same four sections and verbatim safety steps whichever path ran; no causal wording.
    assert.deepEqual(await panel.locator('h4').allInnerTexts(),
      ['What happened', 'Likely causes · confidence level 90% (setting)', 'Where to fix', 'Incident checklist']);
    assert.equal(await panel.locator('.sop-steps li.safety').count(), 2);
    assert.match(await panel.locator('.sop-steps li.safety').first().innerText(), /SICHERHEIT: Zelle am Hauptschalter/);
    assert.deepEqual(causal(text), [], 'no causal wording in the incident explanation');
    const box = await panel.boundingBox();
    assert(box.x >= 0 && box.x + box.width <= width + 0.5, 'explanation panel inside the page at ' + width + ' px');
    assert.deepEqual(errors, []);
    await page.close();
  }
});
