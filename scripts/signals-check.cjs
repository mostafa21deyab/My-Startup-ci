// Served Chromium check of the Live board's Signals panel (#90), run by tests/test_signals_panel.py. Argument: a
// board whose Pusher P1 reports two banded signals (InletPressure in band, StrokeTime deviating above its band) with
// a recorded 3-minute gap (Silent) in the middle of the window. The panel draws one canvas chart per banded signal,
// deviating first, as the read-only feed (/api/live/signals) orders them: the healthy band shaded, the latest value,
// the fault limit's place, the short band text with its full text on demand. A gap is shaded, never drawn over: no
// opaque pixel of the line lies inside it. Both themes, chart text readable; 390 px; German.
const assert = require('node:assert/strict');
const {guard} = require('./page-guard.cjs');
const {run} = require('./check-runner.cjs');
const {luminance} = require('./colours.cjs');

const SIGNALS = '#panels [data-panel="signals"]';
const contrast = (a, b) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

run(async (browser, [board]) => {
  const context = await browser.newContext({viewport: {width: 1440, height: 900}});
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const api = (on, route) => on.evaluate(async route => (await (await fetch(route, {cache: 'no-store'})).json()), route);
  const charts = on => on.locator(SIGNALS + ' .sig').evaluateAll(nodes => nodes.map(n => ({
    signal: n.dataset.signal, deviating: n.dataset.deviating === 'true', latest: n.querySelector('.sig-head .v').textContent,
    band: n.querySelector('.more .band').textContent})));
  const drawn = async (on, lang) => {
    const feed = await api(on, '/api/live/signals?machine=pusher-sim&lang=' + lang);
    await on.waitForFunction(names => [...document.querySelectorAll('#panels [data-panel="signals"] .sig')]
      .map(n => n.dataset.signal).join() === names.join(), feed.signals.map(s => s.signal), {timeout: 15000});
    return feed;
  };

  // The canvas of one chart, read back: where the band, the gap and the line's opaque pixels are.
  const pixels = (on, feed, signal) => on.evaluate(([feed, signal]) => {
    const chart = feed.signals.find(s => s.signal === signal);
    const canvas = document.querySelector(`#panels [data-panel="signals"] .sig[data-signal="${signal}"] canvas`);
    const W = canvas.width, H = canvas.height, data = canvas.getContext('2d').getImageData(0, 0, W, H).data;
    const t0 = Date.parse(feed.window.start), t1 = Date.parse(feed.window.end), axis = chart.axis;
    const x = at => Math.round((Date.parse(at) - t0) / (t1 - t0) * W);
    const y = v => Math.round((axis.high - v) / (axis.high - axis.low) * H);
    const at = (px, py) => data.slice((py * W + px) * 4, (py * W + px) * 4 + 4);
    const band = chart.bands[chart.bands.length - 1], gap = feed.gaps[0];
    const [g0, g1] = [x(gap.start), x(gap.end)], [b0, b1] = [Math.max(0, x(band.start)), x(band.end) - 1];
    const mid = y((band.low + band.high) / 2), above = Math.max(0, y(band.high) - Math.round(H * 0.03) - 2);
    let opaqueInGap = 0, opaqueOutside = 0, shaded = 0, unshaded = 0, columns = 0;
    for (let px = b0 + 2; px < b1 - 2; px++) {
      const inside = px > g0 + 2 && px < g1 - 2, outside = px < g0 - 2 || px > g1 + 2;
      for (let py = 0; py < H; py++) {
        const alpha = at(px, py)[3];
        if (alpha > 200 && inside) opaqueInGap++;
        if (alpha > 200 && outside) opaqueOutside++;
      }
      if (outside) {
        columns++;
        if (at(px, mid)[3] > 8) shaded++;
        if (at(px, above)[3] <= 8) unshaded++;
      }
    }
    // The band's colour, from a gap-free column where the line is not.
    const probe = [...Array(b1 - b0).keys()].map(k => b0 + k).find(px => (px < g0 - 2 || px > g1 + 2) && at(px, mid)[3] < 200);
    return {opaqueInGap, opaqueOutside, shaded, unshaded, columns, gapWidth: g1 - g0, colour: [...at(probe, mid)],
            label: canvas.getAttribute('aria-label')};
  }, [feed, signal]);
  const checkCanvas = async (on, feed, theme) => {
    const found = {};
    for (const chart of feed.signals) {
      const seen = await pixels(on, feed, chart.signal);
      assert(seen.gapWidth > 20, 'the gap is wide enough to look at: ' + JSON.stringify(seen));
      assert.equal(seen.opaqueInGap, 0, chart.signal + ': no line drawn over the gap, ' + theme);
      assert(seen.opaqueOutside > 20, chart.signal + ': the line is drawn, ' + theme);
      // The healthy band is shaded on every banded signal, deviating or not, and nothing above it is.
      assert(seen.shaded > seen.columns * 0.9, chart.signal + ': band shaded, ' + theme + ' ' + JSON.stringify(seen));
      assert(seen.unshaded > seen.columns * 0.9, chart.signal + ': only the band, ' + theme + ' ' + JSON.stringify(seen));
      assert.match(seen.label, new RegExp(chart.signal));
      found[chart.signal] = seen.colour;
    }
    return found;
  };
  const readable = async (on, theme) => {
    const pairs = await on.locator(SIGNALS + ' .sig-head b, ' + SIGNALS + ' .sig-head .v, ' + SIGNALS + ' .more .band, ' +
                                   SIGNALS + ' .sig-foot .lim, ' + SIGNALS + ' .note, ' + SIGNALS + ' .gaps li')
      .evaluateAll(nodes => nodes.filter(n => n.textContent.trim()).map(n => {
        let back = n, colour;
        while (back && (colour = getComputedStyle(back).backgroundColor) === 'rgba(0, 0, 0, 0)') back = back.parentElement;
        return {text: n.textContent.trim().slice(0, 30), ink: getComputedStyle(n).color, back: colour,
                size: parseFloat(getComputedStyle(n).fontSize)};
      }));
    assert(pairs.length >= 6, JSON.stringify(pairs));
    for (const pair of pairs) {
      assert(contrast(pair.ink, pair.back) >= 4.5, theme + ': readable ' + JSON.stringify(pair));
      assert(pair.size >= 11, theme + ': ' + JSON.stringify(pair));
    }
  };

  await page.goto(board + '/live#machine=pusher-sim');
  await page.locator(SIGNALS + ' .sig').first().waitFor();
  const feed = await drawn(page, 'en');
  // Deviating first, in the feed's order; each with its latest value and short band text.
  assert.deepEqual(feed.signals.map(s => [s.signal, s.deviating]), [['StrokeTime', true], ['InletPressure', false]]);
  await page.waitForFunction(() => document.querySelector('#panels [data-panel="signals"] .sig .sig-head .v').textContent);
  assert.deepEqual(await charts(page), feed.signals.map(s => ({signal: s.signal, deviating: s.deviating,
                                                                latest: s.latest.text, band: s.band.short_label})));
  const first = page.locator(SIGNALS + ' .sig').first();
  assert.equal(await first.locator('.dev').innerText(), feed.signals[0].state_label);
  assert.equal(await first.locator('.lim').innerText(), feed.signals[0].limit.view_label);
  assert.equal(await page.locator(SIGNALS + ' .gaps li').first().innerText(), feed.gaps[0].label);
  // The full texts on demand, by keyboard: the band, the deviation (an inference) and the limit.
  const more = first.locator('.more');
  assert.equal(await more.getAttribute('aria-expanded'), 'false');
  await more.focus();
  await page.keyboard.press('Enter');
  const full = first.locator('.sig-full');
  await full.waitFor();
  const text = await full.innerText();
  for (const part of [feed.signals[0].band.label, feed.signals[0].deviation.label, feed.signals[0].limit.label])
    assert(text.includes(part), part);
  // It stays open across the panel's refreshes.
  await page.waitForResponse(r => new URL(r.url()).pathname === '/api/live/signals');
  await page.waitForResponse(r => new URL(r.url()).pathname === '/api/live/signals');
  assert.equal(await more.getAttribute('aria-expanded'), 'true');
  assert(await full.isVisible());
  await more.click();
  assert(await full.isHidden());

  // Both themes: band shaded, gap not bridged, text readable, the page guard.
  const dark = await checkCanvas(page, feed, 'dark');
  await readable(page, 'dark');
  await guard(page);
  await page.locator('.theme-switch').click();
  await page.waitForFunction(() => document.documentElement.dataset.theme === 'light');
  await page.waitForTimeout(300);
  const light = await checkCanvas(page, await drawn(page, 'en'), 'light');
  assert.notDeepEqual(light.StrokeTime, dark.StrokeTime, 'the band is redrawn in the light theme');
  await readable(page, 'light');
  await guard(page);

  // German: the server's words.
  await page.locator('header .lang-switch [data-lang="de"]').click();
  const german = await api(page, '/api/live/signals?machine=pusher-sim&lang=de');
  await page.locator(SIGNALS + ' .more .band', {hasText: german.signals[0].band.short_label}).first().waitFor();
  assert.equal(await page.locator(SIGNALS + ' h2 span').first().innerText(), 'Signale');
  await guard(page);
  await page.locator('header .lang-switch [data-lang="en"]').click();

  // A phone: the charts fit, no sideways scroll, 44 px targets.
  await page.setViewportSize({width: 390, height: 844});
  await page.waitForTimeout(300);
  const boxes = await page.locator(SIGNALS + ' canvas').evaluateAll(nodes => nodes.map(n => n.getBoundingClientRect().right));
  assert(boxes.every(right => right <= 390), JSON.stringify(boxes));
  await checkCanvas(page, await drawn(page, 'en'), 'light, 390 px');
  await guard(page);
  assert.deepEqual(errors, []);
  await context.close();
  console.log('signals check passed');
});
