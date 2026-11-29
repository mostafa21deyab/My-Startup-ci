// Served Chromium check of the concept design (#95) on Live, run by tests/test_live_browser.py: the shared header and
// tokens, the colour pills in both themes, machine cards in one row with the counts as a slim bar that filters, and
// Investigate in the same design (#99) with the theme choice shared. Arguments: a board where the conveyor faulted
// and the robot stopped, then a board where both run.
const assert = require('node:assert/strict');
const {guard} = require('./page-guard.cjs');
const {run} = require('./check-runner.cjs');
const {luminance, grey, red, green, colours} = require('./colours.cjs');

// The colour of a state pill, its dot and its background pattern, and its word.
const pill = tile => tile.locator('.t-row .pill').evaluate(node => ({
  text: getComputedStyle(node).color, dot: getComputedStyle(node, '::before').backgroundColor,
  image: getComputedStyle(node).backgroundImage, word: node.textContent,
  bang: node.querySelectorAll('.bang').length, edge: getComputedStyle(node.closest('.tile')).borderTopColor}));

// One colour, one meaning, and never colour alone: each state has its word or a pattern beside its colour.
async function colourRule(page, running) {
  const faulted = await pill(page.locator('.tile[data-state="Faulted"]'));
  assert(red(faulted.text) && red(faulted.dot), 'a faulted pill is red, got ' + JSON.stringify(faulted));
  assert(red(faulted.edge), 'a faulted card has a red edge, got ' + faulted.edge);
  assert.equal(faulted.bang, 1, 'Faulted carries "!"');
  assert.match(faulted.word, /Faulted 31/);
  const stopped = await pill(page.locator('.tile[data-state="Stopped"]'));
  assert.match(stopped.image, /repeating-linear-gradient/, 'stopped is striped');
  assert(colours(stopped.image).length >= 2 && colours(stopped.image).every(grey),
         'stopped stripes are grey, got ' + stopped.image);
  assert(grey(stopped.dot), 'a stopped pill has a grey dot, got ' + stopped.dot);
  assert.match(stopped.word, /Stopped/);
  const goes = await pill(running.locator('.tile[data-state="Running"]').first());
  assert(green(goes.text) && green(goes.dot), 'a running pill is green, got ' + JSON.stringify(goes));
  assert.equal(goes.image, 'none');
  assert(grey(goes.edge), 'a running card keeps a plain edge, got ' + goes.edge);
  assert.match(goes.word, /Running/);
  // The count bar follows the same rule; the Faulted count is red only when a machine is faulted, grey at 0.
  const dot = (p, f) => p.locator('#counts .card[data-f="' + f + '"] .dot').evaluate(n => getComputedStyle(n).backgroundColor);
  assert(green(await dot(running, 'Running')), 'the Running count has a green dot');
  const faultCard = p => p.locator('#counts .card[data-f="Faulted"]').evaluate(card => ({
    count: card.querySelector('.n').textContent, number: getComputedStyle(card.querySelector('.n')).color,
    dot: getComputedStyle(card.querySelector('.dot')).backgroundColor}));
  const one = await faultCard(page), none = await faultCard(running);
  assert.equal(one.count, '1');
  assert(red(one.number) && red(one.dot), 'one faulted: the count is red, got ' + JSON.stringify(one));
  assert.equal(none.count, '0');
  assert(grey(none.number) && grey(none.dot), 'none faulted: the count is grey, got ' + JSON.stringify(none));
}

// Machine cards of a line in one row under a slim count bar on desktop; one column at 390 px.
async function layout(browser, board) {
  for (const viewport of [{width: 1440, height: 1000}, {width: 390, height: 844}]) {
    const page = await browser.newPage({viewport});
    await page.goto(board + '/live');
    await page.locator('.tile').nth(1).waitFor();
    const boxes = await page.locator('.tile').evaluateAll(nodes => nodes.map(n => {
      const r = n.getBoundingClientRect(), strip = n.querySelector('.strip').getBoundingClientRect();
      return {top: r.top, bottom: r.bottom, left: r.left, right: r.right, stripBottom: strip.bottom,
              stripWidth: strip.width, width: r.width};
    }));
    const bar = await page.locator('#counts').boundingBox();
    if (viewport.width > 900) {
      assert(boxes.every(b => Math.abs(b.top - boxes[0].top) < 1), 'machines in one row: ' + JSON.stringify(boxes));
      assert(bar.height <= 64, 'the counts are a slim bar, got ' + bar.height + ' px');
      assert(bar.width >= 0.9 * (Math.max(...boxes.map(b => b.right)) - Math.min(...boxes.map(b => b.left))),
             'the count bar spans the row');
    } else {
      boxes.slice(1).forEach((b, i) => assert(b.top >= boxes[i].bottom, 'one column at 390 px'));
    }
    assert(bar.y + bar.height <= boxes[0].top, 'the count bar sits above the machines');
    for (const b of boxes) {
      assert(b.bottom - b.stripBottom <= 14, 'the strip sits at the card foot: ' + JSON.stringify(b));
      assert(b.stripWidth >= 0.8 * (b.width - 24), 'the strip is wide: ' + JSON.stringify(b));
    }
    // Each card: name, source, state pill, last heard.
    const robot = page.locator('.tile[data-machine="robot-sim"]');
    assert.equal(await robot.locator('.t-name').innerText(), 'robot-sim');
    assert.match(await robot.locator('.t-src').innerText(), /Robot/);
    assert.match(await robot.locator('.t-last').innerText(), /^last heard 10:00:03$/);
    // The bar's counts still filter.
    await page.locator('#counts .card[data-f="Stopped"]').click();
    assert.equal(await robot.getAttribute('data-match'), 'true');
    assert.equal(await page.locator('.tile[data-machine="sim"]').getAttribute('data-match'), 'false');
    await guard(page); // no horizontal scroll, 44 px targets, visible focus
    await page.close();
  }
}

// Investigate (#99) follows Live's colour rule: green running marks, red fault marks, grey stripes for stopped, and
// the machine's state as a pill ("!" on a fault); the close-in-time list marks each change with the same dots.
async function investigateColours(page) {
  const fills = where => page.locator(where).evaluateAll(nodes => nodes.map(n => getComputedStyle(n).fill));
  const runs = [...await fills('#tl rect.f-run'), ...await fills('#zoom rect.f-run')];
  const faults = [...await fills('#tl rect.f-fault'), ...await fills('#zoom rect.f-fault')];
  assert(runs.length && runs.every(green), 'Investigate running marks are green, got ' + runs);
  assert(faults.length && faults.every(red), 'Investigate fault marks are red, got ' + faults);
  const stops = await fills('#zoom rect.f-stop');
  assert(stops.length && stops.every(fill => /url\(/.test(fill)), 'stopped marks are a stripe pattern, got ' + stops);
  const stripes = await page.locator('#p-stop rect').evaluateAll(nodes => nodes.map(n => getComputedStyle(n).fill));
  assert(stripes.length === 2 && stripes.every(grey), 'the stopped stripes are grey, got ' + stripes);
  const state = await page.locator('#d-state').evaluate(node => ({
    pill: node.classList.contains('pill') && node.classList.contains('fault'), text: getComputedStyle(node).color,
    dot: getComputedStyle(node, '::before').backgroundColor, bang: node.querySelectorAll('.bang').length,
    word: node.textContent}));
  assert(state.pill && red(state.text) && red(state.dot), 'a faulted machine has a red pill, got ' + JSON.stringify(state));
  assert.equal(state.bang, 1, 'Faulted carries "!"');
  assert.match(state.word, /Faulted 31/);
  const dot = state => page.locator('#close li[data-state="' + state + '"] .dot').evaluate(n => ({
    colour: getComputedStyle(n).backgroundColor, image: getComputedStyle(n).backgroundImage}));
  const [running, stopped] = [await dot('Running'), await dot('Stopped')];
  assert(green(running.colour), 'a running change has a green dot, got ' + running.colour);
  assert(colours(stopped.image).length >= 2 && colours(stopped.image).every(grey), 'stopped dot striped grey: ' + stopped.image);
}

run(async (browser, [board, runningBoard]) => {
  await layout(browser, board);
  // The one-time pulse is checked on real stored reports in live-pulse-check.cjs.
  const context = await browser.newContext({viewport: {width: 1440, height: 1000}});
  const page = await context.newPage();
  const errors = [], requests = [];
  page.on('pageerror', error => errors.push(error.message));
  // No request leaves the machine (ADR 0005): every request, fonts included, goes to Embodiq itself.
  context.on('request', request => requests.push(request.url()));
  const fonts = [];
  context.on('response', response => {
    if (new URL(response.url()).pathname.startsWith('/fonts/')) fonts.push([new URL(response.url()).pathname, response.status()]);
  });
  const fontsUsed = async () => {
    await page.evaluate(() => document.fonts.ready);
    return page.evaluate(() => ['Space Grotesk', 'Inter', 'JetBrains Mono'].filter(family =>
      [...document.fonts].some(face => face.family.replace(/"/g, '') === family && face.status === 'loaded')));
  };
  await page.goto(board + '/live');
  await page.locator('.tile').nth(1).waitFor();
  const background = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  const theme = () => page.evaluate(() => document.documentElement.dataset.theme);

  const running = await context.newPage();
  running.on('pageerror', error => errors.push(error.message));
  await running.goto(runningBoard + '/live');
  await running.locator('.tile').nth(1).waitFor();
  await colourRule(page, running);
  assert.deepEqual(await fontsUsed(), ['Space Grotesk', 'Inter', 'JetBrains Mono'], 'Live loads its three fonts');
  // The one header: brand, nav, updated time, theme switch and language switch.
  const header = page.locator('header.top');
  assert.match(await header.locator('.brand').innerText(), /Embodiq/);
  assert.equal(await header.locator('.nav a[aria-current="page"]').innerText(), 'Live');
  assert.match(await header.locator('#updated').innerText(), /^updated \d\d:\d\d:\d\d$/);
  assert.equal(await header.locator('.lang-switch button').count(), 2);

  // Dark by default; the switch in the header turns it light, and the choice is kept on this device.
  assert.equal(await theme(), 'dark');
  assert(luminance(await background()) < 0.05, 'dark page background, got ' + await background());
  const toggle = header.locator('.theme-switch');
  assert.match(await toggle.getAttribute('aria-label'), /light/i);
  await toggle.click();
  assert.equal(await theme(), 'light');
  assert(luminance(await background()) > 0.5, 'light page background, got ' + await background());
  await guard(page);
  await page.reload();
  await page.locator('.tile').nth(1).waitFor();
  assert.equal(await theme(), 'light', 'the light choice survives a reload');
  await running.reload();
  await running.locator('.tile').nth(1).waitFor();
  await colourRule(page, running); // the same rule in the light theme

  // Investigate in the concept design too (#99): the same header, tokens and colour rule, and the theme chosen on Live.
  const href = await page.locator('.tile[data-machine="sim"] .t-open').getAttribute('href');
  await page.goto(board + href);
  await page.locator('#tl [data-cursor]').waitFor();
  assert.equal(await theme(), 'light', 'Investigate opens in the theme chosen on Live');
  assert(luminance(await background()) > 0.5);
  assert.deepEqual(await page.evaluate(() => [...document.styleSheets].map(sheet => sheet.href).filter(Boolean)
    .map(url => new URL(url).pathname)), ['/concept.css'], 'Investigate takes its tokens from /concept.css only');
  assert.match(await header.locator('.brand').innerText(), /Embodiq/);
  assert.equal(await header.locator('.nav a[aria-current="page"]').innerText(), 'Investigate');
  assert.equal(await header.locator('.lang-switch button').count(), 2);
  await investigateColours(page);
  assert.deepEqual(await fontsUsed(), ['Space Grotesk', 'Inter', 'JetBrains Mono'], 'Investigate loads them too');
  await page.locator('header .theme-switch').click();
  assert.equal(await theme(), 'dark');
  assert(luminance(await background()) < 0.05, 'Investigate dark background, got ' + await background());
  await investigateColours(page); // the same rule in the dark theme
  await guard(page);
  await page.goto(board + '/live');
  await page.locator('.tile').nth(1).waitFor();
  assert.equal(await theme(), 'dark', 'the choice made on Investigate holds on Live');

  const origins = new Set([board, runningBoard].map(url => new URL(url).origin));
  assert.deepEqual(requests.filter(url => !origins.has(new URL(url).origin)), [], 'no request leaves the machine');
  assert(fonts.length >= 3 && fonts.every(([, status]) => status === 200), 'fonts served locally: ' + fonts);
  assert.deepEqual(errors, []);
  await context.close();
  console.log('concept check passed');
});
