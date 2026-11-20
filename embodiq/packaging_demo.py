"""`embodiq demo --packaging`: the simulated packaging cell plays one seeded fault scenario on the live board.

Real processes throughout: one OPC UA server and collector per station (infeed, pusher, sealer, air line), a
Mosquitto broker on a free loopback port, the simulated robot as palletizer (a Sparkplug B edge node) with
Embodiq's MQTT recorder as its Primary Host, and the dashboard. Each step is announced only after the demo has
seen its evidence through the dashboard's public HTTP API.

The injected faults go only to the truth store (`truth.sqlite`, see `embodiq.truth`), never to evidence or the
workflow store. Deviations from the healthy baseline go to the inference store (`inferences.sqlite`, see
`embodiq.inferences`). Only the dashboard's scorecard reads the truth, through `truth.read_run`, so nothing is reachable until
the run ends (when playback ends, or on Ctrl-C).
"""

import asyncio
from contextlib import AsyncExitStack, ExitStack
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
from threading import Event, Thread
import time

from .baseline import healthy_bands
from .broker import accepting, find_mosquitto, free_port, mosquitto
from .collector import collect
from .dashboard import make_server
from .demo import DemoStopped, request
from .fault_scenarios import load_scenario
from .mqtt_recorder import HOST_ID
from .packaging import (NAMESPACE, PALLETIZER, PERIOD, STATIONS, TRANSFER_TIMEOUT, plan, play, station_server,
                        write_sample)
from .robot import SimulatedRobot
from .robot_demo import ROBOT_LOGIN, Recorder, _until
from .truth import TruthStore

LOCATION = "Packaging cell 1 (fictional)"
LABELS = {"infeed": "Conveyor · OPC UA", "pusher": "Pneumatic station · OPC UA",
          "sealer": "Pneumatic station · OPC UA", "air-line": "Compressed air · OPC UA"}


def areas():
    """The static area config: one area, one line, every station in cell order."""
    machines = [{"id": spec["source"], "name": spec["name"], "source_label": LABELS[station]}
                for station, spec in STATIONS.items()]
    machines.insert(3, {"id": PALLETIZER["source"], "name": PALLETIZER["name"],
                        "source_label": "Robot · Sparkplug B over MQTT"})
    return [{"name": "Packaging", "lines": [{"name": "Cell 1", "machines": machines}]}]


def workspace(endpoints):
    return {"assets": [{"source": STATIONS[station]["source"], "endpoint": endpoint, "name": STATIONS[station]["name"],
                        "location": LOCATION, "demo": True, "response_team": "Packaging cell response (demo)",
                        "stakeholders": ["Demo operators", "Demo maintenance"]}
                       for station, endpoint in endpoints.items()]}


class Palletizer(Thread):
    """The public simulated robot as palletizer: picks while the cell runs, reports stopped when it stops."""

    def __init__(self, broker, period=0.5):
        super().__init__(daemon=True, name="embodiq-packaging-palletizer")
        self.robot = SimulatedRobot(broker, *ROBOT_LOGIN, primary_host=HOST_ID)
        self.period, self.mode = period, "picking"
        self.stopping, self.error = Event(), None

    def run(self):
        try:
            self.robot.start()
            while not self.stopping.wait(self.period):
                self.robot.clear() if self.mode == "picking" else self.robot.stop_machine()
                self.robot.tick()
        except Exception as error:  # surfaced by the demo driver
            self.error = error
        finally:
            self.robot.stop()


def machines(url):
    return {m["id"]: m for m in request(url, "/api/live")["machines"]}


async def packaging_demo(duration, exit_event, scenario_name="air-leak", seed=None, run_seconds=60):
    scenario = load_scenario(scenario_name)  # fail before starting anything
    find_mosquitto()
    seed = scenario["seed"] if seed is None else seed
    timing = plan(scenario, run_seconds)
    samples = list(play(scenario, seed, run_seconds))
    timeout = next(((s["index"], station) for s in samples for station, report in s["stations"].items()
                    if report["FaultCode"] == TRANSFER_TIMEOUT), None)
    directory = Path(tempfile.mkdtemp(prefix="embodiq-packaging-demo-"))
    evidence, workflow = directory / "evidence.sqlite", directory / "workflow.sqlite"
    broker_port = free_port()
    broker = f"127.0.0.1:{broker_port}"
    endpoints = {station: f"opc.tcp://127.0.0.1:{free_port()}/embodiq/{station}/" for station in STATIONS}
    with ExitStack() as sync_stack:
        broker_log = sync_stack.enter_context((directory / "mosquitto.log").open("w"))
        recorder_log = sync_stack.enter_context((directory / "recorder.log").open("w"))
        broker_process = sync_stack.enter_context(mosquitto(broker_port, stdout=broker_log, stderr=broker_log))
        truth = sync_stack.enter_context(TruthStore(directory / "truth.sqlite"))
        async with AsyncExitStack() as stack:
            nodes = {station: await stack.enter_async_context(
                station_server(endpoint, station, samples[0]["stations"][station]))
                for station, endpoint in endpoints.items()}
            await _until(lambda: accepting(broker_port), exit_event, "Mosquitto did not start; see mosquitto.log",
                         checks=[lambda: broker_process.poll() is None or "Mosquitto exited; see mosquitto.log"])
            server = make_server(evidence, 0, workflow_path=workflow, workspace_config=workspace(endpoints),
                                 investigation_config={}, live_areas=areas(),
                                 truth_path=directory / "truth.sqlite", baseline=healthy_bands(),
                                 inference_path=directory / "inferences.sqlite")
            thread = Thread(target=server.serve_forever, daemon=True, name="embodiq-packaging-demo-http")
            thread.start()
            url = f"http://127.0.0.1:{server.server_port}"
            stop = asyncio.Event()
            collectors = [asyncio.create_task(collect(
                evidence, endpoint, STATIONS[station]["source"], stop=stop,
                namespace=NAMESPACE.format(station=station), signals=STATIONS[station]["signals"]))
                for station, endpoint in endpoints.items()]
            recorder = Recorder(evidence, broker, recorder_log, source=PALLETIZER["source"])
            palletizer = Palletizer(broker)
            run, playback = None, None

            async def play_back(run, start):
                """Write each sample on an absolute schedule (no drift); the faulted station reports first."""
                began = asyncio.get_running_loop().time()
                for sample in samples:
                    delay = began + sample["index"] * PERIOD - asyncio.get_running_loop().time()
                    if delay > 0:
                        await asyncio.sleep(delay)
                    for fault in sample["onsets"]:
                        truth.fault_began(run, fault, sample["machine_hours"])
                    source_time = start + timedelta(hours=sample["machine_hours"])
                    now = datetime.now(timezone.utc)
                    for station in sorted(STATIONS, key=lambda name: not sample["stations"][name]["FaultCode"]):
                        await write_sample(nodes[station], sample["stations"][station], source_time, now)
                    palletizer.mode = sample["palletizer"]

            def health():
                if any(task.done() for task in collectors):
                    return "A station collector stopped unexpectedly"
                if broker_process.poll() is not None:
                    return "Mosquitto exited unexpectedly; see mosquitto.log"
                if palletizer.error:
                    return f"The simulated palletizer stopped: {palletizer.error}"
                if palletizer.ident is not None and not palletizer.is_alive():
                    return "The simulated palletizer stopped unexpectedly"
                if recorder.process is not None and not recorder.running():
                    return "The MQTT recorder stopped unexpectedly; see recorder.log"
                if playback is not None and playback.done() and not playback.cancelled() and playback.exception():
                    return f"Playback stopped: {playback.exception()}"
                return True

            async def until(check, what, seconds=20):
                await _until(check, exit_event, what, checks=[health], timeout=seconds)

            try:
                await recorder.start()
                palletizer.start()
                print(f"\nSimulated packaging cell (experimental input, not machine evidence)\n"
                      f"Live board: {url}/live\nOwned demo data/config: {directory}\n"
                      f"Fault scenario: {scenario['name']} (seed {seed}), {timing['machine_hours']:g} h of machine "
                      f"time in about {timing['run_seconds']:g} s", flush=True)
                ids = [spec["source"] for spec in STATIONS.values()] + [PALLETIZER["source"]]
                await until(lambda: all(machines(url).get(m, {}).get("reported_state") == "Running" for m in ids),
                            "every station Running on the live board", 30)
                # Real token-checked action attaches the incident baseline before playback begins.
                await asyncio.to_thread(request, url, "/api/watch", {"enabled": True, "automatic": False, "limit": 1})
                start = datetime.now(timezone.utc)
                run = truth.start_run(scenario, seed, run_seconds, machine_start=start)
                playback = asyncio.create_task(play_back(run, start))
                print("Step 1: the infeed, pusher, sealer, palletizer and air line appear Running on the live board, "
                      "in area Packaging, line Cell 1.", flush=True)
                if timeout:
                    index, station = timeout
                    source, name = STATIONS[station]["source"], STATIONS[station]["name"]
                    seconds = index * PERIOD + 20
                    await until(lambda: machines(url)[source]["deviations"], f"a deviation on {name}", seconds)
                    deviation = machines(url)[source]["deviations"][0]
                    print(f"Step 2: {name} is still Running, but its {deviation['signal']} left its healthy baseline "
                          f"for this line speed. {deviation['label']}. A deviation is an inference from the "
                          "healthy bands, not a reported state.", flush=True)
                    await until(lambda: (machines(url)[source]["reported_state"], machines(url)[source]["fault_code"])
                                == ("Faulted", TRANSFER_TIMEOUT), f"{name} Faulted with fault 104", seconds)
                    around = [spec["source"] for other, spec in STATIONS.items() if other not in (station, "air-line")]
                    around.append(PALLETIZER["source"])
                    await until(lambda: all(machines(url)[m]["reported_state"] == "Stopped" for m in around),
                                f"the stations around {name} Stopped")
                    print(f"Step 3: {name}'s stroke time rose until it reported fault 104 (transfer timeout, stroke "
                          "over 1000 ms). It is Faulted; the stations around it report Stopped.", flush=True)
                    await until(lambda: any(i["kind"] == "fault" and i["source"] == source
                                            for i in request(url, "/api/incidents")["incidents"]),
                                f"the fault 104 incident episode for {name}")
                    print(f"Step 4: fault 104 opened an incident episode in the workspace: {url}/?view=incidents",
                          flush=True)
                await until(lambda: playback.done(), "the end of playback", timing["run_seconds"] + 20)
                truth.end_run(run)
                print(f"Run ended: {timing['machine_hours']:g} h of machine time played. The injected faults are "
                      f"now shown against what Embodiq showed.\nScorecard: {url}/scorecard", flush=True)
                print("Ctrl-C stops this demo; its evidence remains available.", flush=True)
                held = time.monotonic()
                while duration is None or time.monotonic() - held < duration:
                    await _until(lambda: False, exit_event, None, checks=[health], timeout=0.5)
            except DemoStopped:
                pass
            finally:
                if playback is not None:
                    playback.cancel()
                    await asyncio.gather(playback, return_exceptions=True)
                if run is not None:
                    truth.end_run(run)  # a stopped run has ended too
                palletizer.stopping.set()
                if palletizer.ident is not None:
                    await asyncio.to_thread(palletizer.join, 8)
                await recorder.stop()
                stop.set()
                try:
                    await asyncio.wait_for(asyncio.gather(*collectors), 8)
                finally:
                    await asyncio.to_thread(server.shutdown)
                    server.server_close()
                    thread.join(timeout=3)
                    print(f"Demo stopped. Retained data: {directory}", flush=True)
