// Served Chromium check of the Live board's Chat panel (#91), run by tests/test_chat_panel.py. The selected
// machine's open episode: its explanation (first section, the rest on demand), path name, evidence chips and safety
// steps in the SOP's approved wording; the suggested questions and a question box on the existing follow-up routes,
// answering as the Workspace does; EN/DE; after the stop takes the warning episode over, the earlier explanation and
// answers marked; the empty state; a phone. The Live wording guard allows "explanation" in this panel only, labelled
// an inference. Arguments: a board with Pusher P1 warned (its warning episode open) and Case sealer S1 running, and
// the steps directory. Step: "stop" (the pusher stops on fault 104 while its warning episode is open).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {guard} = require('./page-guard.cjs');
const {run} = require('./check-runner.cjs');

const PUSHER = '.tile[data-machine="pusher-sim"]', SEALER = '.tile[data-machine="sealer-sim"]';
const CHAT = '#panels [data-panel="chat"]';
const CURRENT = CHAT + ' .msg[data-explanation="current"]', EARLIER = CHAT + ' .msg[data-explanation="before-stop"]';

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
  const chat = page.locator(CHAT);
  // A line as drawn: its text and its evidence chips' IDs.
  const lines = scope => scope.locator('li.line').evaluateAll(items => items.map(li => ({
    text: li.querySelector('p').textContent, evidence: [...li.querySelectorAll('.chip')].map(c => +c.dataset.evidence)})));
  const apiLines = list => list.map(l => ({text: l.text, evidence: l.evidence}));
  // The answer bubble to a question (the newest one asked with that text).
  const answer = question => chat.locator('.msg[data-answer]').filter({has: page.locator('.asked', {hasText: question})}).last();
  const asked = async (on, question) => {
    await on.locator(CHAT + ' .sugg button', {hasText: question}).click();
    await on.locator(CHAT + ' .msg[data-answer]').filter({has: on.locator('.asked', {hasText: question})}).waitFor({timeout: 30000});
    // The thread shows the new answer: scrolled to its end.
    await on.waitForFunction(sel => { const n = document.querySelector(sel);
      return n.scrollHeight > n.clientHeight && n.scrollTop + n.clientHeight >= n.scrollHeight - 2; }, CHAT + ' .thread',
    {timeout: 5000});
  };
  // An answer as drawn equals the API's: question, path name, lines with their evidence, or the refusal; notice.
  const sameAnswer = async (bubble, expected) => {
    assert.equal(await bubble.getAttribute('data-path'), expected.path.code, expected.question);
    assert.equal(await bubble.locator('.shown-path').innerText(), expected.path.label);
    assert.deepEqual(await lines(bubble), apiLines(expected.lines));
    if (expected.status === 'not_in_evidence') assert.equal(await bubble.locator('.refusal').innerText(), expected.refusal);
    assert.equal(await bubble.locator('.notice').innerText(), expected.notice);
    // "Checked against the evidence" only on a model answer that passed the check.
    assert.equal(await bubble.locator('.checked').count(), expected.path.code === 'model_answer' ? 1 : 0);
  };

  await page.goto(board + '/live');
  await page.locator(PUSHER + '[data-selected="true"]').waitFor();
  const pusher = (await api(page, '/api/live?lang=en')).machines.find(m => m.id === 'pusher-sim');
  const episode = pusher.episode.id;
  const warning = () => api(page, '/api/warnings/' + episode + '?lang=en');

  // ---- The explanation: labelled an inference, its path name, its first section; the rest on demand (#98) ----
  await page.locator(CURRENT + ' section[data-section]').first().waitFor({timeout: 30000});
  let shown = await warning();
  const explained = shown.explanation;
  assert.equal(await chat.locator('h2 [data-inference]').innerText(), 'INFERENCE');
  const current = page.locator(CURRENT);
  assert.equal(await current.locator('.who').first().textContent(), explained.title);
  assert.equal(await current.getAttribute('data-path'), explained.path.code);
  assert.equal(await current.locator('.shown-path').innerText(), explained.path.label);
  assert.equal(await current.locator('.notice').innerText(), explained.notice);
  assert.equal(await current.locator('.checked').count(), explained.writer === 'model' ? 1 : 0);
  const sections = current.locator('section[data-section]');
  const [first, ...rest] = explained.sections;
  assert.equal(await sections.first().locator('h4').innerText(), first.heading);
  assert.deepEqual(await lines(sections.first()), apiLines(first.lines));
  assert.equal(await current.locator('section[data-section]:visible').count(), 1, 'a summary: the first section');
  const expand = current.locator('button.expand');
  assert.equal(await expand.getAttribute('aria-expanded'), 'false');
  const safetySteps = explained.sections.flatMap(s => (s.steps || []).filter(step => step.safety));
  assert(safetySteps.length, 'the demo SOP has safety steps');
  assert.match(await expand.innerText(), new RegExp(rest.length + ' more sections.*' + safetySteps.length + ' safety steps'));
  await expand.click();
  assert.equal(await expand.getAttribute('aria-expanded'), 'true');
  assert.deepEqual(await current.locator('section[data-section]:visible h4').allInnerTexts(),
                   explained.sections.map(s => s.heading));
  for (const [k, section] of explained.sections.entries())
    assert.deepEqual(await lines(sections.nth(k)), apiLines(section.lines), section.id);
  // Safety steps: only in the SOP's approved wording, word for word, marked as the owner's safety style (neutral
  // ink, bold, a thick left edge, "⚠ Safety"); in English, the label says the wording is the approved German one.
  const safety = current.locator('li.safety');
  assert.equal(await safety.count(), safetySteps.length);
  for (const [k, step] of safetySteps.entries()) {
    const item = safety.nth(k);
    assert.equal(await item.getAttribute('data-step'), step.id);
    assert.equal(await item.locator('.step-words').innerText(), step.instruction);
    assert.equal(await item.locator('.safety-label').innerText(), '⚠︎ Safety — approved wording (German)');
    const style = await item.evaluate(n => {
      const s = getComputedStyle(n), words = getComputedStyle(n.querySelector('.step-words'));
      return {edge: parseFloat(s.borderLeftWidth), weight: +words.fontWeight};
    });
    assert(style.edge >= 4 && style.weight >= 700, JSON.stringify(style));
  }
  // The opened full text stays open across refreshes, and closes again.
  await polls(page, 2);
  assert.equal(await expand.getAttribute('aria-expanded'), 'true');
  assert.equal(await current.locator('section[data-section]:visible').count(), explained.sections.length);
  await expand.click();
  assert.equal(await current.locator('section[data-section]:visible').count(), 1);

  // ---- Questions: the suggested ones as buttons, and the question box ----
  assert.deepEqual(await chat.locator('.sugg button').allInnerTexts(), shown.follow_up.suggested);
  const [stopQuestion] = shown.follow_up.suggested;
  await asked(page, stopQuestion);
  shown = await warning();
  const byQuestion = q => shown.follow_up.answers.find(a => a.question === q);
  await sameAnswer(answer(stopQuestion), byQuestion(stopQuestion));
  assert.equal(await answer(stopQuestion).getAttribute('data-path'), 'model_answer');
  // A typed question the fake model answers with a number not in the pack: rejected, never shown; the evidence
  // lines answer, labelled with the reason.
  const typed = 'When exactly could it stop?';
  await chat.locator('form.ask input[name="question"]').fill(typed);
  await chat.locator('form.ask button[type="submit"]').click();
  await answer(typed).waitFor({timeout: 30000});
  shown = await warning();
  const rejected = byQuestion(typed);
  assert.equal(rejected.path.code, 'evidence_lines_rejected');
  assert.match(rejected.path.label, /^Evidence lines \(model answer rejected: .*2345/);
  await sameAnswer(answer(typed), rejected);
  assert.doesNotMatch(await chat.innerText(), /2345 h/, 'the rejected answer is never shown');
  assert.equal(await chat.locator('form.ask input[name="question"]').inputValue(), '', 'the box empties once answered');
  // The thread reads top to bottom: the explanation, then each question and its answer in the order asked.
  assert.deepEqual(await chat.locator('.thread > .msg').evaluateAll(nodes => nodes.map(n =>
    n.dataset.explanation ? 'explanation' : n.querySelector('.asked').textContent)), ['explanation', stopQuestion, typed]);

  // ---- The same answers, path names and evidence as the Workspace shows ----
  const workspace = await context.newPage();
  workspace.on('pageerror', error => errors.push(error.message));
  await workspace.goto(board + '/?view=warnings&event=' + encodeURIComponent(episode));
  await workspace.locator('#follow-up-questions .follow-up-answer').nth(1).waitFor({timeout: 30000});
  const there = await workspace.locator('#follow-up-questions .follow-up-answer').evaluateAll(items => items.map(li => ({
    question: li.querySelector('h4').textContent, path: li.querySelector('.shown-path').textContent,
    lines: [...li.querySelectorAll('ul > li')].map(l => ({text: l.querySelector('p').textContent,
      evidence: [...l.querySelectorAll('.citations button')].map(b => +b.textContent.replace('#', ''))}))})));
  for (const item of there) {
    const bubble = answer(item.question);
    assert.equal(await bubble.locator('.shown-path').innerText(), item.path, item.question);
    assert.deepEqual(await lines(bubble), item.lines, item.question);
  }
  assert.deepEqual(there.map(i => i.question).sort(), [stopQuestion, typed].sort());
  await workspace.close();

  // ---- The wording guard: "explanation" only in this panel, labelled an inference; "because"/"weil" nowhere ----
  await guard(page);
  const fails = async (where, word, what) => {
    await page.evaluate(([where, word]) => {
      const probe = document.createElement('span');
      probe.className = 'guard-probe';
      probe.textContent = ' ' + word + ' ';
      document.querySelector(where).append(probe);
    }, [where, word]);
    await assert.rejects(guard(page), assert.AssertionError, what);
    await page.evaluate(() => document.querySelectorAll('.guard-probe').forEach(n => n.remove()));
  };
  await fails('#panels', 'an explanation', '"explanation" outside the chat panel');
  await fails(CHAT + ' .thread', 'because', '"because" inside the chat panel');
  await fails(CHAT + ' .thread', 'weil', '"weil" inside the chat panel');
  await fails('#machines', 'weil', '"weil" outside the chat panel');
  // Without its inference label, the panel may not say "explanation" either.
  await page.evaluate(sel => {
    const tag = document.querySelector(sel + ' h2 [data-inference]');
    window.unlabelled = [tag, tag.parentNode, tag.nextSibling];
    tag.remove();
  }, CHAT);
  await assert.rejects(guard(page), assert.AssertionError, 'an unlabelled chat panel says "explanation"');
  await page.evaluate(() => { const [tag, parent, next] = window.unlabelled; parent.insertBefore(tag, next); });
  await guard(page);

  // ---- German: the panel's words, the explanation, the suggested questions and an answer in German ----
  await page.locator('header .lang-switch [data-lang="de"]').click();
  const german = await api(page, '/api/warnings/' + episode + '?lang=de');
  await page.locator(CURRENT + ' .who', {hasText: german.explanation.title}).waitFor({timeout: 15000});
  assert.equal(await chat.locator('h2 [data-inference]').innerText(), 'INFERENZ');
  assert.equal(await page.locator(CURRENT + ' .shown-path').innerText(), german.explanation.path.label);
  assert.deepEqual(await lines(page.locator(CURRENT + ' section[data-section]').first()),
                   apiLines(german.explanation.sections[0].lines));
  assert.deepEqual(await chat.locator('.sugg button').allInnerTexts(), german.follow_up.suggested);
  const deQuestion = german.follow_up.suggested[0];
  await asked(page, deQuestion);
  const deAnswer = (await api(page, '/api/warnings/' + episode + '?lang=de')).follow_up.answers
    .find(a => a.question === deQuestion);
  assert.equal(deAnswer.language, 'de', 'asked in German, answered in German');
  await sameAnswer(answer(deQuestion), deAnswer);
  await guard(page);
  await page.locator('header .lang-switch [data-lang="en"]').click();
  await page.locator(CURRENT + ' .who', {hasText: explained.title}).waitFor({timeout: 15000});

  // ---- The stop takes the warning episode over: the earlier explanation and answers marked; the chat goes on ----
  ask('stop');
  await page.locator(CURRENT + '[data-kind="fault"]').waitFor({timeout: 45000});
  await page.locator(EARLIER).waitFor({timeout: 30000});
  const record = await api(page, '/api/incidents/' + episode + '?lang=en');
  assert.equal(await page.locator(CURRENT + ' .who').first().textContent(), record.explanation.title);
  assert.deepEqual(await lines(page.locator(CURRENT + ' section[data-section]').first()),
                   apiLines(record.explanation.sections[0].lines));
  const earlier = page.locator(EARLIER);
  assert.equal(await earlier.locator('.mark').innerText(), 'Before the stop');
  assert.equal(await earlier.locator('.who').first().textContent(), record.before_stop.explanation.title);
  assert.deepEqual(await lines(earlier.locator('section[data-section]').first()),
                   apiLines(record.before_stop.explanation.sections[0].lines));
  for (const question of [stopQuestion, typed, deQuestion]) {
    assert.equal(await answer(question).getAttribute('data-before-stop'), 'true', question);
    assert.equal(await answer(question).locator('.mark').innerText(), 'Asked before the stop');
  }
  // In time order: the earlier explanation, the questions asked before the stop, then the stop's explanation.
  const order = () => chat.locator('.thread > .msg').evaluateAll(nodes => nodes.map(n =>
    n.dataset.explanation || n.querySelector('.asked').textContent));
  assert.deepEqual(await order(), ['before-stop', stopQuestion, typed, deQuestion, 'current']);
  const faultQuestion = 'What fault code was reported?';
  assert((await chat.locator('.sugg button').allInnerTexts()).includes(faultQuestion));
  await asked(page, faultQuestion);
  const after = (await api(page, '/api/incidents/' + episode + '?lang=en')).follow_up.answers
    .find(a => a.question === faultQuestion);
  await sameAnswer(answer(faultQuestion), after);
  assert.equal(await answer(faultQuestion).getAttribute('data-before-stop'), 'false');
  assert.equal(await answer(faultQuestion).locator('.mark').count(), 0);
  assert.deepEqual(await order(), ['before-stop', stopQuestion, typed, deQuestion, 'current', faultQuestion]);
  await guard(page);
  // Both explanations opened in full: nothing in the thread is wider than the panel (no text cut off at its edge).
  await page.locator(EARLIER + ' button.expand').click();
  await page.locator(CURRENT + ' button.expand').click();
  assert.deepEqual(await chat.locator('.thread').evaluate(n => {
    const edge = n.getBoundingClientRect().right;
    return {wide: n.scrollWidth > n.clientWidth,
            out: [...n.querySelectorAll('*')].filter(c => c.getBoundingClientRect().right > edge + 0.5).length};
  }), {wide: false, out: 0});
  await page.locator(EARLIER + ' button.expand').click();
  await page.locator(CURRENT + ' button.expand').click();

  // ---- No open episode: the panel says what will appear and when; no question box ----
  const spot = await page.locator(SEALER + ' .t-last').boundingBox();
  await page.mouse.click(spot.x + spot.width / 2, spot.y + spot.height / 2);
  await page.locator(SEALER + '[data-selected="true"]').waitFor();
  await chat.locator('.empty', {hasText: 'When an early warning or a fault opens an episode'}).waitFor();
  assert.match(await chat.locator('.empty').innerText(), /explanation appears here at once.*follow-up questions/s);
  assert.equal(await chat.locator('form.ask:visible').count(), 0);
  assert.equal(await chat.locator('.msg').count(), 0);
  await guard(page);

  // ---- A phone: one column, the chat readable, 44 px targets, no sideways scroll ----
  const phone = await context.newPage();
  phone.on('pageerror', error => errors.push(error.message));
  await phone.setViewportSize({width: 390, height: 844});
  await phone.goto(board + '/live#machine=pusher-sim');
  await phone.locator(CURRENT + ' section[data-section]').first().waitFor({timeout: 30000});
  const box = await phone.locator(CHAT).boundingBox();
  assert(box.x >= 0 && box.x + box.width <= 390, JSON.stringify(box));
  for (const button of await phone.locator(CHAT + ' .sugg button, ' + CHAT + ' form.ask button, ' + CHAT + ' .expand').all()) {
    const target = await button.boundingBox();
    assert(target.height >= 44 - 0.5 && target.width >= 44 - 0.5, JSON.stringify(target));
  }
  await guard(phone);
  assert.deepEqual(errors, []);
  await context.close();
  console.log('chat check passed');
});
