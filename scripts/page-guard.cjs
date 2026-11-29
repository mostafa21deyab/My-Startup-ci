// Guarantees every Live and Investigate state keeps (#37), checked by each served-browser script on every page it
// shows: no causal wording or arrows anywhere in the page text, one time zone stated once, no horizontal page scroll,
// visible keyboard focus on every control, 44 px targets, no timeline text crossing a cursor line, and no two labels
// overlapping in the ±5 s strip.
const assert = require('node:assert/strict');

// Causal wording and arrows, then the glossary's Avoid words (docs/GLOSSARY.md), as case-insensitive whole words.
// "explanation" stays banned here on purpose: Live and Investigate show observations only, and the glossary's
// Observation entry avoids calling them an explanation. The incident explanation (#53) is an inference built from
// an evidence pack; it is shown only in the incident workspace, which this guard does not run on. That panel is
// held to the causal-wording rule alone (`causal` below, used by scripts/explanation-check.cjs).
const CAUSAL = [/caused/i, /because/i, /root cause/i, /\bdiagnos[ei]s\b/i, /→/, /←/, /⇒/, /->/,
                // German (#55), for the incident explanation in German
                /\bweil\b/i, /verursach/i, /\baufgrund\b/i, /\bwegen\b/i, /grundursache/i, /\bdiagnose/i];
const AVOID =['down', 'broken', 'offline', 'backfill', 'recovered data', 'explanation', 'diagnosis',
               'machine control', 'generated sop', 'new sop', 'observed fact', 'guaranteed outcome', 'resolution'];
const BANNED = [/caused/i, /because/i, /root cause/i, /→/, /←/, /⇒/,
                ...AVOID.map(word => new RegExp('\\b' + word.replace(/ /g, '\\s+') + '\\b', 'i'))];

async function guard(page) {
  const where = page.url() + ' at ' + page.viewportSize().width + ' px';
  // Page text includes hidden panels, SVG labels and titles, and what assistive tech reads from attributes.
  const text = await page.evaluate(() => [document.title, document.body.textContent,
    ...[...document.querySelectorAll('[title],[aria-label]')].flatMap(n => [n.getAttribute('title'),
                                                                          n.getAttribute('aria-label')])]
    .filter(Boolean).join('\n'));
  for (const word of BANNED) assert.doesNotMatch(text, word, where);

  const shown = await page.locator('body').innerText();
  assert.equal((shown.match(/\bUTC\b/g) || []).length, 1, 'one time zone, stated once: ' + where);
  // Times are bare HH:MM:SS; an echoed ISO time may carry +00:00 (UTC itself), never another offset or zone.
  assert.doesNotMatch(shown, /\b(GMT|CET|local time)\b|\d\d:\d\d(:\d\d)?(\.\d+)?[+-](?!00:00)\d\d:\d\d\b/,
                      'no second time zone: ' + where);

  assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
         'no horizontal scroll: ' + where);

  await page.keyboard.press('Shift'); // keyboard modality, so focus() shows the focus ring as Tab would
  const problems = await page.evaluate(() => {
    const out = [];
    const name = n => n.tagName.toLowerCase() + (n.id ? '#' + n.id : '') + '.' + n.className + ' "' +
      (n.textContent || '').trim().slice(0, 30) + '"';
    const ring = (n, pseudo) => {
      const s = getComputedStyle(n, pseudo);
      return s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) >= 2;
    };
    const focusable = [...document.querySelectorAll('a[href],button,input,select,textarea,[tabindex]')]
      .filter(n => n.tabIndex >= 0 && !n.disabled && n.getClientRects().length && !n.closest('[hidden]'));
    const before = document.activeElement;
    for (const n of focusable) {
      n.focus({preventScroll: true});
      if (!n.matches(':focus-visible') || !(ring(n) || ring(n, '::after')))
        out.push('no visible focus on ' + name(n));
      // The hit area: the element, or the box its ::after covers (a tile's name link covers the whole tile).
      const after = getComputedStyle(n, '::after');
      const box = (after.content !== 'none' && after.position === 'absolute' && n.offsetParent ?
        n.offsetParent : n).getBoundingClientRect();
      if (n.matches('.strip .seg')) {
        // 1-second marks at 15-minute scale sit a few px apart, so their width cannot be 44 px; each mark's target
        // is at least 44 px tall instead, and the tile itself is a 44 px target for the same Investigate view.
        n.scrollIntoView({block: 'center'});
        const mark = n.getBoundingClientRect(), x = mark.left + mark.width / 2, y = mark.top + mark.height / 2;
        const hit = document.elementFromPoint(x, y);
        let up = 0, down = 0;
        while (up < 60 && document.elementFromPoint(x, y - up - 1) === hit) up++;
        while (down < 60 && document.elementFromPoint(x, y + down + 1) === hit) down++;
        if (!hit || !hit.matches('.seg') || up + down + 1 < 44)
          out.push('strip mark target ' + (up + down + 1) + ' px tall: ' + name(n));
      } else if (box.width < 44 - 0.5 || box.height < 44 - 0.5) {
        out.push('target ' + Math.round(box.width) + 'x' + Math.round(box.height) + ' px: ' + name(n));
      }
    }
    if (before && before.focus) before.focus({preventScroll: true});
    // No timeline text crosses a cursor line.
    for (const cursor of document.querySelectorAll('#tl .cursor, #zoom .cursor-s')) {
      const c = cursor.getBoundingClientRect();
      for (const t of cursor.ownerSVGElement.querySelectorAll('text')) {
        if (t.closest('[data-cursor]')) continue; // the cursor's own time label
        const r = t.getBoundingClientRect();
        if (r.left < c.left + c.width / 2 && r.right > c.left + c.width / 2 && r.top < c.bottom && r.bottom > c.top)
          out.push('text "' + t.textContent + '" crosses the cursor in #' + cursor.closest('.tl-scroll').id);
      }
    }
    // No two labels in the ±5 s strip overlap (#99: "0.0 s" and "+0.2 s" once printed over each other).
    const labels = [...document.querySelectorAll('#zoom svg text')].map(n => [n.textContent, n.getBoundingClientRect()]);
    labels.forEach(([a, r], i) => labels.slice(i + 1).forEach(([b, s]) => {
      if (r.left < s.right - 0.5 && s.left < r.right - 0.5 && r.top < s.bottom - 0.5 && s.top < r.bottom - 0.5)
        out.push('labels "' + a + '" and "' + b + '" overlap in the ±5 s strip');
    }));
    return out;
  });
  assert.equal(problems.join('\n'), '', where);
}

// The causal-wording rule alone, for text an inference shows: the words in `text` that read as a cause.
function causal(text) {
  return CAUSAL.filter(word => word.test(text)).map(String);
}

module.exports = {guard, causal};
