"""`packaging_demo.narrate` against a slow playback (a presenter may play the story over 300-600 s). Found on the
physics demo at --run-seconds 600: after an early warning shown long before a later stop, the narration gave that
stop's incident episode 20 s and stopped the demo. Fake dashboard and fake clock: no servers, no sleeping."""
import asyncio
from urllib.error import HTTPError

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
        if route.partition("?")[0] == "/api/live":  # in any language (#96)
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


def narrated(stops, warn_at, monkeypatch, capsys, board=Board, **options):
    """Run the narration over these stops ((station, stop s, reset s)) on the fake clock; the printed lines."""
    clock = Clock()
    monkeypatch.setattr(packaging_demo, "request", board(clock, stops, warn_at, **options).request)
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


class TakeoverBoard(Board):
    """The same board with a warning episode on the pusher (#75) that its stop takes over (ADR 0008): listed while
    the pusher is Running, its record becomes the stop's incident episode at the stop, so `/api/warnings/w1`
    answers 404 from then on, as the dashboard does. Under load its explanation shows only from `explained_at`;
    after the takeover the incident route shows it "before the stop"."""

    def __init__(self, clock, stops, warn_at, explained_at):
        super().__init__(clock, stops, warn_at)
        self.explained_at = explained_at
        self.stop_at = next(at for station, at, _ in stops if station == "pusher")

    def request(self, url, route, body=None):
        now, pusher = self.clock.t, STATIONS["pusher"]["source"]
        explained = self.explained_at is not None and now >= self.explained_at
        explanation = {"path": {"label": "Template, model off"}} if explained else None
        if route == "/api/warnings/w1":
            if now >= self.stop_at:
                raise HTTPError(url + route, 404, "Warning episode not found", {}, None)
            return {"kind": "warning", "explanation": explanation}
        if route == "/api/incidents":
            listing = super().request(url, route)
            for incident in listing["incidents"]:
                if incident["source"] == pusher:
                    incident["id"] = "w1"  # the same record, now the incident episode
            listing["warnings"] = ([{"id": "w1", "source": pusher, "status": "open"}]
                                   if self.warn_at <= now < self.stop_at else [])
            return listing
        detail = super().request(url, route)
        if route == "/api/incidents/w1":
            detail["before_stop"] = explanation and {"label": "Before the stop", "explanation": explanation}
        return detail


STORY = [("sealer", 5.75, 8.4), ("pusher", 32.75, 34.5)]


def test_a_stop_taking_the_warning_episode_over_between_polls_still_prints_its_explanation_then_the_stop(
        monkeypatch, capsys):
    # Issue #103: under load the warning explanation shows only as the stop takes the record over, and the demo
    # exited on the warning route's 404. The record's incident route still shows it, before the stop.
    out = narrated(STORY, 32.0, monkeypatch, capsys, board=TakeoverBoard, explained_at=32.75)
    lines = out.splitlines()
    warned = lines.index("  Warning explanation (Pusher P1): Template, model off.")
    stopped = next(n for n, line in enumerate(lines) if "Pusher P1 reported fault 104" in line)
    assert warned < stopped
    assert lines[stopped].endswith("Its own incident episode opened (2 of 2).")
    assert "maintenance reset Pusher P1" in out


def test_a_takeover_before_the_warning_explanation_exists_skips_that_line_and_narrates_the_stop(monkeypatch, capsys):
    out = narrated(STORY, 32.0, monkeypatch, capsys, board=TakeoverBoard, explained_at=None)
    assert "Warning episode opened in the workspace" in out
    assert "Warning explanation" not in out
    assert "Pusher P1 reported fault 104 (transfer timeout). Its own incident episode opened (2 of 2)." in out
