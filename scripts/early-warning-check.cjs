// Served Chromium check of the early warning (#57) on the Live tile, the overview asset card and the incident
// episode (desktop and 390 px), run by tests/test_early_warning_browser.py. Arguments: a slowing board (strokes
// rising, no fault yet), a faulted board (the same strokes, then fault 104), the faulted board's incident id and the
// slowing board's warning episode id (#75: the tile's warning links to it).
const assert = require('node:assert/strict');
const {guard} = require('./page-guard.cjs');
const {run} = require('./check-runner.cjs');
const {amber, hueChroma} = require('./colours.cjs');
// Owner decision Q3: the straight-line estimate is the headline; Chronos beside it, its chance marked not calibrated.
const LABEL = /^Early warning · timeouts in ~\d+(\.\d)? h on the straight-line trend$/;
// The signal-only gate (review S1/S2): the straight line's path chance, Chronos's path-chance bounds.
const DETAIL = /^Straight-line trend over the last 4 h: ~\d+(\.\d)? h, chance of a timeout at any point within 8 h: \d+% \(bootstrapped residuals, not calibrated\) · beside it, for comparison: Chronos median ~\d+(\.\d)? h \(10–90%: .+\), chance of a timeout at any point \(bounds from its quantiles\) within 4 h: [<≥]?\d+(–[<≥]?\d+)?%, within 8 h: [<≥]?\d+(–[<≥]?\d+)?% \(Chronos forecast, not calibrated\)$/;
run(async (browser, [slowing, faulted, incident, episode]) => {
  for (const viewport of [{width: 1440, height: 1000}, {width: 390, height: 844}]) {
    const page = await browser.newPage({viewport});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));

    await page.goto(slowing + '/live');
    const tile = page.locator('.tile[data-machine="pusher-sim"]');
    await tile.locator('.t-warn').waitFor();
    assert.equal(await tile.getAttribute('data-state'), 'Running', 'a warning is not a fault');
    // Colour rule (#95, as in the concept), in both themes: a warned card has an amber edge and an amber callout
    // bubble under it (beside it in one column on a phone); its pill is amber and still says Running, with the
    // warning's words.
    for (const theme of ['dark', 'light']) {
      if (await page.evaluate(() => document.documentElement.dataset.theme) !== theme) {
        await page.locator('header .theme-switch').click();
      }
      const look = await tile.evaluate(node => {
        const callout = node.querySelector('.callout'), pill = node.querySelector('.t-row .pill');
        return {edge: getComputedStyle(node).borderTopColor, callout: getComputedStyle(callout).borderTopColor,
                fill: getComputedStyle(callout).backgroundColor, pill: getComputedStyle(pill).color,
                dot: getComputedStyle(pill, '::before').backgroundColor, word: pill.textContent,
                below: callout.getBoundingClientRect().top - node.querySelector('.t-row').getBoundingClientRect().bottom,
                cardBottom: node.getBoundingClientRect().bottom, calloutTop: callout.getBoundingClientRect().top};
      });
      assert(amber(look.edge) && amber(look.callout) && amber(look.pill) && amber(look.dot),
             'a warning card, its callout and its pill are amber (' + theme + '), got ' + JSON.stringify(look));
      const fill = hueChroma(look.fill);  // the concept's amber tint: dark, so its chroma is low
      assert(fill.chroma > 0.05 && fill.hue >= 28 && fill.hue <= 50, 'the callout is an amber bubble, got ' + look.fill);
      assert.match(look.word, /^Running · early warning$/, 'the pill keeps the reported state with the warning');
      assert(look.below > 0, 'the callout sits under the card\'s state');
      if (viewport.width > 900) assert(look.calloutTop >= look.cardBottom, 'the callout hangs under the card: ' + JSON.stringify(look));
      if (viewport.width > 900) {
        // The row keeps room for the callout: nothing below it is covered.
        const next = await page.evaluate(() => {
          const callout = document.querySelector('.tile[data-warning] .callout').getBoundingClientRect();
          const after = [...document.querySelectorAll('#panels, .foot, .area + .area')]
            .filter(n => n.getClientRects().length).map(n => n.getBoundingClientRect().top);
          return {bottom: callout.bottom, after: Math.min(...after)};
        });
        assert(next.after >= next.bottom, 'nothing under the callout is covered: ' + JSON.stringify(next));
      }
    }
    // The callout shows the short form (#98); its full text, label then detail then the inference, opens on demand.
    assert.match(await tile.locator('.t-warn').innerText(), /^Timeouts in ~\d+(\.\d)? h \(straight line\)$/);
    await tile.locator('[data-role="warn-more"]').click();
    const full = (await tile.locator('.c-full p').allInnerTexts());
    assert.match(full[0], LABEL);
    assert.match(full[1], DETAIL);
    assert.match(full[full.length - 1], /^Inference: forecast of the stroke times by .*not a reported state$/);
    await tile.locator('[data-role="warn-more"]').click();
    // The tile's warning links to its warning episode in the workspace (#75).
    const link = tile.locator('a.t-warn-episode');
    await link.waitFor();
    assert.equal(await link.getAttribute('href'), '/?view=warnings&event=' + episode);
    await guard(page);
    await link.click();
    await page.waitForURL(/\/\?view=warnings&event=/);
    await page.locator('.warning-forecast').waitFor();
    assert.equal(await page.locator('#detail h2').innerText(), 'Early warning · may stop');
    await page.goto(slowing + '/live');

    await page.goto(slowing + '/?view=overview');
    const card = page.locator('.asset-warning');
    await card.waitFor();
    assert.match(await card.locator('.early-warning').innerText(), LABEL);
    assert.match(await card.getAttribute('title'), /^Inference: /);
    assert.match(await page.locator('.data-availability').textContent(), /Early warning runs: 1 early warning · straight-line trend and Chronos/);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no horizontal scroll');

    await page.goto(faulted + '/?view=incidents&event=' + encodeURIComponent(incident));
    const section = page.locator('section.early-warning-section');
    await section.waitFor();
    const text = await section.innerText();
    assert.match(text, /Early warning before this incident · /);
    assert.match(text, /straight-line trend · \d+(\.\d)? h ahead · /);
    assert.match(text, /fake forecaster · \d+(\.\d)? h ahead · /);
    assert(text.indexOf('straight-line trend · ') < text.indexOf('fake forecaster · '), 'the straight line first');
    assert.match(text, /Chronos forecast \(comparison\) · timeouts likely .*\(Chronos forecast, not calibrated\)/);
    assert.match(text, /Inference/);
    assert.match(text, /not a reported state/);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'no horizontal scroll');

    assert.deepEqual(errors, []);
    await page.close();
  }
  console.log('early warning check passed');
});
