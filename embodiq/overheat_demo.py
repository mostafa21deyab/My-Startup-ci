"""`embodiq demo --conveyor-scenario overheat`: the simulated conveyor's overheat story (#78) in under 60 s of wall
clock. Simulated, physics simplified (docs/conveyor-motor.md).

The demo starts the simulator, the collector and the dashboard, prints the board URL once the conveyor reports
running, then advances one report per `report_spacing` of wall clock. It prints each of four moments only after the
dashboard API shows it, with the source time and collector receive time read from that API:

1. Motor current up: the first current report from the overload on above every healthy current report.
2. Temperature rising: the first temperature report from the overload on above the healthy maximum plus a margin of
   3 × the temperature sensor sd. The margin keeps sensor noise on the overload's first report from counting as the
   rise (#81: 41 of seeds 0-199 put report 5's noisy reading above the five healthy ones).
3. Fault code reported: the first non-zero fault code report.
4. Conveyor Stopped: the first Running = false report.

Healthy reports are the reports before the injected overload began. The demo knows that report because it plays the
scenario; no machine report carries it. Observations only: nothing printed links one moment to another (ADR 0001).
"""
import asyncio
import bisect
from contextlib import AsyncExitStack
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
from threading import Thread
from urllib.parse import quote

from .collector import collect
from .dashboard import make_server
from .demo import DemoStopped, owned_conveyor, poll, ready, request
from .simulator import MOTOR, update

MOMENTS = ("Motor current up", "Temperature rising", "Fault code reported", "Conveyor Stopped")
MARGIN_SDS = 3  # temperature margin over the healthy maximum, in temperature sensor sds
STORY_SECONDS = 60.0  # each moment's deadline, wall clock from the overload's first report
INCIDENT_SECONDS = 15.0


class MomentMissed(RuntimeError):
    """The dashboard API did not show a moment of the story before its deadline."""

    def __init__(self, moment, seconds, overload_report):
        self.moment, self.seconds = moment, seconds
        super().__init__(
            f'The dashboard API did not show "{moment}" within {seconds:g} s of wall clock after report '
            f'{overload_report}, the overload\'s first report. Check the collector and dashboard; with a custom '
            '--overload-multiple, pick one that trips the conveyor inside 60 s.')


def clock(time):
    return time.astimezone(timezone.utc).strftime('%H:%M:%S.%f')[:-3] + ' UTC'


def first_overload_report(parameters):
    """Report k plays machine time k · machine_time_per_report; the overload holds from `overload_start` (min)."""
    report = 0
    while report * parameters['machine_time_per_report'] < parameters['overload_start'] * 60:
        report += 1
    return report


def find_moments(rows, report_of, overload_report):
    """The four moments' rows (None while not shown) and the healthy maxima, from dashboard API observation rows.
    `report_of(row)`: the report a row belongs to, from its source timestamp."""
    rows = sorted(rows, key=lambda row: (row['received_at'], row['id']))
    healthy = {name: max((json.loads(row['value_json']) for row in rows if row['signal'] == name
                          and 0 <= report_of(row) < overload_report), default=None)
               for name in ('MotorCurrent', 'MotorTemperature')}
    margin = MARGIN_SDS * MOTOR['temperature_noise']
    late = [(row, json.loads(row['value_json'])) for row in rows if report_of(row) >= overload_report]
    tests = [
        lambda signal, value: (signal == 'MotorCurrent' and healthy['MotorCurrent'] is not None
                               and value > healthy['MotorCurrent']),
        lambda signal, value: (signal == 'MotorTemperature' and healthy['MotorTemperature'] is not None
                               and value > healthy['MotorTemperature'] + margin),
        lambda signal, value: signal == 'FaultCode' and value != 0,
        lambda signal, value: signal == 'Running' and value is False,
    ]
    found = [next((row for row, value in late if test(row['signal'], value)), None) for test in tests]
    return found, healthy


def moment_line(index, row, previous, healthy, report, parameters):
    value = json.loads(row['value_json'])
    sd = MOTOR['temperature_noise']
    detail = [f'{value:.2f} A, first report above the healthy maximum {healthy["MotorCurrent"]:.2f} A',
              f'{value:.1f} °C, first report above the healthy maximum {healthy["MotorTemperature"]:.1f} °C + '
              f'margin {round(MARGIN_SDS * sd, 6):g} °C ({MARGIN_SDS} × sensor sd {sd:g} °C)',
              f'fault code {value}', 'Running = false'][index]
    received = datetime.fromisoformat(row['received_at'])
    gap = 'first moment' if previous is None else \
        f'gap +{(received - datetime.fromisoformat(previous["received_at"])).total_seconds():.1f} s'
    minutes = (report * parameters['machine_time_per_report'] - parameters['overload_start'] * 60) / 60
    return (f'Moment {index + 1} of 4 | {MOMENTS[index]} | {detail} | '
            f'source {clock(datetime.fromisoformat(row["source_timestamp"]))} | received {clock(received)} | {gap} | '
            f'machine +{round(minutes, 3):g} min since the injected overload began')


async def overheat_demo(duration, exit_event, seed=0, settings=None, deadline=STORY_SECONDS):
    """`settings`: the overheat scenario's settings (`overload_multiple`, `overload_start`). `deadline`: seconds of
    wall clock after the overload's first report within which the dashboard must show each moment
    (`MomentMissed` otherwise)."""
    settings = dict(settings or {})
    parameters = {**MOTOR, **settings}
    overload_report = first_overload_report(parameters)
    if overload_report < 1:
        raise ValueError('The overheat story needs at least one healthy report: --overload-start must be above 0')
    directory = Path(tempfile.mkdtemp(prefix='embodiq-overheat-demo-'))
    source, workflow = directory / 'evidence.sqlite', directory / 'workflow.sqlite'
    loop = asyncio.get_running_loop()
    began = datetime.now(timezone.utc)
    written = [began]  # report k's write starts at written[k]; its source timestamp is set just after
    async with AsyncExitStack() as stack:
        nodes, endpoint, config = await owned_conveyor(stack, directory, scenario='overheat', seed=seed,
                                                       settings=settings)
        server = make_server(source, 0, workflow_path=workflow, workspace_config=config,
                             procedure_catalog=directory / 'procedures.json', investigation_config={})
        thread = Thread(target=server.serve_forever, daemon=True, name='embodiq-overheat-demo-http')
        thread.start()
        url = f'http://127.0.0.1:{server.server_port}'
        stop = asyncio.Event()
        task = asyncio.create_task(collect(source, endpoint, stop=stop))
        overload_at = {}
        reporter = narration = None

        def report_of(row):  # -1: no source timestamp, so no report (never healthy, never a moment)
            if not row.get('source_timestamp'):
                return -1
            return bisect.bisect_right(written, datetime.fromisoformat(row['source_timestamp'])) - 1

        async def advance():
            tick, due = 0, loop.time()
            while True:
                due += parameters['report_spacing']
                await asyncio.sleep(max(0.0, due - loop.time()))
                tick += 1
                written.append(datetime.now(timezone.utc))
                if tick == overload_report:
                    overload_at['time'] = loop.time()
                await update(nodes, tick, 'overheat', seed, settings)

        def observations():
            route = f'/api/evidence?limit=2000&start={quote(began.isoformat())}'
            sources = request(url, route)['investigation']['sources']
            return sources[0]['observations'] if sources else []

        async def narrate():
            shown = []
            while len(shown) < 4:
                if 'time' in overload_at and loop.time() - overload_at['time'] > deadline:
                    raise MomentMissed(MOMENTS[len(shown)], deadline, overload_report)
                rows = await asyncio.to_thread(poll, observations)
                if rows:
                    found, healthy = find_moments(rows, report_of, overload_report)
                    for index in range(len(shown), 4):
                        if found[index] is None:
                            break
                        print(moment_line(index, found[index], shown[-1] if shown else None, healthy,
                                          report_of(found[index]), parameters), flush=True)
                        shown.append(found[index])
                await asyncio.sleep(.1)
            print(f'All four moments shown {loop.time() - started:.1f} s after the board URL (limit 60 s). '
                  'The conveyor stays Faulted and Stopped; nothing restarts it.', flush=True)
            waited = loop.time()
            while not (await asyncio.to_thread(request, url, '/api/incidents'))['notifications']:
                if loop.time() - waited > INCIDENT_SECONDS:
                    raise MomentMissed('Fault incident', INCIDENT_SECONDS, overload_report)
                await asyncio.sleep(.2)
            print(f'The fault code opened a fault incident: {url}/?view=incidents', flush=True)

        try:
            await ready(lambda: request(url, '/api/overview')['assets'][0]['machine']['state'] == 'running', task,
                        exit_event)
            # Real token-checked action: incident detection on, before the story starts; no automatic investigation.
            await asyncio.to_thread(request, url, '/api/watch', {'enabled': True, 'automatic': False, 'limit': 1})
            spacing, minute = parameters['report_spacing'], parameters['machine_time_per_report'] / 60
            print(f'\nConveyor overheat story (simulated, physics simplified; docs/conveyor-motor.md), seed {seed}.\n'
                  f'One report every {spacing:g} s of wall clock = {minute:g} machine min. The injected overload '
                  f'begins with report {overload_report}; no machine report carries it.\n'
                  'Each moment prints only after the dashboard API shows it, with its times from that API. '
                  'Observations only.', flush=True)
            print(f'Conveyor overheat board: {url}/evidence', flush=True)
            print(f'Owned demo data/config: {directory}\nCtrl-C stops only this demo; its evidence remains available.',
                  flush=True)
            started = loop.time()
            reporter, narration = asyncio.create_task(advance()), asyncio.create_task(narrate())
            while not exit_event.is_set() and (duration is None or loop.time() - started < duration):
                for job in (task, reporter, narration):
                    if job.done():
                        job.result()  # raises its error
                        if job is not narration:
                            raise RuntimeError('Demo collector stopped unexpectedly' if job is task
                                               else 'Demo simulator stopped unexpectedly')
                await asyncio.sleep(.2)
            if not exit_event.is_set() and not narration.done():
                print('The demo duration ended before the dashboard showed every moment.', flush=True)
        except DemoStopped:
            pass
        finally:
            for job in (reporter, narration):
                if job is not None:
                    job.cancel()
            await asyncio.gather(*(job for job in (reporter, narration) if job is not None), return_exceptions=True)
            stop.set()
            try:
                await asyncio.wait_for(task, 8)
            finally:
                await asyncio.to_thread(server.shutdown)
                server.server_close()
                thread.join(timeout=3)
                print(f'Demo stopped. Retained data: {directory}', flush=True)
