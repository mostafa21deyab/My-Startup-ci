"""Model workers never hold the inference store's write lock while a model runs (smoke: "database is locked").

Each test runs one worker with a slow fake model on its own thread while another worker writes to the same
inference store, waiting at most 0.1 s for the lock. A worker that scored inside its write transaction would hold
the lock for the whole batch of slow model calls, and the other worker's write would fail and be logged.
"""

import logging
import time
from threading import Event

from embodiq import early_warning, tspulse
from embodiq.inferences import InferenceStore, evaluated_up_to
from embodiq.store import connect_readonly
from embodiq.workers import Loop
from test_early_warning import FakeForecaster, Named, slowing
from test_tspulse import BANDS, Cell, FakeScorer

SLOW = 0.05  # seconds per model call: a batch of them holds any surrounding lock well past 0.1 s
OTHER_WRITES = []  # the other worker's writes in the running test (run_beside_a_writer clears it)
WRITER_RUNS = Event()  # set while the other worker writes: calibration calls before it only sleep
WRITES_DURING_CALLS = []  # per slow model call: how many times the other worker wrote while it ran


def slow_call():
    """Run a model call that lasts at least SLOW and until the other worker has written twice more (at most 5 s).
    Waiting on the writes, not on a fixed time, keeps the check sound on a loaded machine (P63: one 0.05 s call
    left room for only about 5 writes). If the call held the write lock, those writes would fail and be logged."""
    start, deadline = len(OTHER_WRITES), time.monotonic() + 5
    time.sleep(SLOW)
    if not WRITER_RUNS.is_set():
        return
    while len(OTHER_WRITES) < start + 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    WRITES_DURING_CALLS.append(len(OTHER_WRITES) - start)


class SlowScorer(FakeScorer):
    def errors(self, windows):
        slow_call()
        return super().errors(windows)


class SlowForecaster(FakeForecaster):
    def forecast(self, context, steps):
        slow_call()
        return super().forecast(context, steps)


class SlowNamed(Named):
    def name(self, history, source):
        slow_call()
        return super().name(history, source)


def last_observation(evidence):
    db = connect_readonly(evidence)
    try:
        return db.execute("SELECT max(id) FROM observations").fetchone()[0]
    finally:
        db.close()


def run_beside_a_writer(evidence, inferences, evaluator, consumer, caplog):
    """Run `evaluator` on a worker loop until it has judged every observation, while another worker writes every
    10 ms with a 0.1 s lock wait. Returns (the other worker's writes, both loops)."""
    other = InferenceStore(inferences)
    other.db.execute("PRAGMA busy_timeout=100")
    writes = OTHER_WRITES
    writes.clear(), WRITES_DURING_CALLS.clear()

    def write():
        with other.transaction():
            other.advance("other-worker", len(writes) + 1, {})
        writes.append(1)

    worker = Loop("Slow model", "slow-model", evaluator.step, 0.01, busy=bool)
    writer = Loop("Other writer", "other-writer", write, 0.01)
    done, last = Event(), last_observation(evidence)
    with caplog.at_level(logging.ERROR, logger="embodiq.workers"):
        WRITER_RUNS.set()
        writer.thread.start()
        worker.thread.start()
        deadline = time.monotonic() + 30
        while evaluated_up_to(inferences, consumer) < last and time.monotonic() < deadline:
            done.wait(0.05)
        worker.stop(), writer.stop()
        WRITER_RUNS.clear()
    evaluator.close(), other.close()
    assert evaluated_up_to(inferences, consumer) == last, "the slow worker judged every observation"
    return writes, (worker, writer)


def assert_no_lock_errors(writes, loops, caplog):
    errors = [r.getMessage() for r in caplog.records if r.name == "embodiq.workers"]
    assert errors == [], errors
    assert not any("locked" in r.getMessage() for r in caplog.records)
    assert all(loop.errors == 0 for loop in loops), [loop.status() for loop in loops]
    # The other worker kept writing while each model call ran.
    assert WRITES_DURING_CALLS and min(WRITES_DURING_CALLS) >= 2, WRITES_DURING_CALLS


def test_tspulse_scores_outside_its_write_transaction(tmp_path, caplog):
    evidence, inferences = tmp_path / "evidence.sqlite", tmp_path / "inferences.sqlite"
    pusher = Cell(evidence)
    for index in range(30):
        pusher.healthy(index)
    for _ in range(5):
        pusher.slow()
    pusher.healthy(0)
    pusher.close()
    evaluator = tspulse.HealthEvaluator(evidence, inferences, tspulse.Health(SlowScorer(), BANDS))
    writes, loops = run_beside_a_writer(evidence, inferences, evaluator, tspulse.MODEL_ID, caplog)
    assert_no_lock_errors(writes, loops, caplog)


def test_the_early_warning_forecasts_and_names_causes_outside_its_write_transaction(tmp_path, caplog):
    evidence, inferences = tmp_path / "evidence.sqlite", tmp_path / "inferences.sqlite"
    slowing(evidence)
    evaluator = early_warning.Watcher(evidence, inferences, SlowForecaster(), likely_causes=SlowNamed("A"),
                                       levels={"trend": 0.5, "chronos": 0.5})
    writes, loops = run_beside_a_writer(evidence, inferences, evaluator, early_warning.CONSUMER, caplog)
    assert_no_lock_errors(writes, loops, caplog)


def test_every_layer_runs_on_the_one_shared_worker():
    """One wrapper (`embodiq.workers.Worker`) runs each layer's step loop: status, error and close are the same."""
    from embodiq import baseline, case_memory, explanation, likely_causes, workers
    for layer in (baseline.Monitor, tspulse.Monitor, case_memory.Worker, explanation.Worker, likely_causes.Worker):
        assert issubclass(layer, workers.Worker), layer

    class Runner:
        steps = closed = 0

        def step(self):
            Runner.steps += 1

        def close(self):
            Runner.closed += 1
    worker = workers.Worker("Test layer", "embodiq-test", Runner(), interval=0.01)
    worker.thread.start()
    deadline = time.monotonic() + 5
    while Runner.steps < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    worker.close()
    assert Runner.steps >= 2 and Runner.closed == 1 and worker.status()["state"] == "stopped"
