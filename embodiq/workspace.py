"""Read-only recorded event projection; these are not persisted workflow incidents."""

import json
from hashlib import sha256


def recorded_workspace(evidence):
    investigation = evidence["investigation"]
    events = []
    for source in investigation["sources"]:
        identity = {"source": source["source"], "endpoint": source["endpoint"], "location": None}
        scope = sha256(json.dumps([source["source"], source["endpoint"]]).encode()).hexdigest()[:16]
        for gap in source["gaps"]:
            events.append({**identity, "id": f"coverage-{scope}-{gap['start']}", "kind": "coverage",
                           "title": "Collection coverage interrupted", "recorded_at": gap["start"],
                           "end": gap["end"], "evidence_ids": [],
                           "summary": "Machine behavior is unknown during this collection gap.",
                           "explanation": "Missing coverage does not establish a machine stop or failure.",
                           "missing": "Reports during the gap are unavailable; restoration does not fill it."})
        for index, item in enumerate(source["explanations"]):
            mismatch = item["kind"] == "command_feedback_mismatch"
            events.append({**identity, "id": f"rule-{scope}-{item['kind']}-{item['recorded_at']}-{index}",
                           "kind": "rule", "title": item["label"], "recorded_at": item["recorded_at"],
                           "evidence_ids": item["evidence_ids"], "diagnostic_ids": item.get("diagnostic_ids", []),
                           "summary": ("Run command and feedback disagree after the declared settling window." if mismatch
                                       else "Stopped and downstream-unavailable reports match the declared interlock."),
                           "explanation": ("The simulator rule identifies a mismatch; its physical cause remains unknown." if mismatch
                                           else "The declared simulator rule supports a downstream interlock interpretation."),
                           "missing": "Exact physical cause and response outcome remain unverified."})
        for row in source["observations"]:
            value = json.loads(row["value_json"])
            if row["status_code"] is None or row["status_code"] >> 30 != 0 or value is None:
                events.append({**identity, "id": f"quality-{row['id']}", "kind": "quality",
                               "title": f"{row['signal']} report requires quality review",
                               "recorded_at": row["received_at"], "evidence_ids": [row["id"]],
                               "summary": "A missing, bad or uncertain report cannot establish usable machine state.",
                               "explanation": "Reported quality is source evidence, not a physical-cause diagnosis.",
                               "missing": "A usable report is needed for this signal."})
            if (row["signal"] == "FaultCode" and type(value) is int and value > 0
                    and row["status_code"] is not None and row["status_code"] >> 30 == 0):
                events.append({"id": f"fault-{row['id']}", "kind": "fault",
                               "title": f"Fault code {value} reported", "source": source["source"],
                               "endpoint": source["endpoint"], "location": None,
                               "recorded_at": row["received_at"], "evidence_ids": [row["id"]],
                               "summary": "The source reported a usable nonzero fault code.",
                               "explanation": "The report does not identify a physical cause.",
                               "missing": "Physical cause and response outcome remain unverified."})
    events.sort(key=lambda item: (item["recorded_at"], item["id"]), reverse=True)
    return {"mode": "recorded", "available": evidence["available"],
            "generated_at": evidence["generated_at"], "window": investigation["window"],
            "sources": investigation["sources"], "events": events, "live": evidence["live"]}
