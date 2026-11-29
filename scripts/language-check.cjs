// Served Chromium check of the EN/DE language switch (#55), run by tests/test_language_switch.py.
// Arguments: a dashboard whose site default language is German, and one fault 104 incident episode on Pusher P1 (air
// leak) whose explanation the local model wrote in German (the site language, live); English is worded on the
// viewer's request (#59): English non-safety steps phrased from the German SOP; safety steps only in its approved
// German wording, spec story 33.
const assert = require('node:assert/strict');
const {run} = require('./check-runner.cjs');
const {causal} = require('./page-guard.cjs');

async function panelFacts(panel) {
  return {lang: await panel.getAttribute('lang'), text: await panel.innerText(),
          citations: await panel.locator('.citations button').allInnerTexts(),
          safety: await panel.locator('.sop-steps li.safety').count(),
          // the code-owned safety label, without its '⚠' icon (owner, 2026-11-28)
          labels: (await panel.locator('.sop-steps li.safety .safety-label').allInnerTexts()).map(l => l.replace(/^⚠\uFE0E?\s/, '')),
          safetyText: await panel.locator('.sop-steps li.safety > p').allInnerTexts(),
          safetyLang: await panel.locator('.sop-steps li.safety > p').evaluateAll(
            nodes => nodes.map(node => node.closest('[lang]').getAttribute('lang')))};
}

run(async (browser, [base, incident]) => {
  for (const width of [1440, 390]) {
    // A new viewer (a fresh browser context): the site default, German, applies first.
    const page = await browser.newPage({viewport: {width, height: 1000}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(`${base}/?view=incidents&event=${incident}`);
    const panel = page.locator('#incident-explanation');
    await panel.waitFor();
    // The shared header's EN/DE switch (#95, #100).
    const de = page.locator('.lang-switch [data-lang="de"]'), en = page.locator('.lang-switch [data-lang="en"]');
    assert.equal(await de.getAttribute('aria-pressed'), 'true');
    assert.equal(await en.getAttribute('aria-pressed'), 'false');
    const german = await panelFacts(panel);
    assert.equal(german.lang, 'de');
    assert.equal(await panel.locator('.shown-path').innerText(), 'Modelltext');
    for (const shown of ['Erklärung zur Störung',
                         'Prüfen Sie Verschraubung P1-F2 am Schieber P1: hinter Schutztür 2.', 'eingestellt: 90 %',
                         'SICHERHEIT: Zelle am Hauptschalter'])
      assert(german.text.includes(shown), shown + ' in ' + german.text);
    assert(german.labels.length > 0 && german.labels.every(label => label === 'Sicherheit'), german.labels.join());
    assert.match(german.text, /\d+,\d+ ms/, 'German decimal comma');

    // Switch to English in the header: the same incident, the same facts, in English. The run worded only the
    // site's language (#59); English is worded on request (first width only; then it is kept).
    await en.click();
    await page.locator('#incident-explanation[lang="en"]').waitFor();
    assert.equal(await en.getAttribute('aria-pressed'), 'true');
    const ask = page.locator('#incident-explanation [data-word-language="en"]');
    if (width === 1440) {
      await ask.waitFor();
      assert.equal(await page.locator('#incident-explanation').getAttribute('data-writer'), 'template');
      assert((await page.locator('#incident-explanation .word-request').innerText()).includes(
        'It words the site language live; other languages on request.'));
      const box = await ask.boundingBox();
      assert(box.height >= 44 && box.x + box.width <= width + 0.5, 'request target ' + JSON.stringify(box));
      await ask.click();
      await page.locator('#incident-explanation[lang="en"][data-writer="model"]').waitFor({timeout: 15000});
    }
    assert.equal(await ask.count(), 0, 'no request button once worded');
    const english = await panelFacts(page.locator('#incident-explanation'));
    for (const shown of ['Incident explanation', 'Check fitting P1-F2 on the Pusher P1: behind guard door 2.',
                         'configured: 90%', 'Check the fitting on the cylinder supply line'])
      assert(english.text.includes(shown), shown + ' in ' + english.text);
    assert(!english.text.includes('Prüfen Sie'), 'no German model text in English');
    assert.match(english.text, /\d+\.\d+ ms/, 'English decimal point');
    // Same citations in both languages. Safety steps: only the SOP's approved German wording, word for word, the
    // same text as the German view, never model-phrased, with a code-owned label.
    assert.deepEqual(english.citations.slice().sort(), german.citations.slice().sort());
    assert.equal(english.safety, german.safety);
    assert.deepEqual(english.safetyText, german.safetyText);
    assert(english.safetyText[0].startsWith('SICHERHEIT: Zelle am Hauptschalter'), english.safetyText[0]);
    assert(!english.text.includes('SAFETY: Stop the cell'), 'no model-phrased safety step');
    assert.deepEqual(english.safetyLang, english.safetyText.map(() => 'de'));
    assert.deepEqual(english.labels, english.safetyText.map(() => 'Safety — approved wording (German)'));
    assert.deepEqual(causal(english.text), []);
    assert.deepEqual(causal(german.text), []);

    // The pick is this viewer's: it survives a reload; another viewer still gets the site default.
    await page.reload();
    await page.locator('#incident-explanation[lang="en"]').waitFor();
    const other = await browser.newPage({viewport: {width, height: 1000}});
    await other.goto(`${base}/?view=incidents&event=${incident}`);
    await other.locator('#incident-explanation[lang="de"]').waitFor();
    await other.close();

    // The switch fits the header at this width: 44 px targets, visible focus, no horizontal page scroll.
    for (const button of [de, en]) {
      const box = await button.boundingBox();
      assert(box.width >= 44 && box.height >= 44, 'switch target ' + JSON.stringify(box));
      assert(box.x >= 0 && box.x + box.width <= width + 0.5, 'switch inside the page at ' + width);
    }
    await de.focus();
    assert.notEqual(await de.evaluate(node => getComputedStyle(node).outlineStyle), 'none', 'focus ring');
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'no horizontal scroll');
    assert.deepEqual(errors, []);
    await page.close();
  }
});
