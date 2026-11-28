"""`embodiq demo --conveyor-scenario overheat`: the simulated conveyor's overheat story (#78) in under 60 s of wall
clock. Simulated, physics simplified (docs/conveyor-motor.md).

The demo starts the simulator, the collector and the dashboard, prints the board URL once the conveyor reports
running, then advances one report per `report_spacing` of wall clock. It prints each of four moments only after the
dashboard API shows it, with the source time and collector receive time read from that API.

`find_moments` finds the moments from the observations received so far, nothing else (ADR 0001, CODING_STANDARDS
model rule 2): the scenario's settings and the report where they act are hidden truth and never used or printed.

1. Motor current up: the first current report above every earlier current report + 6 × the current sensor sd.
2. Temperature rising: the first temperature report above every temperature report received before the current-up
   report + 6 × the temperature sensor sd. The margin keeps sensor noise from counting as the rise (#81: without
   it, 41 of seeds 0-199 put a noisy reading above the earlier ones on the current-up report).
3. Fault code reported: the first non-zero fault code report.
4. Conveyor Stopped: the first Running = false report.

Observations only: nothing printed links one moment to another.
"""
import asyncio
import bisect
from contextlib import AsyncExitStack
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import tempfile
from pathlib import Path
from typing import Any, Callable, NamedTuple
from urllib.parse import quote

from .demo import DemoStopped, collected_dashboard, owned_conveyor, poll, ready, request
from .simulator import MOTOR, update

MARGIN_SDS = 6  # a rise counts once it tops the earlier reports by this many sensor sds
STORY_SECONDS = 60.0  # each moment's deadline, wall clock from the previous moment (the first: from the story start)
INCIDENT_SECONDS = 15.0


def _margin(noise):
    return MARGIN_SDS * MOTOR[noise]


def _rise_text(unit, digits, noise, earlier):
    def text(value, peak):
        sd = MOTOR[noise]
        return (f'{value:.{digits}f} {unit}, first report above every {earlier} (max {peak:.{digits}f} {unit}) + '
                f'margin {round(_margin(noise), 6):g} {unit} ({MARGIN_SDS} × sensor sd {sd:g} {unit})')
    return text


@dataclass(frozen=True)
class Moment:
    """One moment of the story. `test(value, peak)`: a report of `signal` with this value shows the moment, given
    `peak`, the highest earlier value the rule compares with (None: nothing to compare with yet). `detail(value,
    peak)`: the printed description."""
    name: str
    signal: str
    test: Callable[[Any, Any], bool]
    detail: Callable[[Any, Any], str]


MOMENTS = (
    Moment('Motor current up', 'MotorCurrent',
           lambda value, peak: None not in (value, peak) and value > peak + _margin('current_noise'),
           _rise_text('A', 2, 'current_noise', 'earlier current report')),
    Moment('Temperature rising', 'MotorTemperature',
           lambda value, peak: None not in (value, peak) and value > peak + _margin('temperature_noise'),
           _rise_text('°C', 1, 'temperature_noise', 'temperature report received before the current-up report')),
    Moment('Fault code reported', 'FaultCode', lambda value, peak: value != 0,
           lambda value, peak: f'fault code {value}'),
    Moment('Conveyor Stopped', 'Running', lambda value, peak: value is False,
           lambda value, peak: 'Running = false'),
)


class Shown(NamedTuple):
    """A moment's first observation row, its value and the peak it was compared with."""
    row: dict
    value: Any
    peak: Any


class MomentMissed(RuntimeError):
    """The dashboard API did not show a moment of the story before its deadline."""

    def __init__(self, moment, seconds, after):
        self.moment = moment
        super().__init__(
            f'The dashboard API did not show "{moment}" within {seconds:g} s of wall clock after {after}. Check the '
            'collector and dashboard, and that the chosen scenario settings trip the conveyor.')


def find_moments(rows):
    """Each of the four moments' `Shown` (None while not shown), from dashboard API observation rows in receive
    order. Uses the observations only: each row is judged against rows received before it."""
    rows = sorted(rows, key=lambda row: (row['received_at'], row['id']))
    found = [None] * len(MOMENTS)
    current_peak = temperature_so_far = None  # highest current / temperature received so far
    temperature_peak = None  # highest temperature received before the current-up report (None until it shows)
    for row in rows:
        value = json.loads(row['value_json'])
        peaks = {'MotorCurrent': current_peak, 'MotorTemperature': temperature_peak}
        for index, moment in enumerate(MOMENTS):
            peak = peaks.get(moment.signal)
            if found[index] is None and row['signal'] == moment.signal and moment.test(value, peak):
                found[index] = Shown(row, value, peak)
                if index == 0:
                    temperature_peak = temperature_so_far
        if row['signal'] == 'MotorCurrent' and value is not None:
            current_peak = value if current_peak is None else max(current_peak, value)
        if row['signal'] == 'MotorTemperature' and value is not None:
            temperature_so_far = value if temperature_so_far is None else max(temperature_so_far, value)
    return found


def clock(time):
    return time.astimezone(timezone.utc).strftime('%H:%M:%S.%f')[:-3] + ' UTC'


def moment_line(index, shown, previous, report):
    moment = MOMENTS[index]
    received = datetime.fromisoformat(shown.row['received_at'])
    gap = 'first moment' if previous is None else \
        f'gap +{(received - datetime.fromisoformat(previous.row["received_at"])).total_seconds():.1f} s'
    minutes = report * MOTOR['machine_time_per_report'] / 60
    return (f'Moment {index + 1} of 4 | {moment.name} | {moment.detail(shown.value, shown.peak)} | '
            f'source {clock(datetime.fromisoformat(shown.row["source_timestamp"]))} | received {clock(received)} | '
            f'{gap} | machine +{round(minutes, 3):g} min since the run began')


async def overheat_demo(duration, exit_event, seed=0, settings=None, deadline=STORY_SECONDS):
    """`settings`: the overheat scenario's settings, passed to the simulator only (it validates them). `deadline`:
    seconds of wall clock within which the dashboard must show each moment after the previous one (the first:
    after the story starts); `MomentMissed` otherwise."""
    directory = Path(tempfile.mkdtemp(prefix='embodiq-overheat-demo-'))
    loop = asyncio.get_running_loop()
    began = datetime.now(timezone.utc)
    written = [began]  # report k's write starts at written[k]; its source timestamp is set just after
    async with AsyncExitStack() as stack:
        nodes, endpoint, config = await owned_conveyor(stack, directory, scenario='overheat', seed=seed,
                                                       settings=settings)
        url, collector = await stack.enter_async_context(collected_dashboard(directory, endpoint, config, {}))
        reporter = narration = None

        def report_of(row):  # the demo's own write times: report 0 from `began`, report k from its k-th write
            return bisect.bisect_right(written, datetime.fromisoformat(row['source_timestamp'])) - 1

        async def advance():
            tick, due = 0, loop.time()
            while True:
                due += MOTOR['report_spacing']
                await asyncio.sleep(max(0.0, due - loop.time()))
                tick += 1
                written.append(datetime.now(timezone.utc))
                await update(nodes, tick, 'overheat', seed, settings)

        def observations():
            route = f'/api/evidence?limit=2000&start={quote(began.isoformat())}'
            sources = request(url, route)['investigation']['sources']
            return [row for row in sources[0]['observations'] if row.get('source_timestamp')] if sources else []

        async def narrate():
            printed, since = [], loop.time()
            while len(printed) < len(MOMENTS):
                if loop.time() - since > deadline:
                    raise MomentMissed(MOMENTS[len(printed)].name, deadline,
                                       'the previous moment' if printed else 'the story started')
                rows = await asyncio.to_thread(poll, observations)
                found = find_moments(rows) if rows else []
                for shown in found[len(printed):]:
                    if shown is None:
                        break
                    print(moment_line(len(printed), shown, printed[-1] if printed else None,
                                      report_of(shown.row)), flush=True)
                    printed.append(shown)
                    since = loop.time()
                await asyncio.sleep(.1)
            print(f'All four moments shown {loop.time() - started:.1f} s after the board URL (limit 60 s). '
                  'The conveyor stays Faulted and Stopped; nothing restarts it.', flush=True)
            waited = loop.time()
            while not (await asyncio.to_thread(request, url, '/api/incidents'))['notifications']:
                if loop.time() - waited > INCIDENT_SECONDS:
                    raise MomentMissed('Fault incident', INCIDENT_SECONDS, 'the last moment')
                await asyncio.sleep(.2)
            print(f'The fault code opened a fault incident: {url}/?view=incidents', flush=True)

        try:
            await ready(lambda: request(url, '/api/overview')['assets'][0]['machine']['state'] == 'running',
                        collector, exit_event)
            # Real token-checked action: incident detection on, before the story starts; no automatic investigation.
            await asyncio.to_thread(request, url, '/api/watch', {'enabled': True, 'automatic': False, 'limit': 1})
            spacing, minute = MOTOR['report_spacing'], MOTOR['machine_time_per_report'] / 60
            print(f'\nConveyor overheat story (simulated, physics simplified; docs/conveyor-motor.md), seed {seed}.\n'
                  f'One report every {spacing:g} s of wall clock = {minute:g} machine min, from report 0 at machine '
                  'minute 0.\nEach moment prints only after the dashboard API shows it, with its times from that API, '
                  'judged against earlier reports only. Observations only.', flush=True)
            print(f'Conveyor overheat board: {url}/evidence', flush=True)
            print(f'Owned demo data/config: {directory}\nCtrl-C stops only this demo; its evidence remains available.',
                  flush=True)
            started = loop.time()
            reporter, narration = asyncio.create_task(advance()), asyncio.create_task(narrate())
            while not exit_event.is_set() and (duration is None or loop.time() - started < duration):
                for job in (collector, reporter, narration):
                    if job.done():
                        job.result()  # raises its error
                        if job is not narration:
                            raise RuntimeError('Demo collector stopped unexpectedly' if job is collector
                                               else 'Demo simulator stopped unexpectedly')
                await asyncio.sleep(.2)
            if not exit_event.is_set() and not narration.done():
                print('The demo duration ended before the dashboard showed every moment.', flush=True)
        except DemoStopped:
            pass
        finally:
            jobs = [job for job in (reporter, narration) if job is not None]
            for job in jobs:
                job.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
