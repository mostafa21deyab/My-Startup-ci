"""One owned, keyless-by-default fictional conveyor walkthrough."""
import asyncio
from contextlib import AsyncExitStack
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
from .simulator import conveyor, update


def request(url, route, body=None):
    headers = {}
    if body is not None:
        token = request(url, '/api/incidents')['write_token']
        headers = {'Content-Type': 'application/json', 'X-Embodiq-Token': token, 'Origin': url}
    with urlopen(Request(url + route, None if body is None else json.dumps(body).encode(), headers), timeout=10) as response:
        return json.load(response)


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


async def demo(live_investigation=False, duration=None, with_robot=False, step_seconds=20.0, packaging=None):
    """`packaging`: options for the simulated packaging cell ({"scenario_name", "seed", "run_seconds"})."""
    exit_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for name in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(name, exit_event.set)
    try:
        if packaging is not None:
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


async def _demo(live_investigation, duration, exit_event):
    directory = Path(tempfile.mkdtemp(prefix='embodiq-demo-'))
    source, workflow = directory / 'evidence.sqlite', directory / 'workflow.sqlite'
    examples = Path(__file__).resolve().parent.parent / 'examples'
    config = json.loads((examples / 'workspace.demo.json').read_text())
    catalog = json.loads((examples / 'procedures.demo.json').read_text())
    async with AsyncExitStack() as stack:
        # Free-port selection has a short allocation race; retry only our own failed bind.
        for attempt in range(3):
            with socket.socket() as candidate:
                candidate.bind(('127.0.0.1', 0))
                port = candidate.getsockname()[1]
            endpoint = f'opc.tcp://127.0.0.1:{port}/embodiq/'
            try:
                nodes = await stack.enter_async_context(conveyor(endpoint))
                break
            except OSError:
                if attempt == 2:
                    raise
        config['assets'][0]['endpoint'] = endpoint
        catalog['procedures'][0]['applicability']['endpoint'] = endpoint
        for filename, content in [('workspace.json', config), ('procedures.json', catalog)]:
            (directory / filename).write_text(json.dumps(content, indent=2))
        server = make_server(source, 0, workflow_path=workflow, workspace_config=config,
            procedure_catalog=directory / 'procedures.json', investigation_config=None if live_investigation else {})
        thread = Thread(target=server.serve_forever, daemon=True, name='embodiq-demo-http')
        thread.start()
        url = f'http://127.0.0.1:{server.server_port}'
        stop = asyncio.Event()
        task = asyncio.create_task(collect(source, endpoint, stop=stop))
        try:
            if live_investigation and request(url, '/api/agents')['availability'] != 'configured':
                raise ValueError('Live investigation requires privately configured OPENAI_API_KEY and explicit EMBODIQ_OPENAI_MODEL. Use the default keyless demo without --live-investigation.')
            await ready(lambda: request(url, '/api/overview')['assets'][0]['machine']['state'] == 'running', task, exit_event)
            # Real token-checked action attaches a baseline before the intended fault.
            await asyncio.to_thread(request, url, '/api/watch', {'enabled': True, 'automatic': live_investigation, 'limit': 1})
            await update(nodes, 6)
            await ready(lambda: request(url, '/api/incidents')['notifications'], task, exit_event)
            print(f'\nFictional conveyor walkthrough: {url}/?view=overview', flush=True)
            print('Open Notifications → the fault incident → Plans. Enter a local actor label, inspect the fictional approved source, create a shared checklist and complete its first review step.', flush=True)
            print('Exercise: after the reported fault clears, explain why the incident and remaining checklist steps still need a human response. Record your outcome note before resolving.', flush=True)
            print('Investigator: real bounded automatic mode (1 total attempt).' if live_investigation else 'Investigator: Not configured. This keyless walkthrough makes no provider calls and contains no canned model report.', flush=True)
            print(f'Owned demo data/config: {directory}\nCtrl-C stops only this demo; its evidence remains available.', flush=True)
            started = asyncio.get_running_loop().time()
            recovered = False
            while not exit_event.is_set() and (duration is None or asyncio.get_running_loop().time() - started < duration):
                if task.done():
                    await task
                    raise RuntimeError('Demo collector stopped unexpectedly')
                if not recovered and asyncio.get_running_loop().time() - started >= 12:
                    await update(nodes, 8)
                    recovered = True
                    print('The simulator now reports fault clearance. Team status and checklist progress remain human decisions.', flush=True)
                await asyncio.sleep(.2)
        except DemoStopped:
            pass
        finally:
            stop.set()
            try:
                await asyncio.wait_for(task, 8)
            finally:
                await asyncio.to_thread(server.shutdown)
                server.server_close()
                thread.join(timeout=3)
                print(f'Demo stopped. Retained data: {directory}', flush=True)
