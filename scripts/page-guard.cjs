// Guarantees every Live and Investigate state keeps (#37), checked by each served-browser script on every page it
// shows: no causal wording or arrows anywhere in the page text, one time zone stated once, no horizontal page scroll,
// visible keyboard focus on every control, 44 px targets, no timeline text crossing a cursor line, and no two labels
// overlapping in the ±5 s strip.
const assert = require('node:assert/strict');

// Causal wording and arrows, then the glossary's Avoid words (docs/GLOSSARY.md), as case-insensitive whole words.
// "explanation" stays banned on Live and Investigate outside one place: they show observations, and the glossary's
// Observation entry avoids calling them an explanation. The incident explanation (#53) is an inference built from an
// evidence pack. It shows in the incident workspace, which this guard does not run on, and on Live in the Chat panel
// only (#91, owner, 2026-11-29), which must carry its inference label there. "because" and "weil" stay banned
// everywhere, that panel included. The workspace panel is held to the causal-wording rule alone (`causal` below,
// used by scripts/explanation-check.cjs).
const CAUSAL = [/caused/i, /because/i, /root cause/i, /\bdiagnos[ei]s\b/i, /→/, /←/, /⇒/, /->/,
                // German (#55), for the incident explanation in German
                /\bweil\b/i, /verursach/i, /\baufgrund\b/i, /\bwegen\b/i, /grundursache/i, /\bdiagnose/i];
const AVOID =['down', 'broken', 'offline', 'backfill', 'recovered data', 'explanation', 'diagnosis',
               'machine control', 'generated sop', 'new sop', 'observed fact', 'guaranteed outcome', 'resolution'];
const avoid = word => new RegExp('\\b' + word.replace(/ /g, '\\s+') + '\\b', 'i');
const BANNED = [/caused/i, /because/i, /\bweil\b/i, /root cause/i, /→/, /←/, /⇒/, ...AVOID.map(avoid)];
// Inside the Live Chat panel: the same words, except the glossary term "explanation" when the panel is labelled.
const CHAT = '[data-panel="chat"]', EXPLANATION = avoid('explanation');
const IN_CHAT = BANNED.filter(word => String(word) !== String(EXPLANATION));

async function guard(page) {
  const where = page.url() + ' at ' + page.viewportSize().width + ' px';
  // Page text includes hidden panels, SVG labels and titles, and what assistive tech reads from attributes; the
  // Chat panel's apart, with whether it carries its inference label.
  const {outside, inside, labelled} = await page.evaluate(chat => {
    const attributes = nodes => nodes.flatMap(n => [n.getAttribute('title'), n.getAttribute('aria-label')]);
    const body = document.body.cloneNode(true);
    body.querySelectorAll(chat).forEach(n => n.remove());
    const named = [...document.querySelectorAll('[title],[aria-label]')], panels = [...document.querySelectorAll(chat)];
    return {
      outside: [document.title, body.textContent, ...attributes(named.filter(n => !n.closest(chat)))]
        .filter(Boolean).join('\n'),
      inside: [...panels.map(n => n.textContent), ...attributes(named.filter(n => n.closest(chat)))]
        .filter(Boolean).join('\n'),
      labelled: panels.every(n => [...n.querySelectorAll('[data-inference]')].some(tag => tag.textContent.trim()))};
  }, CHAT);
  for (const word of BANNED) assert.doesNotMatch(outside, word, where);
  for (const word of IN_CHAT) assert.doesNotMatch(inside, word, where + ', Chat panel');
  if (EXPLANATION.test(inside)) assert(labelled, 'the Chat panel says "explanation" without its inference label: ' + where);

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
