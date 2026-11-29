// Served Chromium check of the selected machine's panels on the Live board (#89), run by
// tests/test_brain_agent_panels.py. Four slots side by side under the machine row: Signals | Brain | Agent | Chat.
// Brain shows each model's output with its inference label, or names the model off; Agent lists the real steps of
// the selected episode, each ticked only when the API says it finished. The selection: the newest open episode's
// machine by default, a click pins, the URL hash keeps it, a new episode elsewhere never moves the view. Real stored
// reports and the fake local model drive each change: the check asks by writing a step file. Arguments: a board
// with Pusher P1 warned (its warning episode open) and Case sealer S1 running, and the steps directory. Steps:
// "release" (the held fake model answers), "fault" (the sealer reports fault 104, a newer incident episode).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {guard} = require('./page-guard.cjs');
const {run} = require('./check-runner.cjs');

const PUSHER = '.tile[data-machine="pusher-sim"]', SEALER = '.tile[data-machine="sealer-sim"]';
const BRAIN = '#panels [data-panel="brain"]', AGENT = '#panels [data-panel="agent"]';

run(async (browser, [board, steps]) => {
  const ask = step => fs.writeFileSync(path.join(steps, step), '');
  const context = await browser.newContext({viewport: {width: 1440, height: 900}});
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const api = (on, route) => on.evaluate(async route => (await (await fetch(route, {cache: 'no-store'})).json()), route);
  const polls = async (on, n) => {
    for (let i = 0; i < n; i++) await on.waitForResponse(r => new URL(r.url()).pathname === '/api/live');
  };
  // The Agent panel's steps as drawn, and as the API reports them: [id, status, label].
  const drawn = on => on.locator(AGENT + ' li[data-step]').evaluateAll(items =>
    items.map(li => [li.dataset.step, li.dataset.status, li.querySelector('.st').textContent]));
  const reported = async (on, episode, lang) => (await api(on, '/api/warnings/' + episode + '?lang=' + lang))
    .agent.steps.map(s => [s.id, s.status, s.label]);
  const sameSteps = async (on, episode, lang) => {
    await on.waitForFunction(async ([episode, lang]) => {
      const agent = (await (await fetch('/api/warnings/' + episode + '?lang=' + lang, {cache: 'no-store'})).json()).agent;
      const shown = [...document.querySelectorAll('#panels [data-panel="agent"] li[data-step]')]
        .map(li => [li.dataset.step, li.dataset.status, li.querySelector('.st').textContent].join('|'));
      return shown.join('\n') === agent.steps.map(s => [s.id, s.status, s.label].join('|')).join('\n');
    }, [episode, lang], {polling: 500, timeout: 15000});
    assert.deepEqual(await drawn(on), await reported(on, episode, lang), lang);
  };

  await page.goto(board + '/live');
  // Default: the machine with the newest open episode (the pusher's warning episode), marked, kept in the hash.
  await page.locator(PUSHER + '[data-selected="true"]').waitFor();
  await page.waitForFunction(() => location.hash === '#machine=pusher-sim');
  assert.equal(await page.locator('#panels').getAttribute('data-machine'), 'pusher-sim');
  const live = await api(page, '/api/live?lang=en');
  const pusher = live.machines.find(m => m.id === 'pusher-sim'), episode = pusher.episode.id;

  // Four slots side by side, in order, under the machine row.
  const slots = await page.locator('#panels > [data-panel]').evaluateAll(nodes => nodes.map(n => {
    const box = n.getBoundingClientRect();
    return {panel: n.dataset.panel, top: Math.round(box.top), left: box.left};
  }));
  assert.deepEqual(slots.map(s => s.panel), ['signals', 'brain', 'agent', 'chat']);
  assert(slots.every(s => s.top === slots[0].top), 'side by side: ' + JSON.stringify(slots));
  assert(slots.every((s, i) => !i || s.left > slots[i - 1].left), 'in order: ' + JSON.stringify(slots));
  const row = await page.locator('#machines').boundingBox();
  assert(slots[0].top >= row.y + row.height - 1, 'under the machine row');
  // Signals (#90, its own check: signals-check.cjs) charts the pusher's banded signals; Chat (#91, chat-check.cjs)
  // shows the episode's explanation and links to the episode in the Workspace.
  await page.locator('#panels [data-panel="signals"] .sig[data-signal="StrokeTime"] canvas').waitFor();
  const chat = page.locator('#panels [data-panel="chat"]');
  await chat.locator('.msg[data-explanation="current"]').waitFor({timeout: 30000});
  assert.equal(await chat.locator('a.btn').getAttribute('href'), pusher.episode.href);

  // Brain: each model's output as the API states it (short label first), each one tagged an inference.
  const brain = page.locator(BRAIN);
  await brain.locator('[data-model="healthy-bands"][data-state="output"]').waitFor();
  const bands = pusher.deviations.filter(d => d.model.id === 'healthy-bands');
  assert.deepEqual(await brain.locator('[data-model="healthy-bands"] .out b').allInnerTexts(), bands.map(d => d.short_label));
  assert.equal(await brain.locator('[data-model="tspulse"] .out b').first().innerText(), pusher.health_score.short_label);
  const warned = brain.locator('[data-model="early-warning"]');
  assert.equal(await warned.locator('.out b').first().innerText(), pusher.early_warning.short_label);
  assert.match(await warned.innerText(), /Chronos .*comparison/);
  for (const card of await brain.locator('.mdl[data-state="output"]').all())
    assert.equal(await card.locator('.tag').innerText(), 'INFERENCE');
  // Off or not named: said, never left blank. No warning-time model here; no case memory on this server.
  const shown = await api(page, '/api/warnings/' + episode + '?lang=en');
  const cause = brain.locator('[data-model="likely-causes"]');
  assert.equal(await cause.getAttribute('data-state'), 'off');
  assert.equal(await cause.locator('.out b').innerText(), shown.likely_causes_gate.short_label);
  assert.equal(await brain.locator('.memo b').innerText(), 'off');
  assert.match(await brain.locator('h2 .state').innerText(), /^4 of 6 models on$/);
  await guard(page);

  // Agent: the real steps, as the API reports them. Before any run: the template, and why.
  await sameSteps(page, episode, 'en');
  assert.equal(await page.locator(AGENT + ' li[data-step="template"] .st').innerText(),
               'Template shown: the local model was not asked yet');
  // The gathering steps tick together, and the panel says so (review of spec #83): no made-up timing.
  assert.equal(await page.locator(AGENT + ' li.ph small').innerText(),
               'In the order they were read; all four finished together, when the evidence pack was stored');
  assert.equal(await page.locator(AGENT + ' .path b').innerText(), 'Template');
  // A run starts; the held fake model is writing: that step spins, nothing after it is ticked.
  await page.evaluate(async episode => {
    const token = (await (await fetch('/api/incidents')).json()).write_token;
    const version = (await (await fetch('/api/warnings/' + episode)).json()).version;
    const response = await fetch('/api/warnings/' + episode + '/investigations', {method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Embodiq-Token': token}, body: JSON.stringify({version})});
    if (!response.ok) throw new Error('run not started: ' + response.status);
  }, episode);
  const writing = page.locator(AGENT + ' li[data-step="model"][data-status="running"]');
  await writing.waitFor({timeout: 15000});
  await sameSteps(page, episode, 'en');
  assert.equal(await page.locator(AGENT + ' li[data-step="checked"]').count(), 0, 'not ticked before it is done');
  assert.notEqual(await writing.locator('.ck').evaluate(n => getComputedStyle(n).animationName), 'none');
  // Reduced motion: no spinner, no orb ping.
  await page.emulateMedia({reducedMotion: 'reduce'});
  assert.equal(await writing.locator('.ck').evaluate(n => getComputedStyle(n).animationName), 'none');
  await page.emulateMedia({reducedMotion: 'no-preference'});
  // The model answers; the check passes: ticked, with the path name.
  ask('release');
  await page.locator(AGENT + ' li[data-step="checked"][data-status="done"]').waitFor({timeout: 30000});
  await sameSteps(page, episode, 'en');
  assert.equal(await page.locator(AGENT + ' .path b').innerText(), 'Model text');
  assert.equal(await page.locator(AGENT + ' h2 .state').innerText(), 'done');
  // A finished step's tick is green, the concept's run colour, in both themes (owner, 2026-11-29).
  for (const theme of ['dark', 'light']) {
    if (await page.evaluate(() => document.documentElement.dataset.theme) !== theme) await page.locator('.theme-switch').click();
    const tick = await page.locator(AGENT + ' li[data-step="checked"] .ck').evaluate(n => {
      const probe = document.createElement('i');
      probe.style.color = 'var(--run)';
      document.body.append(probe);
      const run = getComputedStyle(probe).color;
      probe.remove();
      const s = getComputedStyle(n);
      const state = getComputedStyle(n.closest('.p').querySelector('h2 .state'));
      return {run, fill: s.backgroundColor, edge: s.borderTopColor, done: state.color};
    });
    assert.equal(tick.fill, tick.run, 'tick fill is the run colour, ' + theme);
    assert.equal(tick.edge, tick.run, 'tick edge is the run colour, ' + theme);
    // The panel's "done" label is green like the ticks (owner: concept colours).
    assert.equal(tick.done, tick.run, '"done" label is the run colour, ' + theme);
  }

  // German: the server's step words and the panels' own words.
  await page.locator('header .lang-switch [data-lang="de"]').click();
  await page.locator(BRAIN + ' h2', {hasText: 'Gehirn'}).waitFor();
  await sameSteps(page, episode, 'de');
  await page.locator('header .lang-switch [data-lang="en"]').click();
  await sameSteps(page, episode, 'en');

  // A click on a machine with no open episode pins it: the agent waits and says what will appear.
  const spot = await page.locator(SEALER + ' .t-last').boundingBox(); // plain card text: the card takes the click
  await page.mouse.click(spot.x + spot.width / 2, spot.y + spot.height / 2);
  await page.locator(SEALER + '[data-selected="true"]').waitFor();
  await page.waitForFunction(() => location.hash === '#machine=sealer-sim&pin');
  assert.equal(await page.locator(AGENT + ' h2 .state').innerText(), 'waiting');
  assert.equal(await page.locator(AGENT + ' li[data-step]').count(), 0);
  assert.match(await page.locator(AGENT + ' .empty').innerText(), /When an early warning or a fault opens an episode/);
  // A reload keeps the pinned machine.
  await page.reload();
  await page.locator(SEALER + '[data-selected="true"]').waitFor();
  assert.equal(await page.locator(SEALER + ' [data-role="pick"]').getAttribute('aria-pressed'), 'true');
  // A second click unpins: back to the newest open episode's machine.
  await page.locator(SEALER + ' [data-role="pick"]').click();
  await page.locator(PUSHER + '[data-selected="true"]').waitFor();
  await page.waitForFunction(() => location.hash === '#machine=pusher-sim');

  // A newer episode elsewhere (the sealer stops): its tile pulses once; the view stays on the pusher.
  ask('fault');
  await page.locator(SEALER + '[data-state="Faulted"][data-episode].changed').waitFor({timeout: 30000});
  await polls(page, 3);
  assert.equal(await page.locator(PUSHER).getAttribute('data-selected'), 'true', 'no view stealing');
  assert.equal(await page.locator('#panels').getAttribute('data-machine'), 'pusher-sim');

  // A shared link opens that machine: the sealer's incident episode; no likely-causes model on this server.
  const shared = await context.newPage();
  shared.on('pageerror', error => errors.push(error.message));
  await shared.goto(board + '/live#machine=sealer-sim');
  await shared.locator(SEALER + '[data-selected="true"]').waitFor();
  const off = shared.locator(BRAIN + ' [data-model="likely-causes"][data-state="off"]');
  await off.waitFor();
  assert.match(await off.innerText(), /Off: no likely-causes model loaded/);
  await shared.locator(AGENT + ' li[data-step="signals"][data-status="done"]').waitFor({timeout: 30000});
  await guard(shared);

  // A phone: the panels stack into one column; 44 px targets, no sideways scroll.
  await shared.setViewportSize({width: 390, height: 844});
  await polls(shared, 1);
  const stacked = await shared.locator('#panels > [data-panel]').evaluateAll(nodes => nodes.map(n => {
    const box = n.getBoundingClientRect();
    return {left: Math.round(box.left), top: box.top, width: Math.round(box.width)};
  }));
  assert(stacked.every(s => s.left === stacked[0].left && s.width === stacked[0].width), JSON.stringify(stacked));
  assert(stacked.every((s, i) => !i || s.top > stacked[i - 1].top), 'one column: ' + JSON.stringify(stacked));
  await guard(shared);
  assert.deepEqual(errors, []);
  await context.close();
  console.log('panels check passed');
});
