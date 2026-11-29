// Served Chromium check of the rest of the Workspace in the concept design (#101), run by
// tests/test_workspace_concept_2_browser.py: agents (model workers, detection and automatic investigation, a model
// report and a failed run), plans, checklists and recorded source events. The shared header and the concept tokens
// in both themes, the colour rule, safety steps bold with a thick neutral edge and a '⚠ Safety' label, errors neutral
// with an icon and the word 'Error', the EN/DE switch changing every word of these views without a reload, 44 px
// targets and no horizontal scroll at 390 px, and no request leaving the machine.
// Arguments: a dashboard; the line-a fault (its procedure applies, its run completed with a report proposing the
// safety step); the line-b fault (no procedure, its run failed).
const assert = require('node:assert/strict');
const {run} = require('./check-runner.cjs');
const {open, header, themes, local, fits} = require('./concept-page.cjs');
const {ready, colourRule, inBoth, safetyMarked, errorShown} = require('./workspace-page.cjs');

// Words of these views the page itself writes: none may be left in English with DE.
const ENGLISH = ['Investigation agent', 'Model workers', 'Detection & automatic investigation', 'Watch new collected',
  'Save watch settings', 'Model report', 'Evidence-linked findings', 'Suggested approved-source steps', 'Read activity',
  'Evidence constraints', 'Shared checklist', 'Save step', 'Team activity', 'Create shared checklist',
  'Review applicable approved sources', 'Review task', 'Recorded imports', 'Event log', 'Likely explanation',
  'Missing evidence', 'Next action', 'No runs', 'steps complete', ' rounds · ', 'Safety', 'Error', 'Running'];

async function badge(panel) {
  return panel.locator('.section-label .badge').first().innerText();
}

async function english(page, at, planned, unplanned) {
  // Agents: the model workers, the detection settings, and the line-a run's model report, the safety step it
  // proposed marked as such.
  const workers = page.locator('#model-workers');
  assert.match(await workers.innerText(), /Model workers[\s\S]*Healthy baseline bands[\s\S]*Running/);
  assert.equal(await page.locator('.watch-controls h2').innerText(), 'Detection & automatic investigation');
  const panel = page.locator('#investigation-panel');
  await panel.getByRole('heading', {name: 'Model report', exact: true}).waitFor();
  assert.equal(await badge(panel), 'completed');
  await panel.getByText('Suggested approved-source steps · 1', {exact: true}).click();
  await safetyMarked(panel.locator('.proposed-steps'), 'Safety', 'a proposed step');
  // The failed run: neutral, its icon and the word Error before the reason.
  await page.goto(at('agents', unplanned));
  await ready(page);
  await errorShown(panel.locator('.error-line'), 'Error', /Local model HTTP request failed/, 'a failed run');
  assert.equal(await badge(panel), 'failed');
  // Plans: the approved source to review, its safety step marked; line-b has no procedure.
  await page.goto(at('plans', planned));
  await ready(page);
  await page.getByText('Read source instructions & applicability').click();
  await safetyMarked(page.locator('.source-steps'), 'Safety', 'a source step');
  await inBoth(page, theme => colourRule(page, theme + ' source review'));
  await fits(page);
  await page.goto(at('plans', unplanned));
  await ready(page);
  await page.getByRole('heading', {name: 'Review task for the response team'}).waitFor();
  // Recorded source events: the view is named after the glossary term 'Recorded import' (owner, 2026-11-29).
  await page.goto(at('recorded'));
  await ready(page);
  assert.equal(await page.locator('#workspace .intro h1').innerText(), 'Recorded imports');
  assert.equal(await page.locator('#view-name').innerText(), 'Recorded imports');
  await page.getByRole('heading', {name: 'Event log', exact: true}).waitFor();
}

// The shared checklist from the approved source: no label yet is an error; then its safety step marked.
async function checklist(page, at, planned) {
  await page.goto(at('plans', planned));
  await ready(page);
  await page.locator('#actor').fill('');
  await page.getByRole('button', {name: 'Create shared checklist'}).click();
  await errorShown(page.locator('#error'), 'Error', /Enter your local actor label/, 'the page error');
  await inBoth(page, theme => colourRule(page, theme + ' page error'));
  await page.locator('#actor').fill('Operator Ada');
  await page.getByRole('button', {name: 'Create shared checklist'}).click();
  await page.getByRole('heading', {name: 'Shared checklist', exact: true}).waitFor();
  await safetyMarked(page.locator('.checklist-steps'), 'Safety', 'a checklist step');
  await page.getByRole('combobox', {name: 'State for lock-out', exact: true}).selectOption('complete');
  await page.locator('form[data-step="lock-out"]').getByRole('button').click();
  await page.waitForFunction(() => document.querySelector('.procedure-card')?.textContent.includes('Checklist version 2'));
}

async function german(page, at, planned, unplanned, requests, pages) {
  await page.locator('.lang-switch [data-lang="de"]').click();
  await page.waitForFunction(() => document.documentElement.lang === 'de');
  const titles = {agents: 'Untersuchungsagent', plans: 'Reaktionspläne zu Störungen',
                  checklists: 'Gemeinsame Checklisten zu Störungen', recorded: 'Importierte Aufzeichnungen'};
  for (const [view, id] of pages) {
    await page.goto(at(view, id));
    await ready(page);
    await page.waitForFunction(text => document.querySelector('#workspace .intro h1')?.innerText === text, titles[view]);
    if (view === 'recorded') assert.equal(await page.locator('#view-name').innerText(), titles.recorded);
    const shown = await page.locator('#content').innerText();
    for (const words of ENGLISH) assert(!shown.includes(words), `"${words}" left in English on ${view}: ${shown}`);
  }
  await page.goto(at('agents', planned));
  await ready(page);
  const panel = page.locator('#investigation-panel');
  assert.equal(await page.locator('.watch-controls h2').innerText(), 'Erkennung & automatische Untersuchung');
  assert.match(await page.locator('#model-workers').innerText(), /Modellschichten[\s\S]*Läuft/);
  assert.equal(await badge(panel), 'abgeschlossen');
  await panel.getByText('Vorgeschlagene Schritte aus freigegebener Quelle · 1', {exact: true}).click();
  await safetyMarked(panel.locator('.proposed-steps'), 'Sicherheit', 'a proposed step, DE');
  await page.goto(at('agents', unplanned));
  await ready(page);
  await errorShown(panel.locator('.error-line'), 'Fehler', /./, 'a failed run, DE');
  assert.equal(await badge(panel), 'fehlgeschlagen');
  await page.goto(at('checklists', planned));
  await ready(page);
  await safetyMarked(page.locator('.checklist-steps'), 'Sicherheit', 'a checklist step, DE');
  assert.deepEqual(await page.locator('form[data-step="lock-out"] option').allInnerTexts(), ['Ausstehend', 'In Arbeit', 'Erledigt']);
  // The server's words follow the switch too: each route was asked in German.
  for (const route of ['/api/agents?', '/api/workspace?', '/api/incidents/' + planned + '?'])
    assert(requests.some(r => r.includes(route) && r.includes('lang=de')), route + ' asked with lang=de');
  await page.locator('.lang-switch [data-lang="en"]').click();
  await page.waitForFunction(() => document.documentElement.lang === 'en');
}

run(async (browser, [base, planned, unplanned]) => {
  const at = (view, id) => base + '/?view=' + view + (id ? '&event=' + id : '');
  const {context, page, errors, requests} = await open(browser, at('agents', planned), {width: 1440, height: 1000});
  await ready(page);
  await header(page);
  await themes(page, '.sidebar', () => ready(page));
  await english(page, at, planned, unplanned);
  await checklist(page, at, planned);
  const pages = [['agents', planned], ['agents', unplanned], ['plans', planned], ['plans', unplanned],
                 ['checklists', planned], ['recorded', null]];
  for (const viewport of [{width: 1440, height: 1000}, {width: 390, height: 844}]) {
    await page.setViewportSize(viewport);
    for (const [view, id] of pages) {
      await page.goto(at(view, id));
      await ready(page);
      await inBoth(page, theme => colourRule(page, theme + ' ' + view + ' ' + viewport.width));
      await fits(page);
    }
  }
  await page.setViewportSize({width: 1440, height: 1000});
  await german(page, at, planned, unplanned, requests, pages);
  local(base, requests);
  assert.deepEqual(errors, []);
  await context.close();
  console.log('workspace concept check passed: agents, plans, checklists, recorded');
});
