"""An incident or warning episode as the workspace and the Live board show it (`dashboard.episode_detail`): the
team's record, and beside it what was inferred for it. A warning episode carries its forecast state and the causes
named at its open; a stop that took its warning episode over (ADR 0008) says how far ahead it warned, with its two
anchors labelled apart (ADR 0001); a stop after a closed warning episode refers back to it. Reads the stores only:
no HTTP, no wording beyond English (`language.episode` words the whole view afterwards)."""

from . import case_memory as cases, early_warning as warning, outcomes
from .baseline import deviations_at
from .known_causes import causes_short
from .language import back_reference
from .likely_causes import SOURCES, for_incident
from .store import instant, machine_time
from .tspulse import health_score_at
from .unfamiliar import first_checks
from .workflow import STOP_ANCHOR, WARNING_ANCHOR


class Episodes:
    """The episode views of one dashboard: its stores, and which layers run (`early_warning`, `case_memory`: on or
    off), with the warning-time likely causes' status (`warning_causes.load`)."""

    def __init__(self, workflow, investigations, evidence_path, inference_path, warning_causes, *,
                 early_warning=False, case_memory=False):
        self.workflow, self.investigations = workflow, investigations
        self.evidence_path, self.inference_path = evidence_path, inference_path
        self.warning_causes, self.early_warning, self.case_memory = warning_causes, early_warning, case_memory

    def recorded(self, identifier, language):
        """The episode's record and what was inferred for it, in English but for its explanation (`language`)."""
        payload = self.workflow.detail(identifier, language)
        payload['investigation'] = self.investigations.view(identifier)
        payload['deviations'] = deviations_at(self.inference_path, payload.get('source'), payload.get('recorded_at'))
        # A warning episode names no likely cause (spec #83); the API says why.
        named = payload['likely_causes'] = None if payload['kind'] == 'warning' else for_incident(
            self.inference_path, identifier)
        if named and named['unfamiliar'] and named['unfamiliar']['flag']:
            named['unfamiliar']['first_checks'] = first_checks(payload['response_plan']['applicable_procedures'])
        payload['health_score'] = health_score_at(self.inference_path, payload.get('source'),
                                                  payload.get('recorded_at'))
        if self.case_memory:
            payload['case_memory'] = cases.for_incident(self.inference_path, identifier)
        anchor = payload['references'][0]['row_id']  # the warning, or the stop's fault report
        if payload['kind'] == 'warning':
            return self.warning_episode(payload, anchor)
        if self.early_warning and payload.get('source') in SOURCES:
            payload['early_warning'] = warning.for_incident(  # a taken-over warning: up to its stop anchor (#97)
                self.inference_path, payload, payload['likely_causes'],
                payload.get('warned_by') and machine_time(self.evidence_path, anchor))
        payload['warned'] = payload['anchors'] = None
        if payload.get('warned_by'):
            self.stopped_warning(payload, anchor)
        payload['prior_warning'] = payload.get('prior_warning') and self.prior_warning(payload)
        return payload

    def warning_episode(self, payload, anchor):
        """A warning episode: the causes named at its open (or why none), its close outcomes and its forecast."""
        status = self.warning_causes
        payload['likely_causes_gate'] = status
        payload['likely_causes_note'] = status['short']
        opened_at = next((warning.at_open(w)['payload'] for w in warning.episode_warnings(
            self.inference_path, payload['warnings']) if warning.opened_observation(w) <= anchor), {})
        by = opened_at.get('likely_causes_by') or status['by']
        if opened_at.get('likely_causes') is not None and by:
            # The causes named at the warning's open, an inference, by the model (gate on) or the nearest-match
            # rule (gate off), each with its own numbers and which one ran.
            payload['likely_causes'] = {'label': by['label'], 'named_by': by['id'], 'note': by['note'],
                                        'short_label': causes_short(opened_at['likely_causes']),
                                        'causes': opened_at['likely_causes'], 'gate': status,
                                        'measured_text': by['measured_text']}
            payload['likely_causes_note'] = None
        payload['outcomes'] = [{'code': code, 'label': outcomes.label(code)} for code in outcomes.CODES]
        payload['warning'] = warning.episode_view(self.inference_path, payload['warnings'], anchor)
        return payload

    def stopped_warning(self, payload, anchor):
        """A warning episode that became this incident episode when its station stopped (ADR 0008): how far ahead
        it warned, and its two anchors labelled apart (ADR 0001): the warning, an inference; the fault report
        (`anchor`), an observation."""
        warned = payload.pop('warned_by')
        lead = warning.lead_hours(self.inference_path, warned['warnings'], machine_time(self.evidence_path, anchor))
        payload['warned'] = {
            'lead_hours': lead, 'opened_at': warned['opened_at'],
            'label': f"Warned {warning.hours_text(lead)} h ahead" if lead is not None else "Warned before this stop",
            'warning': warning.episode_view(self.inference_path, warned['warnings'], warned['reference']['row_id'])}
        payload['anchors'] = [
            {'role': 'warning', 'kind': 'inference', 'label': WARNING_ANCHOR, 'inference_ids': warned['warnings'],
             'reference': warned['reference'], 'at': warned['opened_at']},
            {'role': 'stop', 'kind': 'observation', 'label': STOP_ANCHOR, 'reference': payload['references'][0],
             'at': payload['recorded_at']}]

    def prior_warning(self, payload):
        """The closed warning episode this stop refers back to (ADR 0008): its close stands, unchanged; the label
        is worded from the close outcome's code."""
        closed = self.workflow.team_record(payload['prior_warning'])
        outcome = closed['outcome']
        hours = round((instant(payload['recorded_at']) - instant(outcome['at'])).total_seconds() / 3600, 1)
        hours = hours if hours >= 0 else None
        return {'id': closed['id'], 'href': f"/?view=warnings&event={closed['id']}",
                'outcome': outcome | {'label': outcomes.label(outcome['code'])}, 'hours': hours,
                'label': back_reference(outcome['code'], hours, "en")}
