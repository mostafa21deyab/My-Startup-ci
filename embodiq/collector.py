"""Read-only OPC UA subscriptions with explicit interrupted-coverage diagnostics."""

import asyncio
import logging
from uuid import uuid4

from asyncua import Client, ua

from .simulator import ENDPOINT, NAMESPACE, SIGNALS
from .store import Store, utc_now

logger = logging.getLogger(__name__)
HEARTBEAT_INTERVAL = 2


class EvidenceHandler:
    def __init__(self, store, source, endpoint, session_id, namespace=NAMESPACE):
        self.store, self.source, self.endpoint, self.namespace = store, source, endpoint, namespace
        self.failure = None
        self.status_failure = None
        self.session_id = session_id

    def datachange_notification(self, node, _value, data):
        received_at = utc_now()
        try:
            value = data.monitored_item.Value
            self.store.observe(self.source, self.endpoint, self.namespace, node.nodeid.to_string(),
                               str(node.nodeid.Identifier), value, received_at, self.session_id)
            if value.StatusCode is not None and value.StatusCode.value & 0xC80 == 0x480:
                self.store.diagnostic(self.source, self.endpoint, "queue_overflow",
                                      "Source reports discarded notifications; change history is incomplete.", self.session_id)
        except Exception as error:
            # asyncua logs handler exceptions; retain the error so our main task fails visibly.
            self.failure = error

    def status_change_notification(self, status):
        self.status_failure = status.Status


async def pause(stop, seconds):
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except asyncio.TimeoutError:
        pass


async def collect(path, endpoint=ENDPOINT, source="conveyor-sim", stop=None, namespace=NAMESPACE, signals=SIGNALS):
    """Subscribe to `signals` (names in `namespace`) on one OPC UA endpoint; the defaults are the conveyor's."""
    stop = stop or asyncio.Event()
    store = Store(path)
    session_id = None
    try:
        store.diagnostic(source, endpoint, "collector_started", "Coverage starts with delivered observations.")
        while not stop.is_set():
            session_id = uuid4().hex
            handler = EvidenceHandler(store, source, endpoint, session_id, namespace)
            store.diagnostic(source, endpoint, "connection_started", "Awaiting a monitored subscription.", session_id)
            try:
                async with Client(endpoint, timeout=2, watchdog_intervall=0.5) as client:
                    index = await client.get_namespace_index(namespace)
                    subscription = await client.create_subscription(100, handler)
                    for name in signals:
                        await subscription.subscribe_data_change(
                            client.get_node(ua.NodeId(name, index)),
                            queuesize=100, sampling_interval=50)
                    store.diagnostic(source, endpoint, "subscribed",
                                     "100 ms requested publishing; 50 ms sampling; queue 100 per signal. "
                                     "Missed reports are never filled in; no completeness guarantee.", session_id)
                    logger.info("Subscribed to %s", endpoint)
                    next_heartbeat = 0
                    while not stop.is_set():
                        if handler.failure is not None:
                            raise handler.failure
                        if handler.status_failure is not None:
                            raise ConnectionError(str(handler.status_failure))
                        # Liveness read of server status, not polling of machine signals.
                        await client.nodes.server_state.read_value()
                        now = asyncio.get_running_loop().time()
                        if now >= next_heartbeat:
                            store.diagnostic(source, endpoint, "collector_heartbeat",
                                             "Collector monitored this subscription; not a machine observation.", session_id)
                            next_heartbeat = now + HEARTBEAT_INTERVAL
                        await pause(stop, 0.5)
            except (OSError, asyncio.TimeoutError, ua.UaError) as error:
                store.diagnostic(source, endpoint, "coverage_interrupted",
                                 f"{type(error).__name__}: {error}; interval start is detection time, "
                                 "not the exact moment coverage was lost.", session_id)
                logger.warning("Coverage interrupted: %s; retrying", error)
                await pause(stop, 1)
            finally:
                if handler.failure is not None:
                    raise handler.failure
    finally:
        try:
            store.diagnostic(source, endpoint, "collector_stopped", "No coverage claim after this record.", session_id)
        finally:
            store.close()
