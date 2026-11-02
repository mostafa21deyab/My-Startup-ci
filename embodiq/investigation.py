"""Present recorded evidence without converting missing coverage into a stop."""

from datetime import datetime, timedelta, timezone

from .store import latest_recorded_time, recorded_window, utc_now


def parse_time(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        raise ValueError("Use an ISO timestamp with a timezone") from None
    if parsed.tzinfo is None:
        raise ValueError("Use an ISO timestamp with a timezone")
    return parsed.astimezone(timezone.utc)


def recorded_investigation(path, available, start=None, end=None, limit=500):
    if not 1 <= limit <= 2000:
        raise ValueError("Evidence limit must be between 1 and 2000")
    end_time = parse_time(end or (latest_recorded_time(path) if available else None) or utc_now())
    start_time = parse_time(start) if start else end_time - timedelta(minutes=15)
    if start_time > end_time:
        raise ValueError("Evidence window start must not be after its end")
    start, end = start_time.isoformat(), end_time.isoformat()
    rows = recorded_window(path, start, end, limit) if available else {
        "observations": [], "collection_diagnostics": [], "context": [], "truncated": False}
    sources = {}

    def source_for(row):
        key = (row["source"], row["endpoint"])
        return sources.setdefault(key, {"source": key[0], "endpoint": key[1],
                                       "observations": [], "diagnostics": [], "gaps": []})

    for row in rows["observations"]:
        source_for(row)["observations"].append(row)
    for row in rows["collection_diagnostics"]:
        source_for(row)["diagnostics"].append(row)
    for row in rows["context"]:
        source_for(row)
    for source in sources.values():
        events = [row for row in rows["context"] + source["diagnostics"]
                  if (row["source"], row["endpoint"]) == (source["source"], source["endpoint"])]
        opened = None
        for event in sorted(events, key=lambda row: (parse_time(row["recorded_at"]), row["id"])):
            if event["kind"] in ("coverage_interrupted", "collector_stopped", "collector_started"):
                if opened is None:
                    opened = event["recorded_at"]
            elif event["kind"] == "subscribed" and opened is not None:
                source["gaps"].append(gap(opened, event["recorded_at"], start, end))
                opened = None
        if opened is not None:
            source["gaps"].append(gap(opened, None, start, end))
    return {"mode": "recorded", "window": {"start": start, "end": end, "limit": limit,
            "truncated": rows["truncated"], "clock": "collector receive / diagnostic time"},
            "sources": list(sources.values()),
            "limitations": ["Recorded evidence does not establish current collector or machine health.",
                            "Interruption boundaries are detection times, not exact physical event times.",
                            "Subscription restoration is not proof of complete observation coverage."]}


def gap(start, end, window_start, window_end):
    return {"start": start, "end": end, "machine_state": "unknown",
            "visible_start": max(start, window_start), "visible_end": min(end or window_end, window_end),
            "clipped_start": parse_time(start) < parse_time(window_start), "open": end is None}
