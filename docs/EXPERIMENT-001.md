# Laptop observation experiment · 2026-10-30

Purpose: establish that simulated OPC UA evidence can be collected, retained, inspected, and resumed after interruption. This is a technical experiment, not a test of customer value or industrial realism.

## Results

- `uv run python -m pytest -q`: **14 passed in 14.38 seconds**, on Python 3.10.3 / macOS ARM64.
- `uv run python scripts/experiment.py`: **passed**, 120.5 seconds, **151 observations** and **11 fault-code-42 reports**.
- Observation counts: MotorTemperature 103, Running 24, FaultCode 24. Counts differ because this is a change subscription, not a periodic snapshot table.
- Simulator interruption and recovery verified; collector restart retained observations. Three successful subscriptions, two collector starts and graceful stops, and ten interruption/retry diagnostics, including initial startup retries. Retry diagnostics are multiple reports about unavailable collection, not ten machine faults.
- All recorded observations in this run had receive time, raw DataValue, and numeric status. Quality and null-timestamp edge cases are exercised separately by tests; this normal simulator run does not establish their prevalence in real systems.
- Isolated Chromium 156.0.8078.4: real stored evidence, refresh, mobile width, bad/uncertain quality, missing timestamps, overflow warning, source text escaping, empty storage, API failure, and absence of JavaScript errors checked. Desktop and mobile layouts and the bad-quality view were visually inspected.

The local run artifacts are in `data/experiments/20261030T184036Z-22258/`; browser outputs are in `data/qa/`. These are ignored experimental data, not required source files. Re-run the documented command to produce fresh artifacts.

![Evidence dashboard showing recorded simulator reports and collection diagnostics](images/dashboard.png)

## Reproduce optional browser QA

Start the dashboard against a collected conveyor database. The Python application and normal test suite do not require Node or a browser installation. For the extra isolated UI check, install Playwright in a temporary directory:

```sh
npm install --prefix /tmp/embodiq-ui playwright@1.64.1
PLAYWRIGHT_BROWSERS_PATH=/tmp/embodiq-ui-browsers /tmp/embodiq-ui/node_modules/.bin/playwright install chromium --only-shell
PLAYWRIGHT_BROWSERS_PATH=/tmp/embodiq-ui-browsers EMBODIQ_PLAYWRIGHT_MODULE=/tmp/embodiq-ui/node_modules/playwright node scripts/browser-check.cjs
```

It uses a fresh headless browser and no existing browser profile. Quality/empty/error UI scenarios use explicit test fixtures; the main screenshot uses actual stored simulator observations. `EMBODIQ_DASHBOARD_URL` overrides the default `http://127.0.0.1:8080`.

## What this leaves unresolved

No throughput, lossless delivery, durable OPC UA history, arbitrary type handling, multi-collector operation, authenticated machine identity, synchronized clocks, real machine connectivity, or Pi performance is established. A dashboard cannot infer current process health from historical records. No user comparison was performed, so integration-effort, investigation-time, and interface-value hypotheses remain unvalidated.
