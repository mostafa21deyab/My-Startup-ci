"""Confirmed causes: human records of what the response team found and fixed (glossary: confirmed cause).

A record holds one or more causes (a known cause picked from the incident's list, or "Other" with free text), the
fix, the time taken, and who recorded it and when. Records live in the app-local team workflow store, in their own
table, apart from observations and inferences (ADR 0001). A record is never changed: a correction is a new record
that links to the one it corrects, and the record no other record corrects is current.

Read API for case memory (#58): `Workflow.confirmed_cause(incident_id)` (current record or None),
`Workflow.confirmed_cause_history(incident_id)` (oldest first) and `Workflow.confirmed_incidents()`.
"""

import json

from .fault_scenarios import KNOWN_CAUSES, PNEUMATIC
from .packaging import STATIONS
from .store import utc_now

SCHEMA = """
    CREATE TABLE IF NOT EXISTS confirmed_causes (
        id INTEGER PRIMARY KEY, incident_id TEXT NOT NULL REFERENCES incidents(id),
        corrects INTEGER UNIQUE REFERENCES confirmed_causes(id), payload TEXT NOT NULL
    );
"""
FIELDS = {"causes", "fix", "time_taken_minutes"}
MAX_CAUSES = 5
MAX_MINUTES = 7 * 24 * 60


class ConfirmedCauseError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def component(station):
    """How people name a station as a component: "Pusher P1", "Air line"."""
    return STATIONS[station]["name"].split(" · ")[0]


def known_causes(source):
    """The known causes people can pick for an incident on this source: its station's causes and the shared air
    line's (a compressor drop reaches every pneumatic station). The list is the same for every incident on a station,
    whatever fault was injected. Sources outside the packaging cell have none; "Other" is always possible."""
    station = next((name for name, spec in STATIONS.items() if spec["source"] == source), None)
    if station is None:
        return []
    reach = (station, "air-line") if station in PNEUMATIC else (station,)
    return [{"id": f"{place}:{letter}", "cause": letter, "station": place,
             "name": f"{component(place)} · {cause.failure}"}
            for letter, cause in KNOWN_CAUSES.items() for place in reach if place in cause.stations]


def _text(value, what, limit):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
        raise ConfirmedCauseError(f"{what} must be 1..{limit} characters")
    return value.strip()


def parse(body, source):
    """A confirmed cause as sent by a person: {causes:[{known_cause:id} | {other:text}], fix, time_taken_minutes}.
    Known causes must come from this incident's list; each is stored with its name so the record reads the same
    if the list changes later."""
    if not isinstance(body, dict) or set(body) != FIELDS:
        raise ConfirmedCauseError("A confirmed cause needs exactly causes, fix and time_taken_minutes")
    causes = body["causes"]
    if not isinstance(causes, list) or not 1 <= len(causes) <= MAX_CAUSES:
        raise ConfirmedCauseError(f"A confirmed cause names 1..{MAX_CAUSES} causes")
    known = {cause["id"]: cause for cause in known_causes(source)}
    parsed = []
    for cause in causes:
        if isinstance(cause, dict) and set(cause) == {"known_cause"}:
            if cause["known_cause"] not in known:
                raise ConfirmedCauseError("Pick a known cause from this incident's list, or Other with free text")
            item = known[cause["known_cause"]]
            parsed.append({"known_cause": item["id"], "cause": item["cause"], "station": item["station"],
                           "name": item["name"]})
        elif isinstance(cause, dict) and set(cause) == {"other"}:
            text = _text(cause["other"], "Other cause text", 200)
            parsed.append({"other": text, "name": f"Other: {text}"})
        else:
            raise ConfirmedCauseError("Each cause is a known_cause id or other free text")
    if len({item["name"] for item in parsed}) != len(parsed):
        raise ConfirmedCauseError("Each cause may be named once")
    minutes = body["time_taken_minutes"]
    if type(minutes) is not int or not 0 < minutes <= MAX_MINUTES:
        raise ConfirmedCauseError(f"time_taken_minutes must be a whole number 1..{MAX_MINUTES}")
    return {"causes": parsed, "fix": _text(body["fix"], "The fix", 2000), "time_taken_minutes": minutes}


def record(db, incident_id, confirmed, actor, corrects=None, reason=None):
    """Save one record in the caller's transaction and log it in the incident activity."""
    at = utc_now()
    payload = confirmed | {"recorded_by": actor, "recorded_at": at, "reason": reason}
    db.execute("INSERT INTO confirmed_causes(incident_id,corrects,payload) VALUES(?,?,?)",
               (incident_id, corrects, json.dumps(payload, sort_keys=True)))
    count = len(confirmed["causes"])
    note = f"{count} cause{'s' if count > 1 else ''}, the fix and {confirmed['time_taken_minutes']} min taken"
    db.execute("INSERT INTO activity(incident_id,actor,action,at,note) VALUES(?,?,?,?,?)",
               (incident_id, actor, "confirmed cause corrected" if corrects else "confirmed cause recorded", at,
                f"{reason} · {note}" if reason else note))


def history(db, incident_id):
    """Every confirmed-cause record of one incident, oldest first; each says what it corrects and whether it is
    current. Older workflow files without the table have none."""
    if not db.execute("SELECT name FROM sqlite_master WHERE name='confirmed_causes'").fetchone():
        return []
    rows = db.execute("SELECT * FROM confirmed_causes WHERE incident_id=? ORDER BY id", (incident_id,)).fetchall()
    corrected = {row["corrects"]: row["id"] for row in rows if row["corrects"] is not None}
    return [json.loads(row["payload"]) | {"id": row["id"], "incident_id": incident_id, "corrects": row["corrects"],
                                          "corrected_by": corrected.get(row["id"]),
                                          "current": row["id"] not in corrected} for row in rows]


def current(records):
    return next((record for record in records if record["current"]), None)
