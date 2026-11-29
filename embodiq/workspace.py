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
                               "explanation": "Reported quality is source evidence, not proof of a physical cause.",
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


def operations_overview(workflow, live, early_warnings=None):
    """Current configured assets plus full workflow aggregates, independent of display caps. `early_warnings`
    (source -> view, while the early warning runs) puts each warning that holds on its asset card and states the
    forecast metric."""
    counts = dict.fromkeys(('incidents', 'attention', 'recovered_follow_up', 'unread_notifications',
                            'checklists', 'remaining_steps', 'warnings', 'open_warnings'), 0)
    if workflow.path.exists():
        with workflow.connection() as db:
            row = db.execute('''SELECT count(*) AS incidents,
                COALESCE(sum(json_extract(payload,'$.status')!='resolved'),0) AS attention,
                COALESCE(sum(json_extract(payload,'$.status')!='resolved' AND
                             json_extract(payload,'$.recovery')='reported'),0) AS recovered_follow_up
                FROM incidents WHERE json_extract(payload,'$.kind')!='warning' ''').fetchone()
            counts.update(dict(row))
            # Warning episodes (#75) are counted apart: "may stop", not "stopped".
            row = db.execute('''SELECT count(*) AS warnings,
                COALESCE(sum(json_extract(payload,'$.status')!='resolved'),0) AS open_warnings
                FROM incidents WHERE json_extract(payload,'$.kind')='warning' ''').fetchone()
            counts.update(dict(row))
            counts['unread_notifications'] = db.execute("SELECT count(*) FROM notifications WHERE json_extract(payload,'$.read_at') IS NULL").fetchone()[0]
            if db.execute("SELECT name FROM sqlite_master WHERE name='checklists'").fetchone():
                counts['checklists'] = db.execute('SELECT count(*) FROM checklists').fetchone()[0]
                counts['remaining_steps'] = db.execute("SELECT count(*) FROM checklists,json_each(checklists.payload,'$.steps') WHERE json_extract(json_each.value,'$.state')!='complete'").fetchone()[0]
    sources = {(source['source'], source['endpoint']): source for source in live['sources']}
    assets = []
    for configured in workflow.config.get('assets', []):
        observed = sources.pop((configured['source'], configured['endpoint']), None)
        assets.append(configured | {
            'name': configured.get('name') or configured['source'],
            'configured': True,
            'collection': observed['collection'] if observed else {'state': 'unavailable', 'label': 'No monitored collection reports'},
            'machine': observed['machine'] if observed else {'state': 'unknown', 'label': 'Unknown', 'detail': 'No usable monitored reports for this configured asset.'}})
    for observed in sources.values():
        assets.append(observed | {'name': observed['source'], 'configured': False, 'location': None, 'demo': False})
    forecast = 'unavailable'
    if early_warnings is not None:
        from .early_warning import forecast_metric
        forecast = forecast_metric(early_warnings)
        for asset in assets:
            if asset['source'] in early_warnings:
                asset['early_warning'] = early_warnings[asset['source']]
    return {'checked_at': live['checked_at'], 'assets': assets, 'counts': counts,
            'metrics': {'throughput': 'unavailable', 'forecast': forecast, 'orders': 'unavailable'}}
