// Served Chromium check of the Workspace in the concept design (#100), run by tests/test_workspace_concept_browser.py:
// the shared header with its switches, the concept tokens in both themes, the colour rule (amber only for warnings,
// red only for faults, blue for model output), the EN/DE switch changing every word of these views without a
// reload, 44 px targets and no horizontal scroll at 390 px, and no request leaving the machine.
// Arguments: a dashboard, then either
//   "warning" <id>: one open warning episode on Pusher P1 (no stop yet);
//   "incident" <id>: that record after the station stopped on fault 104, now the incident episode.
const assert = require('node:assert/strict');
const {run} = require('./check-runner.cjs');
const {open, header, themes, local, fits} = require('./concept-page.cjs');
const {amber, red, hueChroma} = require('./colours.cjs');

const VIEWS = ['overview', 'incidents', 'warnings', 'notifications'];
const blue = rgb => { const {hue, chroma} = hueChroma(rgb); return chroma > 0.25 && hue >= 200 && hue <= 250; };

// The page has loaded the view: the workspace is shown and the selected record's detail (if any) has rendered.
async function ready(page) {
  await page.locator('#workspace:not([hidden])').waitFor();
  await page.waitForFunction(() => !document.querySelector('#detail > .empty[role="status"]'));
}

// Every amber is a warning's, every red a fault's: any element painted amber (text, fill or edge) sits in a
// warning's mark, any red in a fault's, any blue in model output (the shared header's own accents aside); the
// Inference tags are blue.
async function colourRule(page, theme) {
  const found = await page.evaluate(() => [...document.querySelectorAll('body *')].filter(n => n.getClientRects().length)
    .map(n => {
      const s = getComputedStyle(n), before = getComputedStyle(n, '::before'), colours = [s.color];
      if (s.backgroundColor !== 'rgba(0, 0, 0, 0)') colours.push(s.backgroundColor);
      for (const side of ['Top', 'Left'])
        if (parseFloat(s['border' + side + 'Width']) > 0 && s['border' + side + 'Style'] !== 'none') colours.push(s['border' + side + 'Color']);
      if (before.content !== 'none') colours.push(before.backgroundColor);
      return {what: n.tagName.toLowerCase() + '.' + n.className + ' "' + (n.textContent || '').trim().slice(0, 40) + '"',
              colours, warn: !!n.closest('.warn'), fault: !!n.closest('.fault'), model: !!n.closest('.model, header.top'),
              tag: n.matches('.badge.model') ? s.color : null};
    }));
  const problems = [];
  for (const node of found) {
    if (node.colours.some(amber) && !node.warn) problems.push('amber outside a warning: ' + node.what);
    if (node.colours.some(red) && !node.fault) problems.push('red outside a fault: ' + node.what);
    if (node.colours.some(blue) && !node.model) problems.push('blue outside model output: ' + node.what);
    if (node.tag && !blue(node.tag)) problems.push('model output not blue (' + node.tag + '): ' + node.what);
  }
  assert.equal(problems.join('\n'), '', 'colour rule, ' + theme);
  return found;
}

async function inBoth(page, check) {
  for (const theme of ['dark', 'light']) {
    if (await page.evaluate(() => document.documentElement.dataset.theme) !== theme) await page.locator('.theme-switch').click();
    await check(theme);
  }
}

async function german(page, base, mode, id) {
  // EN/DE in the shared header: every word of the view changes at once, server words too, and the pick is kept.
  await page.locator('.lang-switch [data-lang="de"]').click();
  await page.waitForFunction(() => document.documentElement.lang === 'de');
  const nav = page.locator('.sidebar nav');
  await page.waitForFunction(() => document.querySelector('.sidebar nav').innerText.includes('Übersicht'));
  assert.match(await nav.innerText(), /Übersicht[\s\S]*Störungen[\s\S]*Warnungen[\s\S]*Benachrichtigungen/);
  const title = mode === 'warning' ? 'Frühwarnung · Stillstand möglich' : 'Fehlercode 104 gemeldet';
  await page.waitForFunction(text => document.querySelector('#detail h2')?.innerText === text, title);
  const detail = await page.locator('#detail').innerText();
  assert.match(detail, /Schieber P1/, 'the machine by its German name');
  assert.doesNotMatch(detail, /Pusher P1/, 'no English machine name left');
  assert.match(await page.locator('#workspace .intro h1').innerText(), mode === 'warning' ? /^Warnepisoden$/ : /^Störungen des Teams$/);
  await page.reload();
  await ready(page);
  assert.equal(await page.evaluate(() => document.documentElement.lang), 'de', 'the pick is kept on this device');
  await page.waitForFunction(text => document.querySelector('#detail h2')?.innerText === text, title);
  // The overview and the notifications in German too.
  await page.goto(base + '/?view=overview');
  await page.locator('#overview-assets .source-card').first().waitFor();
  await page.waitForFunction(() => document.querySelector('#overview-assets').innerText.includes('Schieber P1'));
  assert.match(await page.locator('#workspace .intro h1').innerText(), /^Betriebsübersicht$/);
  assert.match(await page.locator('#overview-assets').innerText(), mode === 'warning' ? /Frühwarnung · / : /Störung gemeldet/);
  assert.doesNotMatch(await page.locator('#workspace').innerText(), /\b(Configured asset|Machine:|Collection:|Source identity)\b/);
  await page.goto(base + '/?view=notifications');
  await page.locator('#workspace .intro h1').waitFor();
  assert.match(await page.locator('#workspace .intro h1').innerText(), /^Benachrichtigungen$/);
  // Back to English for the next viewer of this browser.
  await page.locator('.lang-switch [data-lang="en"]').click();
  await page.waitForFunction(() => document.documentElement.lang === 'en');
  await page.goto(base + '/?view=' + (mode === 'warning' ? 'warnings' : 'incidents') + '&event=' + id);
  await ready(page);
}

run(async (browser, [base, mode, id]) => {
  const view = mode === 'warning' ? 'warnings' : 'incidents';
  const record = base + '/?view=' + view + '&event=' + id;
  const {context, page, errors, requests} = await open(browser, record, {width: 1440, height: 1000});
  await ready(page);
  await header(page);
  assert.equal(await page.locator('header.top .nav a[aria-current="page"]').getAttribute('href'), '/?view=incidents');
  assert.equal(await page.locator('header.top .tag').count(), 0, 'the Workspace is not read-only: no read-only tag');
  await themes(page, '.sidebar', () => ready(page));

  // The record's state mark, in both themes: a warning amber, a fault red with "!".
  await inBoth(page, async theme => {
    const mark = page.locator(mode === 'warning' ? '#detail .identity .pill.warn' : '#detail .identity .pill.fault');
    await mark.waitFor();
    const colour = await mark.evaluate(n => getComputedStyle(n).color);
    assert(mode === 'warning' ? amber(colour) : red(colour), mode + ' mark colour ' + colour + ' (' + theme + ')');
    if (mode === 'incident') assert.match(await mark.innerText(), /!/, 'a fault mark says "!"');
    const item = page.locator(`#event-list [data-event="${id}"] .pill`).first();
    const listed = await item.evaluate(n => getComputedStyle(n).color);
    assert(mode === 'warning' ? amber(listed) : red(listed), 'the inbox item is marked the same (' + theme + ')');
    const found = await colourRule(page, theme);
    assert(found.some(n => n.tag), 'the Inference tags are shown');
  });

  for (const viewport of [{width: 1440, height: 1000}, {width: 390, height: 844}]) {
    await page.setViewportSize(viewport);
    for (const name of VIEWS) {
      await page.goto(base + '/?view=' + name + (name === view ? '&event=' + id : ''));
      await ready(page);
      await inBoth(page, theme => colourRule(page, theme + ' ' + name + ' ' + viewport.width));
      await fits(page);
    }
  }
  await page.setViewportSize({width: 1440, height: 1000});
  await page.goto(record);
  await ready(page);
  await german(page, base, mode, id);
  local(base, requests);
  assert.deepEqual(errors, []);
  await context.close();
  console.log('workspace concept check passed: ' + mode);
});
