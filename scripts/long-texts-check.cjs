// Served Chromium check of long texts that fit (#98), run by tests/test_long_texts.py. The server's texts are 3–10×
// longer than a card has room for: cards and the callout show each item's short label, and the full text opens on
// tap or keyboard (and shows on hover). The selected machine stays on its open episode across refreshes; a click
// pins a machine. Real stored reports drive each change: the check asks for it by writing a step file, the test
// writes the reports into the evidence store. Arguments: a board with Pusher P1 warned (its warning episode open)
// and Case sealer S1 running, and the steps directory. Step: "fault" (the sealer reports fault 104, a newer
// incident episode).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {guard} = require('./page-guard.cjs');
const {run} = require('./check-runner.cjs');

const PUSHER = '.tile[data-machine="pusher-sim"]', SEALER = '.tile[data-machine="sealer-sim"]';

// Every text on a card or its callout is shown whole: nothing cut off by its box, nothing outside its card.
async function fits(page, where) {
  const problems = await page.evaluate(() => {
    const out = [];
    for (const tile of document.querySelectorAll('#machines .tile')) {
      const card = tile.getBoundingClientRect();
      for (const node of tile.querySelectorAll('*')) {
        if (!node.getClientRects().length || node.closest('[hidden]')) continue;
        const style = getComputedStyle(node), box = node.getBoundingClientRect();
        const name = tile.dataset.machine + ' ' + node.tagName.toLowerCase() + '.' + node.className + ' "' +
          node.textContent.trim().slice(0, 40) + '"';
        if (node.scrollWidth > node.clientWidth + 1 && node.clientWidth && style.overflowX !== 'visible')
          out.push('cut off sideways: ' + name);
        if (node.scrollHeight > node.clientHeight + 1 && node.clientHeight && style.overflowY !== 'visible')
          out.push('cut off below: ' + name);
        const outer = node.closest('.callout') ? node.closest('.callout').getBoundingClientRect() : card;
        if (node !== node.closest('.callout') && node.textContent.trim() &&
            (box.left < outer.left - 1 || box.right > outer.right + 1))
          out.push('outside its ' + (node.closest('.callout') ? 'callout' : 'card') + ': ' + name);
        if (node.matches('.callout') && (box.left < 0 || box.right > window.innerWidth))
          out.push('callout off the page: ' + name);
      }
    }
    return out;
  });
  assert.equal(problems.join('\n'), '', where);
}

run(async (browser, [board, steps]) => {
  const ask = step => fs.writeFileSync(path.join(steps, step), '');
  const context = await browser.newContext({viewport: {width: 1440, height: 900}, hasTouch: true});
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const polls = async n => {
    for (let i = 0; i < n; i++) await page.waitForResponse(response => new URL(response.url()).pathname === '/api/live');
  };
  const api = lang => page.evaluate(async lang => (await (await fetch('/api/live?lang=' + lang)).json()), lang);
  const item = (board, id) => board.machines.find(m => m.id === id);

  await page.goto(board + '/live');
  const pusher = page.locator(PUSHER), sealer = page.locator(SEALER);
  await pusher.locator('.callout').waitFor();
  await pusher.locator('.t-dev').first().waitFor();
  await pusher.locator('.t-health').waitFor();

  for (const lang of ['en', 'de']) {
    if (lang === 'de') {
      await page.locator('header .lang-switch [data-lang="de"]').click();
      await pusher.locator('.t-dev', {hasText: 'Normalband'}).first().waitFor();
    }
    await polls(1);
    const shown = item(await api(lang), 'pusher-sim');
    const [deviation] = shown.deviations.filter(d => d.model.id === 'healthy-bands');
    const warning = shown.early_warning;
    // Short forms on the card and the callout; the full texts are in the page, closed.
    assert.deepEqual(await pusher.locator('.t-dev').allInnerTexts(), shown.deviations.map(d => d.short_label), lang);
    assert.equal(await pusher.locator('.t-health').innerText(), shown.health_score.short_label, lang);
    assert.equal(await pusher.locator('.callout .t-warn').innerText(), warning.short_label, lang);
    assert.equal(await pusher.locator('.callout .t-warn-detail').innerText(), warning.cause_short, lang);
    assert.equal(await pusher.locator('.t-main').count(), 0, 'a plain Running says no more than the pill (' + lang + ')');
    const more = pusher.locator('[data-role="more"]'), warnMore = pusher.locator('[data-role="warn-more"]');
    assert.equal(await more.getAttribute('aria-expanded'), 'false');
    assert.equal(await pusher.locator('.t-full').isVisible(), false, 'the full text is closed at first');
    // Hover: the full texts as the title.
    assert((await more.getAttribute('title')).includes(deviation.label), 'hover shows the full deviation');
    assert((await warnMore.getAttribute('title')).includes(warning.label), 'hover shows the full warning');
    await fits(page, 'closed, ' + lang);
    await guard(page);

    // Keyboard: Enter opens the full text; it stays open and focused across refreshes; Enter closes it.
    await more.focus();
    await page.keyboard.press('Enter');
    assert.equal(await more.getAttribute('aria-expanded'), 'true');
    const full = pusher.locator('.t-full');
    assert((await full.innerText()).includes(deviation.label), 'the full deviation text, by keyboard');
    assert((await full.innerText()).includes(shown.health_score.label), 'the full health score text');
    await polls(2);
    assert.equal(await pusher.locator('[data-role="more"]').getAttribute('aria-expanded'), 'true', 'kept open');
    assert(await pusher.locator('[data-role="more"]').evaluate(n => n === document.activeElement), 'kept focus');
    await fits(page, 'open, ' + lang);
    await page.keyboard.press('Enter');
    assert.equal(await more.getAttribute('aria-expanded'), 'false');

    // Touch: a tap opens the callout's full text: the warning's label, detail and cause.
    await warnMore.tap();
    assert.equal(await warnMore.getAttribute('aria-expanded'), 'true');
    const callout = await pusher.locator('.c-full').innerText();
    for (const text of [warning.label, warning.detail, warning.cause]) assert(callout.includes(text), text);
    await fits(page, 'callout open, ' + lang);
    // Nothing under the open callout is covered: the row keeps room for it.
    const room = await page.evaluate(() => {
      const bubble = document.querySelector('.tile[data-warning] .callout').getBoundingClientRect();
      const after = [...document.querySelectorAll('#panels, .foot, .area + .area')]
        .filter(n => n.getClientRects().length).map(n => n.getBoundingClientRect().top);
      return {bottom: bubble.bottom, after: Math.min(...after)};
    });
    assert(room.after >= room.bottom, 'nothing under the open callout is covered: ' + JSON.stringify(room));
    await pusher.locator('[data-role="warn-more"]').tap();
    assert.equal(await pusher.locator('[data-role="warn-more"]').getAttribute('aria-expanded'), 'false');
  }
  await page.locator('header .lang-switch [data-lang="en"]').click();

  // Selection: the machine with the newest open episode (the pusher's warning episode), not pinned.
  await page.locator(PUSHER + '[data-selected="true"]').waitFor();
  assert.equal(await page.locator('.tile[data-selected="true"]').count(), 1);
  assert.equal(await pusher.locator('[data-role="pick"]').getAttribute('aria-pressed'), 'false');
  assert.equal(await page.locator('#panels').getAttribute('data-machine'), 'pusher-sim');
  // A newer episode elsewhere (the sealer stops): the view stays on the pusher's open episode.
  ask('fault');
  await page.locator(SEALER + '[data-state="Faulted"][data-episode]').waitFor({timeout: 30000});
  await polls(3);
  assert.equal(await pusher.getAttribute('data-selected'), 'true', 'stays on the open episode across refreshes');
  assert.equal(await sealer.getAttribute('data-selected'), null);

  // A new viewer opens on the newest open episode: the sealer's.
  const fresh = await context.newPage();
  fresh.on('pageerror', error => errors.push(error.message));
  await fresh.goto(board + '/live');
  await fresh.locator(SEALER + '[data-selected="true"]').waitFor();
  // A click on a card pins its machine until another click; a second click unpins (back to the newest).
  const spot = await fresh.locator(PUSHER + ' .t-last').boundingBox(); // plain card text: the card takes the click
  await fresh.mouse.click(spot.x + spot.width / 2, spot.y + spot.height / 2);
  await fresh.locator(PUSHER + '[data-selected="true"]').waitFor();
  assert.equal(await fresh.locator(PUSHER + ' [data-role="pick"]').getAttribute('aria-pressed'), 'true');
  assert.match(await fresh.locator(PUSHER).innerText(), /Pinned/i);
  for (let i = 0; i < 2; i++) await fresh.waitForResponse(r => new URL(r.url()).pathname === '/api/live');
  assert.equal(await fresh.locator(PUSHER).getAttribute('data-selected'), 'true', 'pinned across refreshes');
  // By keyboard too: Enter on the focused card's pick button.
  await fresh.locator(PUSHER + ' [data-role="pick"]').focus();
  await fresh.keyboard.press('Enter');
  await fresh.locator(SEALER + '[data-selected="true"]').waitFor();
  assert.equal(await fresh.locator(PUSHER + ' [data-role="pick"]').getAttribute('aria-pressed'), 'false');
  await guard(fresh);

  // A phone: the same short forms fit in one column.
  await fresh.setViewportSize({width: 390, height: 844});
  await fresh.waitForResponse(r => new URL(r.url()).pathname === '/api/live');
  await fits(fresh, '390 px');
  await guard(fresh);
  assert.deepEqual(errors, []);
  await context.close();
  console.log('long texts check passed');
});
