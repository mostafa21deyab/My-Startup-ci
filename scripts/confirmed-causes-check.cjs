// Served Chromium check of the confirmed cause on incident resolution, run by tests/test_confirmed_causes_browser.py.
// Arguments: a dashboard with one open fault 104 incident episode on Pusher P1, and that incident's id.
const assert = require('node:assert/strict');
const {run} = require('./check-runner.cjs');
run(async (browser, [base, incident]) => {
  const page = await browser.newPage({viewport: {width: 1440, height: 1000}});
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(`${base}/?view=incidents&event=${incident}`);
  await page.getByRole('button', {name: 'Save team response'}).waitFor();
  await page.getByRole('textbox', {name: 'Local actor label'}).fill('Technician Bo');

  // The cause fields belong to resolving: hidden while the status is open, offered once "resolved" is picked.
  const fields = page.locator('.confirmed-fields');
  assert.equal(await fields.isVisible(), false);
  await page.getByRole('combobox', {name: 'Team incident status'}).selectOption('resolved');
  await fields.waitFor();
  const choices = await fields.getByRole('checkbox').evaluateAll(boxes => boxes.map(box => box.parentElement.textContent));
  assert.deepEqual(choices, ['Pusher P1 · fitting leak', 'Pusher P1 · extended end sensor dead or shifted',
    'Pusher P1 · guide friction', 'Air line · compressor pressure drop', 'Pusher P1 · valve sticking', 'Other']);

  // Two causes (one known, one Other), the fix and the time taken.
  await page.getByRole('textbox', {name: 'Resolution outcome note'}).fill('Replaced the part; cell running');
  await page.getByRole('checkbox', {name: 'Pusher P1 · fitting leak'}).check();
  await page.getByRole('checkbox', {name: 'Other', exact: true}).check();
  await page.getByRole('textbox', {name: 'Other cause'}).fill('Tube chafed on the guard');
  await page.getByRole('textbox', {name: 'Fix'}).fill('Replaced fitting and tube');
  await page.getByRole('spinbutton', {name: 'Time taken (minutes)'}).fill('40');
  await page.getByRole('button', {name: 'Save team response'}).click();

  const panel = page.locator('#confirmed-cause');
  const current = page.locator('#confirmed-cause > .confirmed-records > li');
  await current.getByText('Pusher P1 · fitting leak').waitFor();
  let text = await current.innerText();
  for (const shown of ['Current', 'Other: Tube chafed on the guard', 'Fix: Replaced fitting and tube · 40 min', 'Technician Bo'])
    assert(text.includes(shown), shown + ' in ' + text);
  assert.equal(await fields.count(), 0, 'once recorded, a confirmed cause is changed only by a correction');

  // A correction is a new linked record; the original stays readable, marked as corrected.
  await page.getByRole('textbox', {name: 'Local actor label'}).fill('Planner Cy');
  await panel.getByText('Correct confirmed cause').click();
  await panel.getByRole('checkbox', {name: 'Air line · compressor pressure drop'}).check();
  await panel.getByRole('textbox', {name: 'Fix'}).fill('Serviced compressor');
  await panel.getByRole('spinbutton', {name: 'Time taken (minutes)'}).fill('90');
  await panel.getByRole('textbox', {name: 'Correction reason'}).fill('Leak test passed; header pressure was low');
  await panel.getByRole('button', {name: 'Save correction'}).click();

  await page.locator('#confirmed-cause').getByText('Earlier records (1)').waitFor();
  text = await current.innerText();
  for (const shown of ['Current', 'corrects #1', 'Air line · compressor pressure drop', 'Fix: Serviced compressor · 90 min',
                       'Reason: Leak test passed; header pressure was low', 'Planner Cy'])
    assert(text.includes(shown), shown + ' in ' + text);
  assert(!text.includes('fitting leak'));
  await page.locator('#confirmed-cause').getByText('Earlier records (1)').click();
  const original = await page.locator('#confirmed-cause details .confirmed-records > li').innerText();
  for (const shown of ['Corrected by #2', 'Pusher P1 · fitting leak', 'Technician Bo'])
    assert(original.includes(shown), shown + ' in ' + original);
  assert.deepEqual(errors, []);
});
