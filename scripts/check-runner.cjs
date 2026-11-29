// Shared runner for the served-browser *-check.cjs scripts: launches headless Chromium from the Playwright module
// the Python wrapper names (EMBODIQ_PLAYWRIGHT_MODULE), hands the check the browser and its arguments, closes the
// browser, and exits non-zero on any failure.
const {chromium} = require(process.env.EMBODIQ_PLAYWRIGHT_MODULE || 'playwright');

function run(check) {
  (async () => {
    const browser = await chromium.launch({headless: true});
    try {
      await check(browser, process.argv.slice(2));
    } finally {
      await browser.close();
    }
  })().catch(error => { console.error(error); process.exit(1); });
}

module.exports = {run};
