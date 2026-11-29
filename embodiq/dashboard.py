"""Local team workflow beside read-only source evidence, independent of collection."""

import json
import logging
import sqlite3
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .investigate import NotFound, investigate
from .investigate_reports import PAGE
from .investigation import live_assessment, recorded_investigation
from .live_board import DEMO_AREAS, MAX_WINDOW_MINUTES, WINDOW_MINUTES, live_board
from . import panels
from .scorecard import render as render_scorecard, scorecard
from .signal_feed import signal_feed
from .robot_store import late_reports, outgoing_publications, read_robot_report, robot_coverage, robot_reports
from .store import read_observation, read_rows, utc_now
from .timeline import combined_timeline
from .truth import RunStillLive
from .workspace import recorded_workspace
from .workflow import Workflow, WorkflowError

log = logging.getLogger(__name__)
EPISODE_LINKS_UNAVAILABLE = "Episode links unavailable: the team store cannot be read"

# The dashboard fonts (#86) and their OFL licences, served from embodiq/fonts: a fixed list, never a path from the URL.
FONTS = {f"/fonts/{name}{suffix}" for name in ("inter", "space-grotesk", "jetbrains-mono")
         for suffix in (".woff2", "-OFL.txt")}


def evidence(path, start=None, end=None, limit=500):
    available = Path(path).exists()
    return {
        "available": available,
        "generated_at": utc_now(),
        "latest": read_rows(path, "observations", 1000, latest=True) if available else [],
        "recent": read_rows(path, "observations") if available else [],
        "diagnostics": read_rows(path, "collection_diagnostics", exclude_mqtt=True) if available else [],
        "investigation": recorded_investigation(path, available, start, end, limit),
        "live": live_assessment(path, available),
        "robot_reports": robot_reports(path) if available else [],
        "robot_coverage": robot_coverage(path) if available else {"diagnostics": [], "gaps": []},
        "outgoing_publications": outgoing_publications(path) if available else [],
        "late_reports": late_reports(path) if available else [],
    }


def evidence_id(identifier):
    """A positive SQLite row id from a URL path segment, or None."""
    if not identifier.isdecimal() or len(identifier) > 19 or not 0 < int(identifier) < 2**63:
        return None
    return int(identifier)


def make_server(path, port=8080, *, workflow_path=None, workspace_config=None, procedure_catalog=None,
                investigation_config=None, live_areas=None, truth_path=None, baseline=None, inference_path=None,
                likely_causes=None, health=None, early_warning=None, explanations=False, case_memory=None,
                language=None, provider=None, warning_causes=None):
    """`truth_path`: the packaging demo's injected-fault truth store. Only the scorecard reads it, and only after
    the run ended; until then /scorecard and /api/scorecard answer like an unknown route.
    `baseline`: healthy-baseline bands (`embodiq.baseline`) to judge new observations against on a server thread.
    `health`: a TSPulse health model (`embodiq.tspulse.Health`) to score new observations with on its own thread.
    Deviations and health scores go to the inference store at `inference_path` (default beside the evidence file).
    `likely_causes`: a likely-causes model (any object with the `embodiq.likely_causes.LikelyCausesModel`
    interface, as `health=` takes a TSPulse model), or {"model": trained model directory, "confidence_level": 0.9} for the shipped
    one; it names the likely causes of each fault incident episode on a server thread (`embodiq.likely_causes`),
    stored in the same inference store. An
    unfamiliar pattern shows the approved generic first-checks SOP from the procedure catalog, when one applies.
    `early_warning`: {"forecaster": Chronos or None (straight-line trend only), "levels": {"trend", "chronos"}: the
    signal-only gate's levels from the false-warning budget (`early_warning.tuned_levels`), "sop": callable
    (default: the procedure catalog's SOP-by-tag lookup, `explanation.planned_sop`)}; "gate": "cause-table" with
    "threshold" runs today's gate instead (the benchmark's comparison only)
    forecasts fault 104 on the pneumatic stations on a server thread (`embodiq.early_warning`); it names the likely
    cause with the likely-causes model when that is set.
    `explanations`: build each fault incident episode's evidence pack on a server thread (`embodiq.explanation`);
    the incident detail then carries it and its template explanation.
    `case_memory`: a calibrated `embodiq.case_memory.Memory` compares each fault incident episode on the pneumatic
    stations with the earlier ones on its station on a server thread: case matches, similar episodes, recurrence.
    `language`: the site's default language for the incident explanation ("en" or "de"; default "en", #55). Each
    viewer may switch in the workspace header (`?lang=` on the incident detail). An explanation run words this
    language; another one only when a viewer asks (`language` in the run request, #59).
    `provider`: the local language model at the writer seam (any object with `served_name`, `title` and `chat`,
    like `local_model.LocalModel` or a test fake), as `health=`, `early_warning=` and `likely_causes=` take theirs;
    default: the runtime `investigation_config` names. Passing one turns the investigator on.
    `warning_causes`: the warning-time likely-causes model (`embodiq.warning_causes`: any object with its interface
    and `gate()`, or {"model": trained model directory, "confidence_level": 0.9}). `/api/warning-causes` and the
    scorecard say whether its gate is on and why, with its numbers and the nearest-match rule's; without one, off."""
    from . import language as shown_language
    from .language import DEFAULT_LANGUAGE, LANGUAGES, NAMES, UnknownLanguage, checked_language
    site_language = checked_language(language or DEFAULT_LANGUAGE)
    languages = (site_language, *(other for other in LANGUAGES if other != site_language))
    language_choices = {"site": site_language, "choices": [{"id": code, "name": NAMES[code]} for code in languages]}
    inference_path = inference_path or str(path) + ".inferences.sqlite"
    workflow = Workflow(path, workflow_path or str(path) + ".workflow.sqlite", workspace_config, procedure_catalog,
                        inference_path)
    from .agent import Investigations
    investigations = Investigations(workflow, investigation_config, explanations=explanations, languages=languages,
                                    provider=provider)
    from .watch import Watch
    watch = Watch(workflow, investigations)
    from .baseline import Monitor
    from .tspulse import Monitor as HealthMonitor
    bands = baseline and Monitor(path, inference_path, baseline)
    scored = health and HealthMonitor(path, inference_path, health)
    monitors = [worker for worker in (bands, scored) if worker]
    from .likely_causes import DEFAULT_CONFIDENCE_LEVEL, LikelyCauses, Worker
    namer = model = None
    if likely_causes:
        # A likely-causes model object (`likely_causes.LikelyCausesModel`), or {"model": dir, "confidence_level"}
        # for the shipped one, loaded here.
        model = likely_causes if hasattr(likely_causes, "name") else LikelyCauses(
            likely_causes["model"], likely_causes.get("confidence_level", DEFAULT_CONFIDENCE_LEVEL))
        namer = Worker(workflow, path, inference_path, model)
    from .warning_causes import load as load_warning_causes
    warned_namer, warning_causes_status = load_warning_causes(warning_causes)
    from . import case_memory as cases
    matcher = case_memory and cases.Worker(workflow, path, inference_path, case_memory)
    from . import early_warning as warning
    if early_warning is not None:
        options = {key: early_warning[key] for key in ("forecaster", "threshold", "sop", "gate", "levels")
                   if key in early_warning}
        if "sop" not in options and procedure_catalog is not None:
            from .explanation import planned_sop
            options["sop"] = planned_sop(procedure_catalog)  # the SOP-by-tag lookup of the incident explanation
        # At warning time the warning-time model names causes when its gate is on, else its nearest-match rule
        # (owner decisions 2026-11-28); the likely-causes model is measured at the fault report, never at the warning.
        monitors.append(warning.monitor(path, inference_path, options | {"likely_causes": warned_namer}))
    explainer = None
    if explanations:
        from .explanation import Explainer, Worker as ExplainerWorker
        explainer = ExplainerWorker(Explainer(workflow, path, inference_path, likely_causes=bool(likely_causes),
                                              baseline=bool(baseline), early_warning=early_warning is not None,
                                              case_memory=case_memory is not None))
    write_token = secrets.token_urlsafe(32)
    # The Brain panel's model layers (#89): each one's server thread, True when it runs inside another's, or off.
    forecasting = early_warning is not None and monitors[-1]
    layers = {"healthy-bands": bands, "tspulse": scored, "early-warning": forecasting,
              "chronos": forecasting if early_warning and early_warning.get("forecaster") else None,
              "likely-causes": namer, "case-memory": matcher, "local-model": investigations.configured}

    def model_workers():
        """Each inference layer's server thread: running, error (with the message) or stopped."""
        return [worker.status() for worker in (*monitors, namer, explainer, matcher) if worker]

    def window(params):
        minutes = params.get("minutes", str(WINDOW_MINUTES))
        if not minutes.isdecimal() or len(minutes) > 3:
            raise ValueError("Live window minutes must be a whole number")
        return int(minutes)

    def live(params, areas):
        board = live_board(path, window(params), areas, inference_path, early_warning is not None)
        # A tile's warning links to its warning episode (#75); each machine names its open episode, warning or
        # incident, whether or not its warning still holds, and the newest one: the Live board selects that machine
        # and stays on it while its episode is open (#98). A team store that cannot be read is said, never silent.
        board["episode_links"] = None
        try:
            episodes = workflow.open_warning_episodes() if early_warning is not None else {}
            open_episodes = workflow.open_episodes()
        except (sqlite3.Error, OSError):
            log.exception("Live board: episode links unavailable, the team store cannot be read")
            episodes, open_episodes = {}, []
            board["episode_links"] = {"state": "unavailable", "label": EPISODE_LINKS_UNAVAILABLE}
        if early_warning is not None:
            for machine in board["machines"]:
                if machine.get("early_warning") and machine["early_warning"]["likely_causes"] is None:
                    machine["early_warning"]["cause"] = warning_causes_status["short"]  # none named: says why
                    machine["early_warning"]["cause_short"] = warning_causes_status["short_label"]
                if machine.get("early_warning") and machine["id"] in episodes:
                    machine["early_warning"]["episode"] = {
                        "id": episodes[machine["id"]], "href": f"/?view=warnings&event={episodes[machine['id']]}"}
        shown = {machine["id"]: machine for machine in board["machines"]}
        board["newest_episode"] = None
        for source, identifier, kind in open_episodes:
            if source in shown:
                view = "warnings" if kind == "warning" else "incidents"
                shown[source]["episode"] = {"id": identifier, "kind": kind, "href": f"/?view={view}&event={identifier}"}
                board["newest_episode"] = board["newest_episode"] or {"machine": source, "id": identifier}
        shown = viewer(shown_language.live, board, params.get("lang"))
        return shown | {"models": panels.models(layers, shown["language"])}  # the Brain panel's paths (#89)

    def signals(params, areas):  # the Signals panel's chart feed of one machine (#90)
        minutes = window(params)
        if not 1 <= minutes <= MAX_WINDOW_MINUTES:
            raise ValueError(f"Live window minutes must be between 1 and {MAX_WINDOW_MINUTES}")
        return viewer(lambda _, language: signal_feed(path, params.get("machine", ""), minutes, baseline,
                                                      inference_path, language, areas), None, params.get("lang"))

    from .episodes import Episodes
    episodes = Episodes(workflow, investigations, path, inference_path, warning_causes_status,
                        early_warning=early_warning is not None, case_memory=case_memory is not None)

    def episode_detail(identifier, language):
        """An incident episode or a warning episode (#75) as the workspace shows it (`episodes.Episodes`), every
        text the server wrote in the viewer's `language` (#96), and the Live board's Agent panel of it (#89)."""
        shown = shown_language.episode(episodes.recorded(identifier, language), language)
        return shown | {'agent': panels.agent(shown, language)}

    def viewer(wording, payload, lang):
        """`payload` worded in the viewer's language: `lang` (the `?lang=` value), or the site's when there is none.
        Every route words through here: an unknown language is one typed error (`UnknownLanguage`), a 400."""
        try:
            return wording(payload, checked_language(site_language if lang is None else lang))
        except UnknownLanguage as error:
            raise WorkflowError(str(error), 400) from None

    def lang(query):
        return parse_qs(query).get("lang", [None])[0]

    def change(params, areas):
        return viewer(shown_language.investigate, investigate(path, params.get("machine", ""), params.get("at", ""),
                                                              areas), params.get("lang"))

    def older_reports(params, areas):  # Load more: the next, older page of raw reports
        before = evidence_id(params.get("before", ""))
        if before is None:
            raise ValueError("Load more needs the id of the oldest report shown")
        view = investigate(path, params.get("machine", ""), params.get("at", ""), areas, before)
        return viewer(shown_language.reports, view.get("reports") or {"limit": PAGE, "reports": [], "truncated": False,
                                                                      "more": None}, params.get("lang"))

    READ_MODELS = {"/api/live": ("Live", {"minutes", "lang"}, live),
                   "/api/live/signals": ("Live signals", {"machine", "minutes", "lang"}, signals),
                   "/api/investigate": ("Investigate", {"machine", "at", "lang"}, change),
                   "/api/investigate/reports": ("Investigate", {"machine", "at", "before", "lang"}, older_reports)}
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urlsplit(self.path)
            if parsed.path == "/api/warning-causes":
                self.json_response(200, warning_causes_status)
            elif parsed.path == "/api/languages":  # the shared header's EN/DE switch starts a viewer here (#95)
                self.json_response(200, language_choices)
            elif parsed.path in ("/api/incidents", "/api/procedures", "/api/agents", "/api/overview") or parsed.path.startswith(("/api/incidents/", "/api/warnings/", "/api/references/", "/api/investigations/")):
                try:
                    if parsed.path == "/api/overview":
                        from .workspace import operations_overview
                        payload = viewer(shown_language.overview, operations_overview(  # viewer's language (#100)
                            workflow, live_assessment(path, Path(path).exists()),
                            warning.open_warnings(inference_path) if early_warning is not None else None),
                            lang(parsed.query))
                    elif parsed.path == "/api/agents":  # each run's step log in the viewer's language (#104)
                        payload = viewer(shown_language.agents, investigations.view() | {
                            'watch': watch.view(), 'model_workers': model_workers()}, lang(parsed.query))
                    elif parsed.path.startswith('/api/investigations/'):
                        payload = viewer(shown_language.investigation_run, investigations.detail(
                            parsed.path.removeprefix('/api/investigations/')), lang(parsed.query))
                    elif parsed.path == "/api/procedures":
                        from .procedures import read_catalog
                        payload = {"procedures": read_catalog(procedure_catalog)}
                    elif parsed.path == "/api/incidents":
                        payload = viewer(shown_language.listing, workflow.view(), lang(parsed.query))  # #96
                        payload |= {"write_token": write_token, "languages": language_choices}
                    elif parsed.path.startswith("/api/references/"):
                        identifier = parsed.path.removeprefix("/api/references/")
                        if not identifier.isdecimal() or len(identifier) > 18:
                            raise WorkflowError("Reference not found", 404)
                        payload = workflow.inspect(int(identifier))
                    elif parsed.path.startswith("/api/warnings/"):  # a warning episode (#75)
                        identifier = parsed.path.removeprefix("/api/warnings/")
                        workflow.require(identifier, warning=True)
                        payload = viewer(episode_detail, identifier, lang(parsed.query))
                    else:
                        identifier = parsed.path.removeprefix("/api/incidents/")
                        if identifier.endswith("/checklist/source"):
                            identifier = identifier.removesuffix("/checklist/source")
                            workflow.require(identifier, warning=False)
                            payload = workflow.checklist_source(identifier)
                        else:
                            workflow.require(identifier, warning=False)
                            payload = viewer(episode_detail, identifier, lang(parsed.query))
                    self.json_response(200, payload)
                except WorkflowError as error:
                    self.json_response(error.status, {"error": str(error)})
                except (sqlite3.Error, OSError):
                    self.json_response(503, {"error": "Workflow or evidence database unavailable"})
            elif parsed.path == "/":
                self.respond(200, "text/html; charset=utf-8",
                             Path(__file__).with_name("workspace.html").read_bytes())
            elif parsed.path == "/evidence":
                self.respond(200, "text/html; charset=utf-8",
                             Path(__file__).with_name("dashboard.html").read_bytes())
            elif parsed.path == "/live":
                self.respond(200, "text/html; charset=utf-8", Path(__file__).with_name("live.html").read_bytes())
            elif parsed.path == "/investigate":
                self.respond(200, "text/html; charset=utf-8",
                             Path(__file__).with_name("investigate.html").read_bytes())
            elif parsed.path in ("/scorecard", "/api/scorecard"):
                try:
                    if truth_path is None:
                        raise LookupError("No truth store")
                    card = scorecard(truth_path, workflow, path, inference_path, model_workers(),
                                     warning_causes_status)
                except (LookupError, RunStillLive):
                    self.respond(404, "text/plain", b"Not found")
                except (sqlite3.Error, OSError):
                    self.json_response(503, {"error": "Scorecard data unavailable"})
                else:
                    try:  # its labels in the viewer's language (#96), on the page and in the API alike
                        card = viewer(shown_language.scorecard, card, lang(parsed.query))
                    except WorkflowError as error:
                        self.json_response(error.status, {"error": str(error)})
                    else:
                        if parsed.path == "/scorecard":
                            self.respond(200, "text/html; charset=utf-8", render_scorecard(card))
                        else:
                            self.json_response(200, card)
            elif parsed.path in ("/workspace.js", "/workspace.css", "/board.js", "/live.js", "/investigate.js",
                                 "/concept.css", "/ui.js", "/panels.js"):
                kind = "text/javascript" if parsed.path.endswith(".js") else "text/css"
                self.respond(200, kind + "; charset=utf-8",
                             Path(__file__).with_name(parsed.path[1:]).read_bytes())
            elif parsed.path in FONTS:  # served by Embodiq itself: no internet at runtime (ADR 0005)
                kind = "font/woff2" if parsed.path.endswith(".woff2") else "text/plain; charset=utf-8"
                self.respond(200, kind, (Path(__file__).parent / parsed.path[1:]).read_bytes())
            elif parsed.path in ("/api/evidence", "/api/workspace"):
                try:
                    params = parse_qs(parsed.query)
                    payload = evidence(path, params.get("start", [None])[0], params.get("end", [None])[0],
                                       int(params.get("limit", [500])[0]))
                    if parsed.path == "/api/workspace":  # its texts in the viewer's language (#100)
                        payload = viewer(shown_language.workspace, recorded_workspace(payload), lang(parsed.query))
                    else:  # its labels in the viewer's language (#96)
                        payload = viewer(shown_language.evidence, payload, lang(parsed.query))
                except ValueError as error:
                    self.respond(400, "application/json", json.dumps({"error": str(error)}).encode())
                except sqlite3.Error:
                    self.respond(503, "application/json", b'{"error":"Evidence database unavailable"}')
                else:
                    self.respond(200, "application/json", json.dumps(payload).encode())
            elif parsed.path in READ_MODELS:
                self.read_model(*READ_MODELS[parsed.path], parsed.query)
            elif parsed.path == "/api/timeline":
                try:
                    params = parse_qs(parsed.query)
                    payload = viewer(shown_language.timeline, combined_timeline(
                        path, params.get("start", [None])[0], params.get("end", [None])[0],
                        int(params.get("limit", [200])[0])), lang(parsed.query))
                except ValueError as error:
                    self.respond(400, "application/json", json.dumps({"error": str(error)}).encode())
                except sqlite3.Error:
                    self.respond(503, "application/json", b'{"error":"Evidence database unavailable"}')
                else:
                    self.respond(200, "application/json", json.dumps(payload).encode())
            elif parsed.path.startswith("/api/robot-reports/"):
                identifier = evidence_id(parsed.path.removeprefix("/api/robot-reports/"))
                if identifier is None:
                    self.respond(404, "text/plain", b"Not found")
                    return
                try:
                    payload = read_robot_report(path, identifier)
                except sqlite3.Error:
                    self.respond(503, "application/json", b'{"error":"Evidence database unavailable"}')
                else:
                    if payload is None:
                        self.respond(404, "application/json", b'{"error":"Robot report not found"}')
                    else:
                        self.respond(200, "application/json", json.dumps(payload).encode())
            elif parsed.path.startswith("/api/observations/"):
                identifier = evidence_id(parsed.path.removeprefix("/api/observations/"))
                if identifier is None:
                    self.respond(404, "text/plain", b"Not found")
                    return
                try:
                    payload = read_observation(path, identifier) if Path(path).exists() else None
                except sqlite3.Error:
                    self.respond(503, "application/json", b'{"error":"Evidence database unavailable"}')
                else:
                    if payload is None:
                        self.respond(404, "application/json", b'{"error":"Observation not found"}')
                    else:
                        self.respond(200, "application/json", json.dumps(payload).encode())
            else:
                self.respond(404, "text/plain", b"Not found")

        def do_POST(self):
            route, query = urlsplit(self.path).path, urlsplit(self.path).query
            # A refusal in the viewer's language (`?lang=`), else the site's; the action itself takes no language.
            said = lang(query) if lang(query) in LANGUAGES else site_language
            if route not in ("/api/watch", "/api/incidents/sync") and not route.startswith(("/api/incidents/", "/api/warnings/", "/api/notifications/")):
                self.send_error(501, "Evidence writes are unavailable")
                return
            try:
                expected_host = f"127.0.0.1:{self.server.server_port}"
                host = self.headers.get("Host")
                if host not in (expected_host, f"localhost:{self.server.server_port}"):
                    raise WorkflowError("Same-application Host required", 403)
                origin = self.headers.get("Origin")
                if origin and origin != "http://" + host:
                    raise WorkflowError("Same-application Origin required", 403)
                if not secrets.compare_digest(self.headers.get("X-Embodiq-Token", "").encode(), write_token.encode()):
                    raise WorkflowError("Same-application write token required", 403)
                if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
                    raise WorkflowError("Content-Type must be application/json", 415)
                length = self.headers.get("Content-Length", "")
                if not length.isdecimal() or not 0 < int(length) <= 16384:
                    raise WorkflowError("JSON body must be 1..16384 bytes", 413)
                try:
                    body = json.loads(self.rfile.read(int(length)))
                except (ValueError, UnicodeDecodeError, RecursionError):
                    raise WorkflowError("Invalid JSON object")
                if not isinstance(body, dict):
                    raise WorkflowError("JSON body must be an object")
                if route == "/api/watch":
                    payload = investigations.view() | {"watch": watch.configure(body)}
                elif route == "/api/incidents/sync":
                    if set(body) - {"limit", "new_dataset"}:
                        raise WorkflowError("Unknown sync fields")
                    payload = workflow.sync(body.get("limit", 500), body.get("new_dataset", False))
                elif route.startswith(("/api/incidents/", "/api/warnings/")):
                    # An incident episode's actions, or a warning episode's (#75); each route takes only its own.
                    warned = route.startswith("/api/warnings/")
                    identifier, _, act = route.removeprefix("/api/warnings/" if warned else "/api/incidents/").partition("/")
                    workflow.require(identifier, warning=warned)
                    if not warned and act.startswith("checklist/steps/"):
                        payload = workflow.update_step(identifier, act.removeprefix("checklist/steps/"), body)
                    elif not warned and act == "checklist":
                        payload = workflow.create_checklist(identifier, body)
                    elif not warned and act == "transition":
                        payload = workflow.transition(identifier, body)
                    elif warned and act == "close":
                        workflow.close_warning(identifier, body)
                        payload = episode_detail(identifier, site_language)
                    elif act == "confirmed-cause":
                        payload = workflow.correct_confirmed_cause(identifier, body)
                    elif act == "questions":
                        payload = investigations.ask(identifier, body)
                    elif act == "investigations":
                        payload = investigations.start(identifier, body)
                    else:
                        raise WorkflowError("Action not found", 404)
                elif route.startswith("/api/notifications/") and route.endswith("/read"):
                    identifier = route.removeprefix("/api/notifications/").removesuffix("/read")
                    if not identifier.isdecimal() or len(identifier) > 18:
                        raise WorkflowError("Notification not found", 404)
                    payload = workflow.read_notification(int(identifier), body)
                else:
                    raise WorkflowError("Action not found", 404)
                self.json_response(200, payload)
            except WorkflowError as error:
                self.json_response(error.status, {"error": shown_language.refusal(str(error), said)})
            except (sqlite3.Error, OSError):
                self.json_response(503, {"error": shown_language.refusal("Workflow or evidence database unavailable",
                                                                         said)})

        def read_model(self, label, allowed, build, query):
            """A Live or Investigate read: unknown parameter or bad value 400, unknown machine or change 404,
            evidence database unreadable 503."""
            try:
                params = parse_qs(query, keep_blank_values=True)
                if set(params) - allowed:
                    raise ValueError(f"Unknown {label} parameter")
                payload = build({key: values[-1] for key, values in params.items()},
                                DEMO_AREAS if live_areas is None else live_areas)
            except ValueError as error:
                self.json_response(400, {"error": str(error)})
            except NotFound as error:
                self.json_response(404, {"error": str(error)})
            except sqlite3.Error:
                self.json_response(503, {"error": "Evidence database unavailable"})
            else:
                self.json_response(200, payload)

        def json_response(self, status, payload):
            self.respond(status, "application/json", json.dumps(payload).encode())

        def respond(self, status, kind, body):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    class ApplicationServer(ThreadingHTTPServer):
        def server_close(self):
            for monitor in monitors:
                monitor.close()
            if namer:
                namer.close()
            if explainer:
                explainer.close()
            if matcher:
                matcher.close()
            watch.close()
            investigations.close()
            super().server_close()
    try:
        server = ApplicationServer(("127.0.0.1", port), Handler)
    except BaseException:
        watch.close()
        investigations.close()
        raise
    watch.thread.start()
    for monitor in monitors:
        monitor.thread.start()
    if namer:
        namer.thread.start()
    if explainer:
        explainer.thread.start()
    if matcher:
        matcher.thread.start()
    return server


def serve(path, port=8080, **options):
    with make_server(path, port, **options) as server:
        print(f"Evidence dashboard: http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()
