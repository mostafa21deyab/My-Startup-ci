// Served Chromium check of the scorecard in the concept design (#102), run by tests/test_scorecard_evidence_browser.py.
// Argument: a dashboard whose air-leak run ended, with one injected fault detected and one missed.
// The page's own words switch between English and German; the sections' labels are the server's (#96).
const assert = require('node:assert/strict');
const {run} = require('./check-runner.cjs');
const {open, header, themes, local, fits} = require('./concept-page.cjs');

const ENGLISH = {h1: 'Scorecard', facts: ['Fault scenario', 'Seed', 'Machine time', 'Run time', 'Ended'],
                 note: /^Measured values only\. Simulated packaging cell \(.+\): experimental input, not evidence about a real machine\.$/,
                 none: 'None in this run'};
const GERMAN = {h1: 'Auswertung', facts: ['Fehlerszenario', 'Seed', 'Maschinenzeit', 'Laufzeit', 'Beendet'],
                note: /^Nur gemessene Werte\. Simulierte Verpackungszelle \(.+\): experimentelle Eingabe, kein Nachweis über eine reale Maschine\.$/,
                none: 'Keine in diesem Lauf'};

run(async (browser, [base]) => {
  for (const viewport of [{width: 1440, height: 1000}, {width: 390, height: 844}]) {
    const {context, page, errors, requests} = await open(browser, base + '/scorecard', viewport);
    const ready = () => page.locator('header.top .lang-switch').waitFor();
    await ready();
    await header(page);
    await themes(page, 'main section', ready);

    // The same content: every section, the run's facts, the detected and the missed fault.
    assert.match(await page.locator('#run-facts').innerText(), /air-leak/);
    assert.match(await page.locator('#run-facts').innerText(), /46/);
    const sections = page.locator('main section');
    assert(await sections.count() >= 2, 'the sections are all there');
    const incidents = await page.locator('section[aria-labelledby="incident-episodes"]').innerText();
    assert.match(incidents, /Detected/);
    assert.match(incidents, /Missed/);
    assert.match(incidents, /fitting S1-F1/);

    const words = async expected => {
      assert.equal(await page.locator('main h1').innerText(), expected.h1);
      assert.deepEqual(await page.locator('#run-facts dt').allTextContents(), expected.facts);
      assert.match(await page.locator('main .note').first().innerText(), expected.note);
      for (const cell of await page.locator('td.none').allInnerTexts()) assert.equal(cell, expected.none);
    };
    assert(await page.locator('td.none').count() >= 1, 'a section with no rows says so');
    await words(ENGLISH);
    await page.locator('.lang-switch [data-lang="de"]').click();
    assert.equal(await page.evaluate(() => document.documentElement.lang), 'de');
    await words(GERMAN);
    await page.reload();
    await ready();
    await words(GERMAN); // kept on this device
    await page.locator('.lang-switch [data-lang="en"]').click();
    await words(ENGLISH);

    // One time zone, stated once: in the header.
    assert.equal(((await page.locator('body').innerText()).match(/\bUTC\b/g) || []).length, 1, 'UTC stated once');
    // Wide tables scroll inside their section, never the page.
    await fits(page);
    local(base, requests);
    assert.deepEqual(errors, []);
    await context.close();
  }

  // A new viewer picks DE before the site's default language arrives: the late default never undoes the pick.
  // The default (/api/languages) is held; the page asked again in German gets 204 No Content once, so this page stays to be
  // read when the default arrives. A reload then shows the kept pick.
  const context = await browser.newContext();
  const page = await context.newPage();
  const intercepted = (match, handle) => new Promise(resolve => page.route(match, route => resolve(handle(route))));
  const languages = intercepted(url => url.pathname === '/api/languages', route => route);
  const german = url => url.pathname === '/scorecard' && url.searchParams.get('lang') === 'de';
  const refused = intercepted(german, route => route.fulfill({status: 204})); // 204: the browser stays on this page
  await page.goto(base + '/scorecard');
  const late = await languages;
  // A DOM click: Playwright's own click would wait for the navigation it starts, which never ends here.
  await page.locator('.lang-switch [data-lang="de"]').evaluate(button => button.click());
  await refused;
  await page.unroute(german);
  await late.fulfill({json: {site: 'en', languages: ['en', 'de']}});
  await page.evaluate(() => window.Embodiq.ready); // the default has been handled
  assert.equal(await page.evaluate(() => document.documentElement.lang), 'de', 'the late default kept the pick');
  await page.goto(base + '/scorecard');
  await page.waitForFunction(() => new URL(location.href).searchParams.get('lang') === 'de');
  await page.locator('main h1', {hasText: GERMAN.h1}).waitFor();
  await context.close();
  console.log('scorecard concept check passed');
});
