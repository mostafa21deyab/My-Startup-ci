"""Model workers: each inference layer (bands, TSPulse, early warning, likely causes, case memory, incident
explanation) runs one `step` at a time on its own server thread. An error in a step is never silent: it is logged
once per distinct message (with its traceback) and kept as the worker's status, which `/api/agents` and the
scorecard show. The loop keeps going, so a passing problem (a locked file) clears on the next good step."""

import logging
from threading import Event, Thread

from .store import utc_now

LOG = logging.getLogger("embodiq.workers")


class Loop:
    """Runs `step()` on a daemon thread every `interval` seconds (at once again while `busy(result)` holds) until
    stopped. `label` names the layer as people see it."""

    def __init__(self, label, name, step, interval=0.25, busy=lambda result: False):
        self.label, self.step, self.interval, self.busy = label, step, interval, busy
        self.stopped = Event()
        self.error = self.since = None
        self.errors = 0
        self.thread = Thread(target=self.run, daemon=True, name=name)

    def run(self):
        while not self.stopped.is_set():
            try:
                result = self.step()
                self.error = None
            except Exception as error:  # noqa: BLE001 - shown, never swallowed
                self.failed(error)
                result = None
            if not self.busy(result):
                self.stopped.wait(self.interval)

    def failed(self, error):
        text = f"{type(error).__name__}: {error}"
        if text != self.error:
            LOG.error("%s worker error: %s", self.label, text, exc_info=error)
        self.error, self.since = text, utc_now()
        self.errors += 1

    def status(self):
        """{worker, state: running | error | stopped, error, errors (count), since (last error)}."""
        state = "error" if self.error else "running" if self.thread.is_alive() else "stopped"
        return {"worker": self.label, "state": state, "error": self.error, "errors": self.errors,
                "since": self.since}

    def stop(self):
        self.stopped.set()
        if self.thread.is_alive():
            self.thread.join(timeout=10)


class Worker:
    """One inference layer's `runner` (an object with `step()`, and `close()` when it holds files) run by a `Loop`
    on its own server thread. `thread` is started by the server; `error` and `status()` feed /api/agents and the
    scorecard; `close()` stops the loop, then closes the runner. Open the runner's stores before the thread starts:
    two first opens of one inference store at once can find it locked."""

    def __init__(self, label, name, runner, interval=0.25, busy=lambda result: False):
        self.runner, self.interval = runner, interval
        self.loop = Loop(label, name, runner.step, interval, busy)
        self.thread = self.loop.thread

    @property
    def error(self):
        return self.loop.error

    def status(self):
        return self.loop.status()

    def close(self):
        self.loop.stop()
        if hasattr(self.runner, "close"):
            self.runner.close()
