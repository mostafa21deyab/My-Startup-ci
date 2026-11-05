"""`embodiq demo --with-robot`: the fictional conveyor and robot in a five-step cross-source story.

Real processes throughout: the conveyor's OPC UA server and collector, a Mosquitto broker with the example
config on a free loopback port, the simulated robot (a Sparkplug B edge node, experimental input), Embodiq's
MQTT recorder as the robot's Primary Host (a subprocess, so it can really be restarted) and the dashboard.
Each step is announced only after the demo has seen its evidence through the dashboard's public HTTP API.
"""

import asyncio
from contextlib import AsyncExitStack, ExitStack
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time

from .broker import find_mosquitto, mosquitto
from .collector import collect
from .dashboard import make_server
from .demo import DemoStopped, request
from .robot import EdgeNode
from .simulator import conveyor, update
from .sparkplug import now_ms

HOST_ID = "embodiq-host"
ROBOT_FAULT = 17
PERIOD = 1.0
ROBOT_LOGIN = ("robot-sim", "robot-sim-demo")
HOST_LOGIN = ("embodiq-host", "embodiq-host-demo")


def free_port():
    with socket.socket() as candidate:
        candidate.bind(("127.0.0.1", 0))
        return candidate.getsockname()[1]


class ScriptedRobot(Thread):
    """The simulated robot, driven by the demo script (experimental input, not machine evidence).

    `fault` makes it report Mode=faulted with FaultCode 17. `present=False` drops its network connection
    abruptly (the broker then publishes its NDEATH Will). When it comes back its birth is lost on the way,
    so Embodiq sees data without a birth and asks for a rebirth, which the robot answers. While its
    Primary Host is offline it holds reports and sends them after its next births as historical.
    """

    def __init__(self, broker, period=PERIOD):
        super().__init__(daemon=True, name="embodiq-demo-robot")
        self.broker, self.period = broker, period
        self.fault, self.present = False, True
        self.stopping, self.error, self.held = Event(), None, []
        self.node = None

    def values(self, picks):
        return {"Mode": "faulted" if self.fault else "picking", "FaultCode": ROBOT_FAULT if self.fault else 0,
                "PickCount": picks}

    def run(self):
        try:
            self._run()
        except Exception as error:  # surfaced by the demo driver
            self.error = error
        finally:
            if self.node:
                self.node.stop()

    def _run(self):
        node, bd_seq, state_timestamp, picks = EdgeNode(self.broker, *ROBOT_LOGIN, primary_host=HOST_ID), 0, None, 0
        node.connect()
        self.node = node
        while not self.stopping.wait(self.period):
            if not self.fault:
                picks += 1
            values = self.values(picks)
            if not self.present:
                if node:
                    bd_seq, state_timestamp = node.bd_seq, node.state_timestamp
                    node.drop()
                    node = self.node = None
                continue
            if node is None:
                node = self.node = EdgeNode(self.broker, *ROBOT_LOGIN, bd_seq=bd_seq + 1, primary_host=HOST_ID,
                                            state_timestamp=state_timestamp)
                node.connect()
                deadline = time.monotonic() + 5
                while not node.host_online and time.monotonic() < deadline:
                    time.sleep(0.02)
                # Its NBIRTH/DBIRTH were "lost in transit": it reports as if born, without a birth Embodiq saw.
                node.born = True
            if not node.host_online:
                if node.born:
                    node = self.node = node.restart()
                self.held.append((values, now_ms()))
                continue
            if not node.born or node.rebirth_requested.is_set():
                node.rebirth_requested.clear()
                node.birth(values)
                for held, captured in self.held:
                    node.data(held, captured)
                self.held.clear()
                continue
            node.data(values)


class Recorder:
    """`embodiq collect-mqtt` as the robot's Primary Host, in its own process so it can really restart."""

    def __init__(self, database, broker, log):
        self.command = [sys.executable, "-m", "embodiq", "collect-mqtt", "--broker", broker, "--source", "robot-sim",
                        "--db", str(database), "--allow-publish", "state", "--allow-publish", "rebirth",
                        "--host-id", HOST_ID, "--username", HOST_LOGIN[0], "--password", HOST_LOGIN[1]]
        self.log, self.process = log, None
        package = str(Path(__file__).resolve().parent.parent)
        self.env = os.environ | {"PYTHONPATH": os.pathsep.join(filter(None, [package, os.environ.get("PYTHONPATH")]))}

    async def start(self):
        # Its own session: Ctrl-C reaches only the demo, which then stops the recorder cleanly.
        self.process = subprocess.Popen(self.command, stdout=subprocess.PIPE, stderr=self.log, text=True,
                                        env=self.env, start_new_session=True)
        line = await asyncio.to_thread(self.process.stdout.readline)
        if "Subscribed" not in line:
            raise RuntimeError(f"The MQTT recorder did not start: {line.strip() or 'see recorder.log'}")

    def running(self):
        return self.process is not None and self.process.poll() is None

    async def stop(self):
        """SIGTERM is a clean stop: it records the stop and publishes STATE offline first."""
        if self.running():
            self.process.terminate()
            try:
                await asyncio.to_thread(self.process.wait, 8)
            except subprocess.TimeoutExpired:
                self.process.kill()
                await asyncio.to_thread(self.process.wait)
        self.process = None


def entries(url):
    return request(url, "/api/timeline?limit=2000")["entries"]


def robot_fault_then_conveyor_stop(url):
    timeline = entries(url)
    fault = [i for i, e in enumerate(timeline)
             if e["source_kind"] == "sparkplug" and f"FaultCode = {ROBOT_FAULT}" in e["summary"]]
    return fault and any(e["source_kind"] == "opc_ua" and e["summary"] == "Running = false" and e["caveat"]
                         for e in timeline[fault[0]:])


def robot_gaps(url):
    return [g for g in request(url, "/api/evidence")["robot_coverage"]["gaps"] if g["scope"] == "robot"]


def recovered_by_rebirth(url):
    evidence = request(url, "/api/evidence")
    rebirths = [p for p in evidence["outgoing_publications"] if p["kind"] == "rebirth"]
    gaps = [g for g in evidence["robot_coverage"]["gaps"] if g["scope"] == "robot"]
    return gaps and gaps[0]["closed_by"] == "mqtt_observed_recovery" and rebirths and \
        rebirths[0]["outcome"] == "confirmed"


async def robot_demo(duration, step_seconds, exit_event):
    find_mosquitto()  # fail first, with the install hint, before starting anything
    directory = Path(tempfile.mkdtemp(prefix="embodiq-robot-demo-"))
    source, workflow = directory / "evidence.sqlite", directory / "workflow.sqlite"
    broker_port, opc_port = free_port(), free_port()
    broker = f"127.0.0.1:{broker_port}"
    endpoint = f"opc.tcp://127.0.0.1:{opc_port}/embodiq/"
    with ExitStack() as sync_stack:
        broker_log = sync_stack.enter_context((directory / "mosquitto.log").open("w"))
        recorder_log = sync_stack.enter_context((directory / "recorder.log").open("w"))
        broker_process = sync_stack.enter_context(mosquitto(broker_port, stdout=broker_log, stderr=broker_log))
        async with AsyncExitStack() as stack:
            nodes = await stack.enter_async_context(conveyor(endpoint))
            await _until(lambda: _accepting(broker_port), exit_event, "Mosquitto did not start; see mosquitto.log",
                         checks=[lambda: broker_process.poll() is None or "Mosquitto exited; see mosquitto.log"])
            server = make_server(source, 0, workflow_path=workflow, investigation_config={})
            thread = Thread(target=server.serve_forever, daemon=True, name="embodiq-robot-demo-http")
            thread.start()
            url = f"http://127.0.0.1:{server.server_port}"
            stop = asyncio.Event()
            task = asyncio.create_task(collect(source, endpoint, "conveyor-sim", stop=stop))
            recorder = Recorder(source, broker, recorder_log)
            robot = ScriptedRobot(broker)
            line = {"tick": 1, "stopped": False}

            async def tick_conveyor():
                # The conveyor keeps reporting every period: running cycles, or a reported stop (tick ≡ 6).
                while True:
                    await asyncio.sleep(PERIOD)
                    if line["stopped"]:
                        line["tick"] += (6 - line["tick"]) % 10
                    else:
                        line["tick"] += 1
                        while line["tick"] % 10 in (6, 7):
                            line["tick"] += 1
                    await update(nodes, line["tick"])

            def health():
                if task.done():
                    return "The conveyor collector stopped unexpectedly"
                if broker_process.poll() is not None:
                    return "Mosquitto exited unexpectedly; see mosquitto.log"
                if robot.error:
                    return f"The simulated robot stopped: {robot.error}"
                if robot.ident is not None and not robot.is_alive():
                    return "The simulated robot stopped unexpectedly"
                return True

            async def until(check, what):
                await _until(check, exit_event, what, checks=[health])

            async def hold():
                await _until(lambda: False, exit_event, None, checks=[health], timeout=step_seconds)

            ticker = asyncio.create_task(tick_conveyor())
            try:
                await recorder.start()
                robot.start()
                print(f"\nFictional conveyor + simulated robot story (experimental input, not machine evidence)\n"
                      f"Evidence page: {url}/evidence\nOwned demo data/config: {directory}", flush=True)

                await until(lambda: {"opc_ua", "sparkplug"} <= {e["source_kind"] for e in entries(url)},
                            "conveyor and robot reports")
                print("Step 1: the conveyor (OPC UA) and the robot (Sparkplug B over MQTT) appear together on "
                      "'Conveyor and robot · one timeline'.", flush=True)
                await hold()

                robot.fault = True
                await until(lambda: any(f"FaultCode = {ROBOT_FAULT}" in e["summary"] for e in entries(url)
                                        if e["source_kind"] == "sparkplug"), "the robot's fault report")
                line["stopped"] = True
                await until(lambda: robot_fault_then_conveyor_stop(url), "the conveyor stop")
                print(f"Step 2: the robot reported FaultCode {ROBOT_FAULT}, then the conveyor reported "
                      "Running = false. Both rows say: \"No causal link established; robot times are "
                      "publisher-asserted.\"", flush=True)
                await hold()
                robot.fault, line["stopped"] = False, False

                robot.present = False
                await until(lambda: any(g["open"] for g in robot_gaps(url)), "the robot-only gap")
                print("Step 3: the robot dropped off the network. 'Robot coverage' shows a robot-only gap "
                      "(machine state unknown, not a fault) while the conveyor keeps reporting.", flush=True)
                await hold()

                robot.present = True
                await until(lambda: recovered_by_rebirth(url), "the rebirth recovery")
                print("Step 4: the robot came back but its birth was lost; Embodiq sent one Node Control/Rebirth "
                      "request. The new birth closed the gap and confirmed the request ('Outgoing "
                      "publications').", flush=True)
                await hold()

                await recorder.stop()
                print("        Embodiq's MQTT recorder (the robot's Primary Host) is restarting; the robot holds "
                      "its reports meanwhile.", flush=True)
                await hold()
                await recorder.start()
                await until(lambda: request(url, "/api/evidence")["late_reports"], "the late held reports")
                print("Step 5: Embodiq's host restarted. The robot's held reports appear in 'Arrived late' "
                      "(time not verified); the collector gap for the restart stays recorded.", flush=True)
                print("Exercise: open a late report's Inspect. Which time is Embodiq's, and which is only the "
                      "robot's claim? Why does the late data not close the gap?", flush=True)
                print("Ctrl-C stops this demo; its evidence remains available.", flush=True)

                started = time.monotonic()
                while duration is None or time.monotonic() - started < duration:
                    await _until(lambda: False, exit_event, None, checks=[health,
                                 lambda: recorder.running() or "The MQTT recorder stopped unexpectedly"],
                                 timeout=0.5)
            except DemoStopped:
                pass
            finally:
                ticker.cancel()
                robot.stopping.set()
                if robot.ident is not None:
                    await asyncio.to_thread(robot.join, 8)
                await recorder.stop()
                stop.set()
                try:
                    await asyncio.wait_for(task, 8)
                finally:
                    await asyncio.to_thread(server.shutdown)
                    server.server_close()
                    thread.join(timeout=3)
                    print(f"Demo stopped. Retained data: {directory}", flush=True)


def _accepting(port):
    try:
        socket.create_connection(("127.0.0.1", port), 0.2).close()
        return True
    except OSError:
        return False


async def _until(check, exit_event, what, checks=(), timeout=20):
    """Poll `check` until true; stop on Ctrl-C, on a failed health check, or (with `what`) at the deadline."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if exit_event.is_set():
            raise DemoStopped()
        for health in checks:
            status = health()
            if status is not True:
                raise RuntimeError(status)
        if await asyncio.to_thread(check):
            return
        await asyncio.sleep(0.1)
    if what:
        raise RuntimeError(f"Demo did not observe {what} through the dashboard before its deadline")
