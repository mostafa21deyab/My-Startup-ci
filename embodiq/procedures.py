"""Read-only, bounded procedure catalog. Approval is supplied by its source owner.

Optional per SOP: `language` (the manufacturer's, such as "de"), and `tags` for the tag lookup (`find_procedure`):
{"known_cause": "A", "component": "P1-F2"}, or {"first_checks": true} for the generic first-checks SOP. Optional per
step: `safety: true`, a safety step shown verbatim wherever it appears. `applicability` names one asset (`source`,
`endpoint`) or several (`assets`: [{source, endpoint}]), such as one air-line SOP for both pneumatic stations."""
import json
import re
from hashlib import sha256
from pathlib import Path

from .workflow import WorkflowError, encode

ITEM = {'id', 'version', 'title', 'status', 'fictional', 'source', 'applicability', 'steps'}
FIRST_CHECKS = {'first_checks': True}


def label(value, maximum=200):
    return isinstance(value, str) and 1 <= len(value.strip()) <= maximum


def valid_tag(tag):
    return isinstance(tag, dict) and (tag == FIRST_CHECKS or (
        set(tag) == {'known_cause', 'component'} and all(label(v, 40) for v in tag.values())))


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
            if not isinstance(item, dict) or not ITEM <= set(item) <= ITEM | {'language', 'tags'}:
                raise ValueError()
            if not all(label(item.get(key), 120) for key in ('id', 'version', 'title')):
                raise ValueError()
            if 'language' in item and not (isinstance(item['language'], str)
                                           and re.fullmatch(r'[a-z]{2,3}(-[A-Z]{2})?', item['language'])):
                raise ValueError()
            if 'tags' in item and not (isinstance(item['tags'], list) and 1 <= len(item['tags']) <= 20
                                       and all(valid_tag(tag) for tag in item['tags'])):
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
            if not isinstance(applicability, dict) or set(applicability) not in (
                    {'source', 'endpoint', 'incident_kinds'}, {'assets', 'incident_kinds'}):
                raise ValueError()
            assets = applicability.get('assets', [applicability])
            if not isinstance(assets, list) or not 1 <= len(assets) <= 20:
                raise ValueError()
            for asset in assets:
                if not isinstance(asset, dict) or not {'source', 'endpoint'} <= set(asset):
                    raise ValueError()
                if not label(asset['source'], 500) or not label(asset['endpoint'], 500):
                    raise ValueError()
            kinds = applicability['incident_kinds']
            if not isinstance(kinds, list) or not kinds or any(kind not in ('fault', 'coverage', 'rule') for kind in kinds):
                raise ValueError()
            steps = item['steps']
            if not isinstance(steps, list) or not 1 <= len(steps) <= 40:
                raise ValueError()
            step_ids = set()
            for step in steps:
                if not isinstance(step, dict) or set(step) - {'safety'} != {'id', 'section', 'instruction'}:
                    raise ValueError()
                if 'safety' in step and type(step['safety']) is not bool:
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
    assets = scope.get('assets', [scope])
    return (procedure['status'] == 'approved'
            and any(a['source'] == incident['source'] and a['endpoint'] == incident['endpoint'] for a in assets)
            and incident['kind'] in scope['incident_kinds']
            and (not procedure['fictional'] or incident['demo_metadata']))


def _version(procedure):
    return [(0, int(part), '') if part.isdecimal() else (1, 0, part) for part in re.split(r'[.-]', procedure['version'])]


def find_procedure(catalog, incident, known_cause=None, component=None):
    """The tag lookup: the approved SOP applicable to the incident (never a withdrawn one) tagged with this known cause
    and component, its latest version; else the generic first-checks SOP; else None."""
    usable = [item for item in catalog if applicable(item, incident)]
    for tag in ({'known_cause': known_cause, 'component': component}, FIRST_CHECKS):
        found = tagged(usable, tag)
        if found:
            return found
    return None


def tagged(items, tag):
    """The latest approved version among `items` carrying `tag` (never a withdrawn one), or None."""
    found = [item for item in items if item.get('status') == 'approved' and tag in item.get('tags', [])]
    return max(found, key=_version) if found else None
