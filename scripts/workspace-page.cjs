// What every Workspace view in the concept design (#100, #101) keeps, for its served-browser checks: the view has
// loaded, the colour rule holds in both themes, and safety steps and errors stand out without colour (owner,
// 2026-11-28).
const assert = require('node:assert/strict');
const {amber, red, grey, hueChroma} = require('./colours.cjs');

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

// Safety steps stand out without red: the step's words bold, a thick neutral left border, and the label
// '⚠ <word>' in neutral ink (owner, 2026-11-28). `steps`: a locator holding them; `label`: the words after the icon.
async function safetyMarked(steps, label, where) {
  const found = await steps.locator('li.safety').evaluateAll(items => items.map(li => {
    const s = getComputedStyle(li), mark = li.querySelector('.safety-label'), words = li.querySelector('.step-words');
    return {border: parseFloat(s.borderLeftWidth), edge: s.borderLeftColor, style: s.borderLeftStyle,
            label: mark && mark.innerText, ink: mark && getComputedStyle(mark).color,
            weight: words && Number(getComputedStyle(words).fontWeight)};
  }));
  assert(found.length > 0, 'a safety step is shown: ' + where);
  for (const step of found) {
    assert(step.border >= 4 && step.style === 'solid', 'a thick left border (' + step.border + ' px): ' + where);
    assert(grey(step.edge) && grey(step.ink), 'neutral, not coloured (' + step.edge + ', ' + step.ink + '): ' + where);
    assert(step.weight >= 700, 'bold words (' + step.weight + '): ' + where);
    assert.match(step.label || '', new RegExp('^⚠\\uFE0E?\\s' + label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '$'), where);
  }
}

// An error is neutral, with an icon and the word 'Error' (in the viewer's language) before its message.
async function errorShown(error, word, message, where) {
  await error.waitFor();
  const shown = await error.evaluate(n => ({icon: !!n.querySelector('.error-mark[aria-hidden="true"]'),
    word: n.querySelector('.error-word')?.innerText, text: n.innerText, role: n.getAttribute('role'),
    ink: getComputedStyle(n).color, edge: getComputedStyle(n).borderLeftColor}));
  assert(shown.icon, 'an error icon: ' + where);
  assert.equal(shown.word, word, where);
  assert.match(shown.text, message, where);
  assert.equal(shown.role, 'alert', where);
  assert(grey(shown.ink) && grey(shown.edge), 'an error is neutral (' + shown.ink + ', ' + shown.edge + '): ' + where);
}

module.exports = {ready, colourRule, inBoth, safetyMarked, errorShown};
