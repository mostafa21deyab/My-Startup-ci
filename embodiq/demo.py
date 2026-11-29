"""One owned fictional conveyor walkthrough; the local model investigator is off by default."""
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
import json
from pathlib import Path
import socket
import signal
import tempfile
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .collector import collect
from .dashboard import make_server
from .local_model import LocalModel, LocalModelError, settings
from .simulator import conveyor, update


def request(url, route, body=None):
    headers = {}
    if body is not None:
        token = request(url, '/api/incidents')['write_token']
        headers = {'Content-Type': 'application/json', 'X-Embodiq-Token': token, 'Origin': url}
    with urlopen(Request(url + route, None if body is None else json.dumps(body).encode(), headers), timeout=10) as response:
        return json.load(response)


def local_model_ready():
    """Fail before the walkthrough starts when the configured local runtime or model is missing."""
    config = settings()
    model = LocalModel(config['base_url'], config['model'])
    state = model.status()
    hint = f'uv run python -m embodiq setup-model --model {model.profile.id}'
    if state['runtime'] != 'ready':
        raise ValueError(f"{state['error'].split(';')[0]}. Live investigation needs the local model; run: {hint}")
    if state['model'] != 'ready':
        raise ValueError(f'Local model runtime at {model.url} does not serve {model.served_name}. Run: {hint}')
    # Load before automatic mode spends its one attempt (ADR 0003): a cold load can outlast a request budget.
    print(f'Loading local model {model.served_name} (the first load can take a minute)...', flush=True)
    try:
        seconds = model.load()
    except LocalModelError as error:
        raise ValueError(f'Local model {model.served_name} did not load: {error}. Check the runtime, then retry.')
    print(f'Local model loaded in {seconds:.1f} s.', flush=True)


class DemoStopped(Exception):
    pass


def poll(check):
    """Run a readiness check; a 503 (the collector is still creating the evidence file) means not ready yet."""
    try:
        return check()
    except HTTPError as error:
        if error.code != 503:
            raise
        return None


async def ready(check, task, exit_event, timeout=15):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if exit_event.is_set():
            raise DemoStopped()
        if task.done():
            await task
            raise RuntimeError('Demo collector stopped before readiness')
        result = await asyncio.to_thread(poll, check)
        if result:
            return result
        await asyncio.sleep(.1)
    raise RuntimeError('Demo did not receive the required real collected reports before its readiness deadline')


async def demo(live_investigation=False, duration=None, with_robot=False, step_seconds=20.0, packaging=None,
               overheat=None):
    """`packaging`: options for the simulated packaging cell ({"scenario_name", "seed", "run_seconds", "likely_causes"}).
    `overheat`: options for the conveyor's overheat story ({"seed", "settings"}, `embodiq.overheat_demo`)."""
    exit_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for name in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(name, exit_event.set)
    try:
        if overheat is not None:
            from .overheat_demo import overheat_demo
            await overheat_demo(duration, exit_event, **overheat)
        elif packaging is not None:
            from .packaging_demo import packaging_demo
            await packaging_demo(duration, exit_event, **packaging)
        elif with_robot:
            from .robot_demo import robot_demo
            await robot_demo(duration, step_seconds, exit_event)
        else:
            await _demo(live_investigation, duration, exit_event)
    finally:
        for name in (signal.SIGINT, signal.SIGTERM):
            loop.remove_signal_handler(name)


async def owned_conveyor(stack, directory, **scenario):
    """Start the simulated conveyor on a free loopback port and write the demo's own workspace and procedure files
    for it. `scenario`: `conveyor()`'s scenario, seed and settings. Returns (nodes, endpoint, workspace config)."""
    examples = Path(__file__).resolve().parent.parent / 'examples'
    config = json.loads((examples / 'workspace.demo.json').read_text())
    catalog = json.loads((examples / 'procedures.demo.json').read_text())
    # Free-port selection has a short allocation race; retry only our own failed bind.
    for attempt in range(3):
        with socket.socket() as candidate:
            candidate.bind(('127.0.0.1', 0))
            port = candidate.getsockname()[1]
        endpoint = f'opc.tcp://127.0.0.1:{port}/embodiq/'
        try:
            nodes = await stack.enter_async_context(conveyor(endpoint, **scenario))
            break
        except OSError:
            if attempt == 2:
                raise
    config['assets'][0]['endpoint'] = endpoint
    catalog['procedures'][0]['applicability']['endpoint'] = endpoint
    for filename, content in [('workspace.json', config), ('procedures.json', catalog)]:
        (directory / filename).write_text(json.dumps(content, indent=2))
    return nodes, endpoint, config


@asynccontextmanager
async def collected_dashboard(directory, endpoint, config, investigation_config):
    """Serve the demo's dashboard on a free loopback port and run the real collector into `directory`. Yields
    (dashboard URL, collector task). On exit: stop the collector (8 s), stop the dashboard, print the data folder."""
    source = directory / 'evidence.sqlite'
    server = make_server(source, 0, workflow_path=directory / 'workflow.sqlite', workspace_config=config,
                         procedure_catalog=directory / 'procedures.json', investigation_config=investigation_config)
    thread = Thread(target=server.serve_forever, daemon=True, name='embodiq-demo-http')
    thread.start()
    stop = asyncio.Event()
    collector = asyncio.create_task(collect(source, endpoint, stop=stop))
    try:
        yield f'http://127.0.0.1:{server.server_port}', collector
    finally:
        stop.set()
        try:
            await asyncio.wait_for(collector, 8)
        finally:
            await asyncio.to_thread(server.shutdown)
            server.server_close()
            thread.join(timeout=3)
            print(f'Demo stopped. Retained data: {directory}', flush=True)


async def _demo(live_investigation, duration, exit_event):
    directory = Path(tempfile.mkdtemp(prefix='embodiq-demo-'))
    async with AsyncExitStack() as stack:
        nodes, endpoint, config = await owned_conveyor(stack, directory)
        url, collector = await stack.enter_async_context(
            collected_dashboard(directory, endpoint, config, None if live_investigation else {}))
        try:
            if live_investigation:
                await asyncio.to_thread(local_model_ready)
            await ready(lambda: request(url, '/api/overview')['assets'][0]['machine']['state'] == 'running', collector, exit_event)
            # Real token-checked action attaches a baseline before the intended fault.
            await asyncio.to_thread(request, url, '/api/watch', {'enabled': True, 'automatic': live_investigation, 'limit': 1})
            await update(nodes, 6)
            await ready(lambda: request(url, '/api/incidents')['notifications'], collector, exit_event)
            print(f'\nFictional conveyor walkthrough: {url}/?view=overview', flush=True)
            print('Open Notifications → the fault incident → Plans. Enter a local actor label, inspect the fictional approved source, create a shared checklist and complete its first review step.', flush=True)
            print('Exercise: after the reported fault clears, explain why the incident and remaining checklist steps still need a human response. Record your outcome note before resolving.', flush=True)
            agents = request(url, '/api/agents')
            print(f"Investigator: local model {agents['model']} on this machine, bounded automatic mode (1 total attempt)."
                  if live_investigation else 'Investigator: off. This walkthrough makes no model calls and contains no canned model report.', flush=True)
            print(f'Owned demo data/config: {directory}\nCtrl-C stops only this demo; its evidence remains available.', flush=True)
            started = asyncio.get_running_loop().time()
            recovered, reported = False, not live_investigation
            while not exit_event.is_set() and (duration is None or asyncio.get_running_loop().time() - started < duration):
                if collector.done():
                    await collector
                    raise RuntimeError('Demo collector stopped unexpectedly')
                if not reported:
                    runs = (await asyncio.to_thread(request, url, '/api/agents'))['runs']
                    finished = [run for run in runs if run['status'] not in ('queued', 'running')]
                    if finished:
                        reported = True
                        run = finished[0]
                        print(f"Investigation completed by local model {agents['model']}. Review its report in the incident."
                              if run['status'] == 'completed' else
                              f"Investigation {run['status']}: {run.get('error') or 'no report accepted'}", flush=True)
                if not recovered and asyncio.get_running_loop().time() - started >= 12:
                    await update(nodes, 8)
                    recovered = True
                    print('The simulator now reports fault clearance. Team status and checklist progress remain human decisions.', flush=True)
                await asyncio.sleep(.2)
        except DemoStopped:
            pass
