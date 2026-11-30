"""`packaging_demo.narrate` against a slow playback (a presenter may play the story over 300-600 s). Found on the
physics demo at --run-seconds 600: after an early warning shown long before a later stop, the narration gave that
stop's incident episode 20 s and stopped the demo. Fake dashboard and fake clock: no servers, no sleeping."""
import asyncio

from embodiq import packaging_demo
from embodiq.packaging import PALLETIZER, PERIOD, STATIONS, TRANSFER_TIMEOUT


class Clock:
    t = 0.0


class Board:
    """The dashboard's public API at clock time: each stop turns its station Faulted and opens its incident episode
    (`opens` s later); the stations around it report Stopped; a reset reports recovery; the pusher shows an early
    warning from `warn_at`."""

    def __init__(self, clock, stops, warn_at=None, opens=1.0):
        self.clock, self.stops, self.warn_at, self.opens = clock, stops, warn_at, opens

    def request(self, url, route, body=None):
        now = self.clock.t
        if route == "/api/live":
            machines = []
            faulted = {station for station, at, reset in self.stops if at <= now < reset}
            for station, spec in [*STATIONS.items(), ("palletizer", PALLETIZER)]:
                strip = [{"state": "Faulted", "fault_code": TRANSFER_TIMEOUT}
                         for s, at, _ in self.stops if s == station and at <= now]
                strip += [{"state": "Stopped", "fault_code": 0} for s, at, _ in self.stops if s != station and at <= now]
                machine = {"id": spec["source"], "name": spec["name"], "deviations": [], "strip": strip,
                           "reported_state": "Faulted" if station in faulted else "Running"}
                if station == "pusher" and self.warn_at is not None and now >= self.warn_at and not faulted:
                    machine["early_warning"] = {"since": "x", "label": "Early warning · timeouts in ~9 h",
                                                "detail": "Straight-line trend over the last 4 h: ~9 h"}
                machines.append(machine)
            return {"machines": machines}
        if route == "/api/incidents":
            opened = [{"id": f"i{n}", "kind": "fault", "source": STATIONS[station]["source"],
                       "asset_name": STATIONS[station]["name"], "recovery": "reported" if now >= reset else None}
                      for n, (station, at, reset) in enumerate(self.stops) if now >= at + self.opens]
            return {"incidents": list(reversed(opened))}
        return {"evidence_pack": {"where_to_fix": [], "procedure": None}}


def narrated(stops, warn_at, monkeypatch, capsys):
    """Run the narration over these stops ((station, stop s, reset s)) on the fake clock; the printed lines."""
    clock = Clock()
    monkeypatch.setattr(packaging_demo, "request", Board(clock, stops, warn_at).request)
    events = []
    for station, at, reset in stops:
        events += [("stop", round(at / PERIOD), [station]), ("reset", round(reset / PERIOD), [station])]

    async def until(check, what, seconds=20):
        deadline = clock.t + seconds
        while not check():
            if clock.t >= deadline:
                raise RuntimeError(f"Demo did not observe {what} through the dashboard before its deadline")
            clock.t += 0.5

    asyncio.run(packaging_demo.narrate("http://board", events, until, lambda index: max(0, index * PERIOD - clock.t)))
    return capsys.readouterr().out


def test_at_slow_playback_a_later_stop_after_an_early_warning_is_still_narrated(monkeypatch, capsys):
    # physics-demo at --run-seconds 600: sealer stops at 4.6 h (57 s), the pusher warns at 10.6 h (132 s) and stops
    # at 26.2 h (327 s), long after the warning.
    out = narrated([("sealer", 57.5, 84.0), ("pusher", 327.5, 345.0)], warn_at=132.5, monkeypatch=monkeypatch,
                   capsys=capsys)
    assert "Pusher P1 is still Running, and the early warning forecasts timeouts" in out
    assert "Pusher P1 reported fault 104 (transfer timeout). Its own incident episode opened (2 of 2)." in out
    assert "maintenance reset Pusher P1" in out


def test_at_the_rehearsed_speed_the_same_story_is_narrated_in_the_same_order(monkeypatch, capsys):
    out = narrated([("sealer", 5.75, 8.4), ("pusher", 32.75, 34.5)], warn_at=13.25, monkeypatch=monkeypatch,
                   capsys=capsys)
    lines = [line for line in out.splitlines() if line.startswith("Step")]
    assert [line.split(": ", 1)[1][:30] for line in lines] == [
        "Case sealer S1 reported fault ", "fault 104 opened an incident e", "maintenance reset Case sealer ",
        "Pusher P1 is still Running, an", "Pusher P1 reported fault 104 (", "maintenance reset Pusher P1. F"]
