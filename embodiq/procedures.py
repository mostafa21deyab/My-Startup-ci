"""Read-only, bounded procedure catalog. Approval is supplied by its source owner."""
import json
import re
from hashlib import sha256
from pathlib import Path

from .workflow import WorkflowError, encode


def label(value, maximum=200):
    return isinstance(value, str) and 1 <= len(value.strip()) <= maximum


def read_catalog(path):
    if path is None:
        return []
    try:
        with Path(path).open('rb') as source:
            raw = source.read(262145)
        if len(raw) > 262144:
            raise ValueError()
        catalog = json.loads(raw)
        if not isinstance(catalog, dict) or set(catalog) != {'procedures'}:
            raise ValueError()
        items = catalog['procedures']
        if not isinstance(items, list) or len(items) > 100:
            raise ValueError()
        identities = set()
        for item in items:
            if not isinstance(item, dict) or set(item) != {
                    'id', 'version', 'title', 'status', 'fictional', 'source', 'applicability', 'steps'}:
                raise ValueError()
            if not all(label(item.get(key), 120) for key in ('id', 'version', 'title')):
                raise ValueError()
            identity = (item['id'], item['version'])
            if identity in identities:
                raise ValueError()
            identities.add(identity)
            if item['status'] not in ('approved', 'withdrawn') or type(item['fictional']) is not bool:
                raise ValueError()
            origin = item['source']
            if not isinstance(origin, dict) or set(origin) != {'id', 'title', 'section'} or not all(label(v) for v in origin.values()):
                raise ValueError()
            applicability = item['applicability']
            if not isinstance(applicability, dict) or set(applicability) != {'source', 'endpoint', 'incident_kinds'}:
                raise ValueError()
            if not label(applicability['source'], 500) or not label(applicability['endpoint'], 500):
                raise ValueError()
            kinds = applicability['incident_kinds']
            if not isinstance(kinds, list) or not kinds or any(kind not in ('fault', 'coverage', 'rule') for kind in kinds):
                raise ValueError()
            steps = item['steps']
            if not isinstance(steps, list) or not 1 <= len(steps) <= 40:
                raise ValueError()
            step_ids = set()
            for step in steps:
                if not isinstance(step, dict) or set(step) != {'id', 'section', 'instruction'}:
                    raise ValueError()
                if not label(step['id'], 120) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', step['id']) or not label(step['section']) or not label(step['instruction'], 2000):
                    raise ValueError()
                if step['id'] in step_ids:
                    raise ValueError()
                step_ids.add(step['id'])
        return [item | {'source_signature': sha256(encode(item).encode()).hexdigest()} for item in items]
    except (OSError, ValueError, TypeError, KeyError):
        raise WorkflowError('Procedure catalog unavailable or invalid. Review the configured source; no instructions were invented', 503)


def applicable(procedure, incident):
    scope = procedure['applicability']
    return (procedure['status'] == 'approved' and scope['source'] == incident['source']
            and scope['endpoint'] == incident['endpoint'] and incident['kind'] in scope['incident_kinds']
            and (not procedure['fictional'] or incident['demo_metadata']))
