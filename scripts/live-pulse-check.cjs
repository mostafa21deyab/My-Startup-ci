// Served Chromium check of the Live pulse (#86), run by tests/test_live_browser.py: one pulse on a real change of a
// machine's reported state or warning, never on a plain redraw; none with reduced motion. Real stored reports drive
// each change: the check asks for it by writing a step file, the test writes the reports into the evidence store,
// and the check waits for the board to show it. Arguments: a board with Pusher P1 and Case sealer S1 running and
// healthy, the steps directory, and the reduced-motion setting ("no-preference" or "reduce").
// Steps: "state" (the sealer reports it stopped), then "warning" (the pusher's strokes slow until an early warning
// opens).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {run} = require('./check-runner.cjs');

run(async (browser, [board, steps, reducedMotion]) => {
  const reduced = reducedMotion === 'reduce';
  const context = await browser.newContext({viewport: {width: 1440, height: 1000}, reducedMotion});
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.addInitScript(() => {
    window.pulses = {};
    document.addEventListener('animationstart', event => {
      const id = event.target.dataset && event.target.dataset.machine;
      if (event.animationName === 'pulse' && id) window.pulses[id] = (window.pulses[id] || 0) + 1;
    }, true);
  });
  // A poll of the board, in whatever language the header asks for (#96: ?lang=).
  const polls = async n => {
    for (let i = 0; i < n; i++) await page.waitForResponse(response => new URL(response.url()).pathname === '/api/live');
  };
  const pulses = () => page.evaluate(() => window.pulses);
  const ask = step => fs.writeFileSync(path.join(steps, step), '');
  await page.goto(board + '/live');
  await page.locator('.tile[data-machine="sealer-sim"][data-state="Running"]').waitFor();
  await page.locator('.tile[data-machine="pusher-sim"][data-state="Running"]').waitFor();
  await polls(3);
  assert.equal(await page.locator('.tile[data-warning]').count(), 0, 'no warning before the strokes slow');
  assert.deepEqual(await pulses(), {}, 'no pulse on the first draw or on unchanged redraws');

  ask('state');
  await page.locator('.tile[data-machine="sealer-sim"][data-state="Stopped"]').waitFor({timeout: 30000});
  await polls(2);
  const once = reduced ? {} : {'sealer-sim': 1};
  assert.deepEqual(await pulses(), once, 'one pulse on a state change' + (reduced ? ', none with reduced motion' : ''));

  ask('warning');
  await page.locator('.tile[data-machine="pusher-sim"][data-warning]').waitFor({timeout: 60000});
  await polls(2);
  assert.deepEqual(await pulses(), reduced ? {} : {...once, 'pusher-sim': 1}, 'one pulse on a new warning');
  assert.equal(await page.locator('.tile[data-machine="pusher-sim"]').getAttribute('data-state'), 'Running',
    'the warning is an inference: the pusher still reports running');
  assert.deepEqual(errors, []);
  await context.close();
  console.log('live pulse check passed (' + reducedMotion + ')');
});
