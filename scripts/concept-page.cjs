// What every page in the concept design (#95) keeps, for the served-browser checks of the pages that join it after
// Live (#102: scorecard, /evidence): the one header with its switches, the concept tokens in both themes with the
// theme kept on reload, no request leaving the machine, no horizontal scroll, 44 px targets with visible focus.
const assert = require('node:assert/strict');

// The concept's page and panel colours (embodiq/concept.css), as computed rgb().
const TOKENS = {dark: {bg: 'rgb(15, 18, 22)', panel: 'rgb(23, 27, 33)'},
                light: {bg: 'rgb(238, 240, 243)', panel: 'rgb(255, 255, 255)'}};

// A page that records every request it makes, so a check can say none left the machine.
async function open(browser, url, viewport) {
  const context = await browser.newContext({viewport});
  const page = await context.newPage();
  const errors = [], requests = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', request => requests.push(request.url()));
  await page.goto(url);
  return {context, page, errors, requests};
}

// The one header: brand, nav to Live and the Workspace, the theme switch and the EN/DE switch.
async function header(page) {
  const top = page.locator('header.top');
  assert.equal(await top.count(), 1, 'one shared header');
  assert.match(await top.locator('.brand').innerText(), /^Embodiq$/);
  assert.deepEqual(await top.locator('.nav a').evaluateAll(links => links.map(a => a.getAttribute('href'))),
                   ['/live', '/?view=incidents']);
  assert.equal(await top.locator('.theme-switch').count(), 1, 'a theme switch');
  assert.deepEqual(await top.locator('.lang-switch [data-lang]').allInnerTexts(), ['EN', 'DE']);
}

// The concept colours of the page and of its panels (`panel`: a selector) in the theme the page shows now.
async function tokens(page, theme, panel) {
  assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), theme);
  const body = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  assert.equal(body, TOKENS[theme].bg, theme + ' page background');
  const card = await page.locator(panel).first().evaluate(n => getComputedStyle(n).backgroundColor);
  assert.equal(card, TOKENS[theme].panel, theme + ' panel background (' + panel + ')');
}

// Dark by default; the switch turns it light and the choice survives a reload; then back to dark.
async function themes(page, panel, ready) {
  await tokens(page, 'dark', panel);
  await page.locator('.theme-switch').click();
  await tokens(page, 'light', panel);
  await page.reload();
  await ready();
  await tokens(page, 'light', panel);
  await page.locator('.theme-switch').click();
  await tokens(page, 'dark', panel);
}

// Every request went to the page's own server (fonts, styles and scripts included): no internet (ADR 0005).
function local(url, requests) {
  const origin = new URL(url).origin;
  const away = requests.filter(r => new URL(r).origin !== origin);
  assert.deepEqual(away, [], 'no request leaves the machine');
}

// No horizontal page scroll; every visible control is a 44 px target with a visible focus ring.
async function fits(page) {
  const where = page.url() + ' at ' + page.viewportSize().width + ' px';
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
         'no horizontal scroll: ' + where);
  await page.keyboard.press('Shift'); // keyboard modality, so focus() shows the ring as Tab would
  const problems = await page.evaluate(() => {
    const out = [];
    for (const n of document.querySelectorAll('a[href],button,input,summary,[tabindex]')) {
      if (n.tabIndex < 0 || n.disabled || !n.getClientRects().length || n.closest('[hidden]')) continue;
      // inside a closed <details> only its summary can take focus (the check opens nothing)
      if (!n.matches('summary') && n.closest('details:not([open])')) continue;
      // an evidence timeline dot is an SVG mark; each report is also a 44 px Inspect button in the tables below
      if (n.closest('svg')) continue;
      n.focus({preventScroll: true});
      const s = getComputedStyle(n), name = n.tagName.toLowerCase() + ' "' + (n.textContent || '').trim().slice(0, 30) + '"';
      if (!n.matches(':focus-visible') || s.outlineStyle === 'none' || parseFloat(s.outlineWidth) < 2)
        out.push('no visible focus on ' + name);
      const box = n.getBoundingClientRect();
      if (box.width < 43.5 || box.height < 43.5) out.push('target ' + Math.round(box.width) + 'x' + Math.round(box.height) + ' px: ' + name);
    }
    return out;
  });
  assert.equal(problems.join('\n'), '', where);
}

module.exports = {open, header, themes, tokens, local, fits};
