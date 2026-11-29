"""The Live board's Signals panel feed (#90, spec #83): one machine's banded signals over the Live window, for charts.

Read-only over recorded evidence and the inference store. For each banded signal of the machine (a signal the
healthy baseline, `embodiq.baseline`, has a band for on this machine) it gives:
- its recorded values in receive order, as runs. Reports are change-only (a value holds until the next report), so
  a run also says until when its last value held: the window's end, or the start of the next gap. A recorded gap (the
  machine Silent, or Embodiq not listening: the same gap lane as Investigate) or an unusable report ends a run, so no
  line is drawn across it;
- its healthy band per line speed over the window: one piece per stretch of one line speed (an inference);
- its fault limit where the cell defines one: a stroke over 1000 ms is PLC fault 104 on the pneumatic stations;
- its unit and latest value, and whether it deviates now (a healthy-bands deviation that still holds, an inference);
- an axis that keeps every value and every band piece in view; the fault limit is inside it only while that does not
  stretch the axis beyond LIMIT_STRETCH times its span (else `limit_in_view` is false and the chart says it is
  higher), so the band is never squashed to a line by a limit far away.
Deviating signals come first, then the baseline's order. A machine with no banded signal lists its latest values.
Every text is written here in the viewer's language; signal ids and units stay as recorded.
"""

from contextlib import closing
from datetime import timedelta
import json

from .baseline import DECIMALS, LINE_SPEED, SPEED, open_deviations
from .investigate import NotFound, gap_lane
from .language import Sayer, decimal, deviation as worded_deviation, unit as shown_unit
from .likely_causes import SOURCES as PNEUMATIC_SOURCES
from .live_board import collecting, machine_evidence, not_listening, place, status, strip
from .packaging import TIMEOUT_MS, TRANSFER_TIMEOUT
from .store import connect_readonly, instant

LIMIT_STRETCH = 1.5  # the most the fault limit may widen the axis before it is left out of view
PAD = 0.08  # share of the axis span added above and below
MAX_POINTS = 2000  # newest reports per signal; older ones in the window are left out and `truncated` says so
LIMITS = {"StrokeTime": TIMEOUT_MS, "RetractStrokeTime": TIMEOUT_MS}  # ms, on the pneumatic stations (fault 104)

WORDS = {
    "en": {
        "band_short": lambda band: f"healthy band {band}",
        "band": lambda band, speed: (f"Healthy band {band}{f' at {speed} packs/min' if speed else ''}: median ± 3·MAD "
                                     "of known-healthy runs at that line speed. An inference, not a fault."),
        "no_band": "No healthy band at this line speed",
        "limit_short": lambda value: f"fault limit {value}",
        "limit_above": lambda value: f"fault limit {value}, above the chart",
        "limit": lambda value, code: f"Fault limit {value}: a stroke longer than this is PLC fault {code} "
                                     "(transfer timeout).",
        "deviating": "deviating", "in_band": "inside its healthy band", "outside": "outside its healthy band",
        "no_value": "no report in this window", "unusable": "unusable report",
        "note": "Reports are change-only: each value holds until the next report. A gap is not drawn over.",
        "truncated": lambda n: f"newest {n} reports shown",
        "empty": "No healthy band for any signal of this machine: its latest values are listed.",
        "no_values": "No reports from this machine yet.",
    },
    "de": {
        "band_short": lambda band: f"Normalband {band}",
        "band": lambda band, speed: (f"Normalband {band}{f' bei {speed} Packungen/min' if speed else ''}: Median ± "
                                     "3·MAD bekannt gesunder Läufe bei dieser Liniengeschwindigkeit. Eine Inferenz, "
                                     "keine Störung."),
        "no_band": "Kein Normalband bei dieser Liniengeschwindigkeit",
        "limit_short": lambda value: f"Störgrenze {value}",
        "limit_above": lambda value: f"Störgrenze {value}, über dem Diagramm",
        "limit": lambda value, code: f"Störgrenze {value}: ein längerer Hub ist SPS-Störung {code} "
                                     "(Zeitüberschreitung beim Transfer).",
        "deviating": "weicht ab", "in_band": "im Normalband", "outside": "außerhalb des Normalbands",
        "no_value": "keine Meldung in diesem Fenster", "unusable": "unbrauchbare Meldung",
        "note": "Meldungen nur bei Änderung: jeder Wert gilt bis zur nächsten Meldung. Über eine Lücke wird nicht "
                "gezeichnet.",
        "truncated": lambda n: f"die neuesten {n} Meldungen gezeigt",
        "empty": "Kein Normalband für ein Signal dieser Maschine: ihre letzten Werte sind aufgelistet.",
        "no_values": "Noch keine Meldungen dieser Maschine.",
    },
}


def signal_feed(path, machine_id, minutes, baseline, inference_path, language, areas):
    """The Signals panel of one machine (`machine_id`, a source) over the last `minutes`, in `language`.
    `baseline`: the healthy-baseline bands the dashboard judges with (`baseline.healthy_bands`), or None (no
    signal is banded). Raises NotFound when the machine is not in the recorded evidence."""
    say, words = Sayer(language), WORDS[language]
    if not collecting(path):
        raise NotFound(f"Machine {machine_id} not found")
    now, evidence = machine_evidence(path, minutes)
    found = next(((machine, spans) for machine, spans in evidence if machine["id"] == machine_id), None)
    if found is None:
        raise NotFound(f"Machine {machine_id} not found")
    machine, spans = found
    end = instant(now)
    start = end - timedelta(minutes=minutes)
    outages = not_listening(evidence, start)
    state = strip(machine, machine.pop("history"), spans, outages, start, now)
    gaps = gap_lane(state, spans, outages, machine_id)
    status(machine, spans, outages)
    place([machine], areas)
    bands = [b for b in (baseline or {}).get("bands", []) if b["source"] == machine_id]
    order = list(dict.fromkeys(b["signal"] for b in bands))
    held = {d["signal"]: d for d in open_deviations(inference_path, machine_id) if d.get("band")}
    charts, values = [], []
    if order:
        reports, speeds = _reports(path, machine, order, start)
        for signal in order:
            charts.append(_chart(signal, [b for b in bands if b["signal"] == signal], reports.get(signal, []),
                                 speeds, gaps, held.get(signal), machine_id, start, now, say, words))
        charts.sort(key=lambda chart: not chart["deviating"])
    else:
        values = _latest(path, machine, words, language)
    for gap in gaps:
        say.at(gap, "label")
    return say.done({
        "machine": {"id": machine_id, "name": say.name(machine["name"]), "source_label": say(machine["source_label"]),
                    "reported_state": machine["reported_state"], "reporting_status": machine["reporting_status"]},
        "generated_at": now, "window": {"start": start.isoformat(), "end": now, "minutes": minutes},
        "reports": "change-only", "note": words["note"], "gaps": gaps, "signals": charts, "values": values,
        "empty": None if charts else words["empty"] if values else words["no_values"]})


def _reports(path, machine, signals, start):
    """{signal: [(received_at, value or None when unusable)]} in the window, receive order; and the line speeds
    [(received_at or None for the one in force at the window's start, speed)]."""
    with closing(connect_readonly(path)) as db:
        db.execute("BEGIN")
        marks = ",".join("?" * len(signals))
        rows = db.execute(f"SELECT signal, value_json, status_code, received_at FROM observations WHERE source=? AND "
                          f"signal IN ({marks}) AND julianday(received_at) >= julianday(?) "
                          "ORDER BY julianday(received_at), id", (machine["id"], *signals, start.isoformat())).fetchall()
        before = db.execute("SELECT value_json, status_code FROM observations WHERE source=? AND signal=? AND "
                            "julianday(received_at) < julianday(?) ORDER BY julianday(received_at) DESC, id DESC "
                            "LIMIT 1", (machine["id"], SPEED, start.isoformat())).fetchone()
        speeds_in = db.execute("SELECT value_json, status_code, received_at FROM observations WHERE source=? AND "
                               "signal=? AND julianday(received_at) >= julianday(?) ORDER BY julianday(received_at), "
                               "id", (machine["id"], SPEED, start.isoformat())).fetchall()
    reports = {}
    for row in rows:
        reports.setdefault(row["signal"], []).append((row["received_at"], _usable(row)))
    speeds = [(None, _usable(before))] if before else []
    speeds += [(row["received_at"], _usable(row)) for row in speeds_in]
    return reports, speeds


def _usable(row):
    """A report's number, or None when its status is not good or it is not a number."""
    if row["status_code"] is None or row["status_code"] >> 30 != 0:
        return None
    value = json.loads(row["value_json"])
    return value if type(value) in (int, float) else None


def _number(value, unit, language):
    return decimal(f"{round(value, DECIMALS.get(unit, 2)):g}", language)


def _measure(value, unit, language):
    return f"{_number(value, unit, language)} {shown_unit(unit, language)}".strip()


def _band_pieces(bands, speeds, start, now):
    """The healthy band over the window: one piece per stretch of one line speed with a band. Bands keyed by line
    speed follow its reports; a signal with one band and no line speed (the air line) has one piece."""
    by_speed = {b.get(LINE_SPEED): b for b in bands}
    if list(by_speed) == [None]:
        stretches = [(start.isoformat(), None)]
    else:
        stretches = []
        for at, speed in speeds:
            at = at or start.isoformat()
            if not stretches or stretches[-1][1] != speed:
                stretches.append((at, speed))
    pieces = []
    for (at, speed), following in zip(stretches, [*stretches[1:], (now, None)]):
        band = by_speed.get(speed)
        if band is not None:
            pieces.append({"start": at, "end": following[0], "line_speed": speed, "low": band["low"],
                           "median": band["median"], "high": band["high"]})
    return pieces


def _runs(reports, gaps, now):
    """Recorded values as runs no line crosses: a gap or an unusable report ends a run. Each run holds its last
    value until the next gap's start, the unusable report, or the window's end."""
    runs, points = [], []
    pending = sorted((instant(g["start"]), g["start"]) for g in gaps)

    def close(until):
        if points:
            runs.append({"points": list(points), "until": until})
            points.clear()

    for at, value in reports:
        when = instant(at)
        while pending and pending[0][0] <= when:
            close(pending.pop(0)[1])
        if value is None:
            close(at)
        else:
            points.append([at, value])
    close(pending[0][1] if pending else now)
    return runs


def _axis(runs, pieces, limit):
    """Low and high of the value axis: every value and band piece in view; the limit too unless it stretches the
    span beyond LIMIT_STRETCH times."""
    numbers = [value for run in runs for _, value in run["points"]] + [x for p in pieces for x in (p["low"], p["high"])]
    if not numbers:
        return None
    low, high = min(numbers), max(numbers)
    span = high - low or abs(high) or 1.0
    in_view = False
    if limit is not None:
        wide = max(high, limit) - min(low, limit)
        in_view = wide <= LIMIT_STRETCH * span
        if in_view:
            low, high, span = min(low, limit), max(high, limit), wide
    return {"low": round(low - PAD * span, 4), "high": round(high + PAD * span, 4), "limit_in_view": in_view}


def _chart(signal, bands, reports, speeds, gaps, deviation, source, start, now, say, words):
    language, unit = say.language, bands[0]["unit"]
    runs = _runs(reports[-MAX_POINTS:], gaps, now)
    pieces = _band_pieces(bands, speeds, start, now)
    limit_value = LIMITS.get(signal) if source in PNEUMATIC_SOURCES else None
    last = next(((at, value) for at, value in reversed(reports) if value is not None), None)
    current = pieces[-1] if pieces and pieces[-1]["end"] == now else None
    if current:
        span = f"{_number(current['low'], unit, language)}–{_measure(current['high'], unit, language)}"
        speed = current["line_speed"] is not None and _number(current["line_speed"], "packs/min", language)
        band = {"short_label": words["band_short"](span), "label": words["band"](span, speed)}
    else:
        band = {"short_label": words["no_band"], "label": words["no_band"]}
    axis, limit = _axis(runs, pieces, limit_value), None
    if limit_value is not None:
        shown = _measure(limit_value, unit, language)
        limit = {"value": limit_value, "unit": unit, "short_label": words["limit_short"](shown),
                 "view_label": words["limit_short" if axis and axis["limit_in_view"] else "limit_above"](shown),
                 "label": words["limit"](shown, TRANSFER_TIMEOUT)}
    latest = None
    if last:
        inside = current and current["low"] <= last[1] <= current["high"]
        latest = {"at": last[0], "value": last[1], "text": _measure(last[1], unit, language),
                  "state": None if not current else "inside" if inside else "outside",
                  "state_label": None if not current else words["in_band" if inside else "outside"]}
    if deviation:
        deviation = worded_deviation({key: deviation[key] for key in (
            "id", "since", "direction", "excess", "label", "short_label", "inference")}, say)
    return {"signal": signal, "unit": unit, "unit_label": shown_unit(unit, language), "runs": runs,
            "truncated": len(reports) > MAX_POINTS, "truncated_label": len(reports) > MAX_POINTS and
            words["truncated"](MAX_POINTS) or None, "bands": pieces, "band": band, "limit": limit, "latest": latest,
            "deviating": deviation is not None, "deviation": deviation,
            "state_label": words["deviating"] if deviation else None, "axis": axis}


def _latest(path, machine, words, language):
    """A machine with no banded signal: the latest value of each signal it reports (current reports only)."""
    # SQLite takes the bare columns from the row with the latest receive time of each signal.
    with closing(connect_readonly(path)) as db:
        if machine["source_kind"] == "sparkplug":
            rows = db.execute(
                "SELECT m.name AS signal, m.value_json, m.is_null, r.received_at, "
                "MAX(julianday(r.received_at)) FROM sparkplug_metrics m JOIN sparkplug_reports r "
                "ON r.id = m.report_id WHERE r.source=? AND m.is_historical=0 AND m.name IS NOT NULL "
                "GROUP BY m.name ORDER BY m.name", (machine["id"],)).fetchall()
            usable = lambda row: None if row["is_null"] else json.loads(row["value_json"])
        else:
            rows = db.execute("SELECT signal, value_json, status_code, received_at, "
                              "MAX(julianday(received_at)) FROM observations WHERE source=? "
                              "GROUP BY signal ORDER BY signal", (machine["id"],)).fetchall()
            usable = lambda row: (json.loads(row["value_json"]) if row["status_code"] is not None
                                  and row["status_code"] >> 30 == 0 else None)
    shown = []
    for row in rows:
        value = usable(row)
        text = (words["unusable"] if value is None else decimal(f"{value:g}", language)
                if type(value) is float else value if type(value) is str else json.dumps(value))
        shown.append({"signal": row["signal"], "value": value, "at": row["received_at"], "text": text})
    return shown
