"""Explicit, bounded server-owned detection; inspection never starts work."""
import json
import sqlite3
from threading import Event, Lock, Thread
import time

from . import inferences
from .store import utc_now
from .workflow import WorkflowError, encode

STOP_CLAIMED = 'automatic stop claim'  # the activity that marks a taken-over record's stop as claimed, once


class Watch:
    def __init__(self, workflow, investigations):
        self.workflow, self.investigations = workflow, investigations
        self.stopped, self.lock = Event(), Lock()
        self.last_sync, self.error = None, None
        # Spent attempts whose explanation run waits for its evidence pack: incident id -> (claimed at, monotonic).
        # The run claims its queue place only once the pack exists (owner decision 2026-11-22).
        self.waiting = {}
        self.thread = Thread(target=self.run, daemon=True, name='embodiq-watch')

    def settings(self):
        default = {'enabled': False, 'automatic': False, 'limit': 3, 'activation_at': None, 'cursor': 0}
        if not self.workflow.path.exists():
            return default
        with self.workflow.connection() as db:
            if not db.execute("SELECT name FROM sqlite_master WHERE name='watch_settings'").fetchone():
                return default
            row = db.execute('SELECT payload FROM watch_settings WHERE id=1').fetchone()
            return json.loads(row[0]) if row else default

    def view(self):
        settings = self.settings()
        attempts = []
        if settings['activation_at']:
            with self.workflow.connection() as db:
                attempts = [dict(row) for row in db.execute('SELECT * FROM automatic_attempts ORDER BY rowid DESC LIMIT 100')]
                used = db.execute('SELECT count(*) FROM automatic_attempts').fetchone()[0]
        else:
            used = 0
        return settings | {'used': used, 'remaining': max(0, settings['limit'] - used),
            'status': ('off' if not settings['enabled'] else
                       'automatic_unavailable' if settings['automatic'] and not self.investigations.configured else
                       'automatic' if settings['automatic'] else 'detection_only'),
            'last_sync': self.last_sync, 'error': self.error, 'attempts': attempts,
            'interval_seconds': .5, 'sync_limit': 500,
            'budget_policy': 'Persistent total attempt allowance; failures and interrupted claims consume an attempt. No automatic retries.'}

    def configure(self, body):
        if (set(body) != {'enabled', 'automatic', 'limit'} or type(body['enabled']) is not bool
                or type(body['automatic']) is not bool or type(body['limit']) is not int or not 1 <= body['limit'] <= 100):
            raise WorkflowError('Watch requires enabled/automatic booleans and a total attempt limit of 1..100')
        if body['automatic'] and (not body['enabled'] or not self.investigations.configured):
            raise WorkflowError('Automatic investigation requires enabled detection and a configured local model', 409)
        with self.lock:
            old = self.settings()
            # Attach explicitly before enabling; attachment history is never eligible.
            if body['enabled'] and not old['enabled']:
                self.workflow.sync()
            with self.workflow.connection(True) as db:
                db.execute('CREATE TABLE IF NOT EXISTS watch_settings(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)')
                db.execute('''CREATE TABLE IF NOT EXISTS automatic_attempts(
                    incident_id TEXT PRIMARY KEY REFERENCES incidents(id), at TEXT NOT NULL,
                    run_id TEXT, error TEXT)''')
                settings = old | body
                if body['automatic'] and not old['automatic']:
                    settings.update(activation_at=utc_now(), cursor=db.execute('SELECT COALESCE(MAX(rowid),0) FROM incidents').fetchone()[0])
                # Detection-only mode still has an activation marker for allowance inspection.
                settings['activation_at'] = settings['activation_at'] or utc_now()
                db.execute('INSERT OR REPLACE INTO watch_settings VALUES(1,?)', (encode(settings),))
        return self.view()

    def run(self):
        while not self.stopped.wait(.5):
            try:
                with self.lock:
                    settings = self.settings()
                    if not settings['enabled']:
                        continue
                    self.workflow.sync(limit=500)
                    self.last_sync, self.error = utc_now(), None
                    if settings['automatic'] and self.investigations.configured:
                        self.dispatch(settings)
                    elif self.waiting:
                        self.release()  # attempts already spent still start once their pack exists
            except (WorkflowError, sqlite3.Error, OSError) as error:
                self.error = str(error) if isinstance(error, WorkflowError) else 'Workflow or evidence unavailable'

    def dispatch(self, settings):
        # Claim and spend durably before any freeze/provider work. A crash cannot retry it.
        claims = []
        with self.workflow.connection(True) as db:
            used = db.execute('SELECT count(*) FROM automatic_attempts').fetchone()[0]
            rows = db.execute('SELECT rowid AS sequence,* FROM incidents WHERE rowid>? ORDER BY rowid LIMIT 100',
                              (settings['cursor'],)).fetchall()
            for row in rows:
                settings['cursor'] = row['sequence']
                incident = self.workflow.incident_payload(row)
                if (used >= settings['limit'] or not incident['automatic_eligible']
                        or incident['recorded_at'] < settings['activation_at']):
                    continue
                inserted = db.execute('INSERT OR IGNORE INTO automatic_attempts(incident_id,at) VALUES(?,?)',
                                      (incident['id'], utc_now())).rowcount
                if inserted:
                    used += 1
                    claims.append(incident)
            claims += self.takeovers(db, settings, used)
            db.execute('UPDATE watch_settings SET payload=? WHERE id=1', (encode(settings),))
        for incident in claims:
            if self.investigations.explains(incident):
                self.waiting[incident['id']] = time.monotonic()
            else:
                self.launch(incident['id'], incident['version'])
        self.release()

    def takeovers(self, db, settings, used):
        """Warning episodes that became the incident episode when their station stopped (ADR 0008), each claimed
        once, durably (its activity says so), so the stop's new evidence pack is worded like any new stop's. One
        record, one attempt: the attempt spent on its warning covers the stop; a record that has none spends one,
        as a new incident episode would."""
        claims = []
        rows = db.execute(
            "SELECT * FROM incidents i WHERE json_extract(payload,'$.kind')='fault' AND "
            "json_extract(payload,'$.automatic_eligible') AND json_extract(payload,'$.recorded_at')>=? AND "
            "EXISTS(SELECT 1 FROM activity a WHERE a.incident_id=i.id AND a.action='stopped') AND "
            "NOT EXISTS(SELECT 1 FROM activity a WHERE a.incident_id=i.id AND a.action=?) ORDER BY rowid LIMIT 100",
            (settings['activation_at'], STOP_CLAIMED)).fetchall()
        for row in rows:
            incident = self.workflow.incident_payload(row)
            spent = db.execute('SELECT 1 FROM automatic_attempts WHERE incident_id=?', (row['id'],)).fetchone()
            if not spent and used >= settings['limit']:
                note = 'No automatic attempt is left for the stop; its explanation run starts on request.'
            elif spent:
                # Waiting for the stop's pack, as a fresh claim shows (no run yet, no error).
                db.execute('UPDATE automatic_attempts SET run_id=NULL,error=NULL WHERE incident_id=?', (row['id'],))
                note = 'The automatic attempt spent on its warning episode words the stop\'s evidence pack too.'
                claims.append(incident)
            else:
                db.execute('INSERT INTO automatic_attempts(incident_id,at) VALUES(?,?)', (row['id'], utc_now()))
                used += 1
                note = 'An automatic attempt words the stop\'s evidence pack.'
                claims.append(incident)
            db.execute('INSERT INTO activity(incident_id,actor,action,at,note) VALUES(?,?,?,?,?)',
                       (row['id'], 'Automatic investigation', STOP_CLAIMED, utc_now(), note))
        return claims

    def release(self):
        """Start each waiting explanation run whose evidence pack now exists, on the episode's current version, once
        no run on it is queued or running (a warning episode's run may still be wording its warning pack when the
        station stops). One whose pack is not built within the run deadline records why; its attempt stays spent
        (ADR 0003)."""
        if not self.waiting:
            return
        ready = inferences.evidence_pack_kinds(self.workflow.inference_path)
        for identifier, since in list(self.waiting.items()):
            if self.stopped.is_set():
                return
            kind = self.workflow.team_record(identifier)['kind']
            busy = any(run['status'] in ('queued', 'running') for run in self.investigations.view(identifier)['runs'])
            if kind in ready.get(identifier, ()) and not busy:
                del self.waiting[identifier]
                self.launch(identifier)
            elif time.monotonic() - since >= self.investigations.limits['deadline_seconds']:
                del self.waiting[identifier]
                self.record(identifier, None, 'No evidence pack was built for this incident episode in time')

    def launch(self, identifier, version=None):
        if self.stopped.is_set():
            return
        run_id, error = None, None
        try:
            if version is None:
                version = self.workflow.detail(identifier)['version']
            result = self.investigations.start(identifier, {'version': version})
            run_id = result['id']
        except (WorkflowError, sqlite3.Error, OSError) as failure:
            error = str(failure) if isinstance(failure, WorkflowError) else 'Workflow or evidence unavailable'
        self.record(identifier, run_id, error)

    def record(self, identifier, run_id, error):
        with self.workflow.connection(True) as db:
            db.execute('UPDATE automatic_attempts SET run_id=?,error=? WHERE incident_id=?', (run_id, error, identifier))

    def close(self):
        self.stopped.set()
        if self.thread.ident:
            self.thread.join(timeout=6)
        for identifier in list(self.waiting):
            try:
                self.record(identifier, None, 'Application stopped before the evidence pack was built; no retry')
            except (sqlite3.Error, OSError):
                pass
        self.waiting.clear()
