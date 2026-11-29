import argparse
import asyncio
import json
import logging
import os
import sqlite3
from urllib.parse import urlparse

from .collector import collect
from .dashboard import serve
from .language import DEFAULT_LANGUAGE, LANGUAGES
from .local_model import DEFAULT_MODEL, MODELS, profile, settings
from .model_files import likely_causes_dir
from .setup_model import MODELS_DIR, setup_model
from .mqtt_recorder import HOST_ID, REORDER_TIMEOUT
from .publish_gate import KINDS
from .robot import SCENARIOS as ROBOT_SCENARIOS
from .simulator import ENDPOINT, OVERHEAT_SETTINGS, SCENARIOS, SettingsError, check_settings, simulate
from .store import read_rows


def positive(value):
    result = float(value)
    if not 0 < result < float("inf"):
        raise argparse.ArgumentTypeError("Must be a finite positive number")
    return result


def main():
    parser = argparse.ArgumentParser(description="Embodiq Edge local observation experiment")
    commands = parser.add_subparsers(dest="command", required=True)
    sim = commands.add_parser("simulate")
    sim.add_argument("--endpoint", default=ENDPOINT)
    sim.add_argument("--period", type=positive, default=1.0)
    sim.add_argument("--scenario", choices=SCENARIOS, default="fault",
                     help="overheat = motor thermal model and trip (docs/conveyor-motor.md; simulated, physics "
                          "simplified); the others are fixed ten-step cycles")
    sim.add_argument("--seed", type=int, default=0, help="Sensor-noise seed; the same seed gives the same run")
    collector = commands.add_parser("collect")
    collector.add_argument("--endpoint", default=ENDPOINT)
    collector.add_argument("--source", default="conveyor-sim")
    collector.add_argument("--seconds", type=positive)
    dashboard = commands.add_parser("dashboard")
    dashboard.add_argument("--port", type=int, default=8080)
    dashboard.add_argument("--workflow-db", help="Separate workflow SQLite path (default: <db>.workflow.sqlite)")
    dashboard.add_argument("--procedure-catalog", help="Read-only JSON approved-procedure catalog (no default instructions)")
    dashboard.add_argument("--workspace-config", help="JSON file with asset, team and stakeholder labels")
    for name in ("collect", "recent", "diagnostics", "dashboard"):
        command = collector if name == "collect" else dashboard if name == "dashboard" else commands.add_parser(name)
        command.add_argument("--db", default="data/observations.sqlite")
        if name in ("recent", "diagnostics"):
            command.add_argument("--limit", type=int, default=20)
    broker = commands.add_parser("broker", help="Run the demo Mosquitto config (loopback, demo credentials, ACL)")
    broker.add_argument("--port", type=int, default=1883)
    robot = commands.add_parser("simulate-robot", help="Fictional Sparkplug B robot (experimental input)")
    robot.add_argument("--scenario", choices=ROBOT_SCENARIOS, default="normal",
                       help="Scripted behavior; held needs --primary-host")
    robot.add_argument("--ticks", type=int, help="Stop after this many data reports (default: run until stopped)")
    robot.add_argument("--group", default="embodiq-demo")
    robot.add_argument("--edge-node", default="robot-cell-1")
    robot.add_argument("--device", default="robot-1")
    robot.add_argument("--period", type=positive, default=1.0)
    robot.add_argument("--primary-host", help="Sparkplug host id to wait for (STATE online) before births; "
                       "reports are held while it is offline and sent later as historical")
    mqtt_collector = commands.add_parser("collect-mqtt", help="Record every Sparkplug B robot report on a broker")
    mqtt_collector.add_argument("--source", default="robot-sim")
    mqtt_collector.add_argument("--seconds", type=positive)
    mqtt_collector.add_argument("--allow-publish", action="append", choices=KINDS, default=[],
                                help="Publish kind the gate may send (repeatable; default: none, publish nothing)")
    mqtt_collector.add_argument("--reorder-timeout", type=positive, default=REORDER_TIMEOUT,
                                help="Seconds to wait for missing, reordered messages before a sequence hole "
                                     f"is a gap and one rebirth is requested (default {REORDER_TIMEOUT:g})")
    mqtt_collector.add_argument("--host-id", default=HOST_ID,
                                help="Sparkplug host id for STATE (used only with --allow-publish state)")
    mqtt_collector.add_argument("--db", default="data/observations.sqlite")
    for command, user in ((robot, "robot-sim"), (mqtt_collector, HOST_ID)):
        command.add_argument("--broker", default="127.0.0.1:1883", help="Loopback broker HOST:PORT")
        command.add_argument("--username", default=user)
        command.add_argument("--password", default=user + "-demo", help="Demo credential from examples/mosquitto")
    walkthrough = commands.add_parser("demo", help="One owned fictional simulator/collector/workspace walkthrough (investigator off by default)")
    walkthrough.add_argument("--live-investigation", action="store_true", help="Explicit opt-in to the local model investigator (EMBODIQ_MODEL_URL, EMBODIQ_MODEL, EMBODIQ_MODEL_CONCURRENCY: requests the runtime answers at once, default 1), with one automatic attempt. With --packaging: the local model words each fault incident episode's explanation (one automatic attempt each); the template shows when its text fails the check")
    walkthrough.add_argument("--duration", type=positive, help="Stop this owned demo after this many seconds (default: Ctrl-C)")
    walkthrough.add_argument("--with-robot", action="store_true", help="Five-step conveyor + simulated robot story "
                             "over a local Mosquitto broker (needs mosquitto installed)")
    walkthrough.add_argument("--step-seconds", type=positive, default=20.0,
                             help="With --with-robot: seconds each step is held for viewing (default 20, about two minutes)")
    walkthrough.add_argument("--packaging", action="store_true", help="Simulated packaging cell playing a seeded "
                             "fault scenario on the live board (needs mosquitto installed)")
    from .fault_scenarios import builtin_scenarios
    from .simulators import DEFAULT_SCENARIOS
    defaults = ", ".join(f"{scenario} on the {name} cell" for name, scenario in sorted(DEFAULT_SCENARIOS.items(),
                                                                                       reverse=True))
    walkthrough.add_argument("--fault-scenario",
                             help="With --packaging: a built-in fault scenario name or a scenario JSON file, chosen "
                                  f"at start (default {defaults}; built in: {', '.join(builtin_scenarios())})")
    walkthrough.add_argument("--conveyor-scenario", choices=("fault", "overheat"), default="fault",
                             help="fault = the conveyor walkthrough (default); overheat = the conveyor's 60-second "
                                  "overheat story: motor current up, temperature rising, fault code, Stopped, each "
                                  "printed once the dashboard shows it (docs/conveyor-motor.md; simulated, physics "
                                  "simplified)")
    walkthrough.add_argument("--seed", type=int, help="With --packaging: seed for the run (default: the scenario's). "
                             "With --conveyor-scenario overheat: sensor-noise seed (default 0)")
    for target in (sim, walkthrough):
        target.add_argument("--overload-multiple", type=float, help="With overheat: the overload's belt load, "
                            "x rated load (default 1.5)")
        target.add_argument("--overload-start", type=float, help="With overheat: machine minute the overload begins "
                            "(default 5; one report = one machine minute)")
    from .simulators import DEFAULT as DEFAULT_SIMULATOR, SIMULATORS
    simulator_help = ("Which simulated packaging cell plays: physics = ISO 6358 flow, chamber ODE and a real part "
                      "set (docs/physics-cell.md), healthy scenarios and physics fault scenarios (format physics: "
                      "starting part ages, events, conditions); legacy = the first, fictional physics, its own fault "
                      "scenarios (earlier runs reproduce on it)")
    walkthrough.add_argument("--simulator", choices=sorted(SIMULATORS), default=DEFAULT_SIMULATOR,
                             help=f"With --packaging: {simulator_help} (default {DEFAULT_SIMULATOR})")
    walkthrough.add_argument("--run-seconds", type=positive, default=60.0,
                             help="With --packaging: real seconds the scenario's machine time plays in (default 60)")
    walkthrough.add_argument("--likely-causes-model",
                             help="With --packaging: trained likely-causes model directory, learnt from the selected "
                                  "simulator's incidents (default data/models/likely-causes-physics, or "
                                  "EMBODIQ_LIKELY_CAUSES_PHYSICS_DIR, on the physics cell; data/models/likely-causes, "
                                  "or EMBODIQ_LIKELY_CAUSES_DIR, on the legacy cell; make it with train-likely-causes "
                                  "--simulator NAME)")
    walkthrough.add_argument("--confidence-level", dest="confidence_level", type=float, default=0.9,
                             help="With --packaging: likely-causes confidence level setting (default 0.9). It is a "
                                  "target, not a measurement; the share measured on held-out generated incidents "
                                  "is shown beside it")
    for site in (dashboard, walkthrough):
        site.add_argument("--language", choices=LANGUAGES, default=DEFAULT_LANGUAGE,
                             help="Site default language of the incident explanation (default en). Each viewer can "
                                  "switch between English and German in the workspace header")
        site.add_argument("--model", choices=MODELS, help="Local model profile that words explanations and "
                          f"answers (default: EMBODIQ_MODEL, else {DEFAULT_MODEL}; see docs/research/"
                          "2026-11-21-writer-bake-off.md)")
    walkthrough.add_argument("--warning-budget", type=float, default=1 / 40,
                             help="With --packaging: false early warnings per healthy machine hour the signal-only "
                                  "gate's levels are tuned to on held-out healthy runs (default 0.025, 1 per 40 h)")
    from .likely_causes import DEFAULT_INCIDENTS, PHYSICS_INCIDENTS
    trainer = commands.add_parser("train-likely-causes", help="Generate incidents on the simulated cell, train and "
                                  "calibrate the likely-causes model (CPU: about a minute on the legacy cell, tens "
                                  "of minutes on the physics cell)")
    trainer.add_argument("--simulator", choices=sorted(SIMULATORS), default=DEFAULT_SIMULATOR,
                         help=f"The simulated cell whose incidents it learns from (default {DEFAULT_SIMULATOR})")
    trainer.add_argument("--incidents", type=int, help=f"Generated incident episodes (default {PHYSICS_INCIDENTS} on "
                         f"the physics cell, {DEFAULT_INCIDENTS} on the legacy cell: 60%% fit, 20%% calibrate, 20%% "
                         "test)")
    trainer.add_argument("--seed", type=int, default=0)
    trainer.add_argument("--out", help="Model directory (default data/models/likely-causes-physics on the physics "
                         "cell, data/models/likely-causes on the legacy cell)")
    from . import warning_causes
    warned = commands.add_parser("train-warning-causes", help="Generate incidents on the simulated cell, snapshot "
                                 "each when its early warning opens, train and calibrate the warning-time "
                                 "likely-causes model and measure it beside the nearest-match rule (CPU: minutes on "
                                 "the legacy cell, tens of minutes on the physics cell)")
    warned.add_argument("--simulator", choices=sorted(SIMULATORS), default=DEFAULT_SIMULATOR,
                        help=f"The simulated cell whose incidents it learns from (default {DEFAULT_SIMULATOR})")
    warned.add_argument("--incidents", type=int, help="Warning snapshots (default "
                        f"{warning_causes.PHYSICS_INCIDENTS} on the physics cell, {warning_causes.DEFAULT_INCIDENTS} "
                        "on the legacy cell: 60%% fit, 20%% calibrate, 20%% test)")
    warned.add_argument("--seed", type=int, default=0)
    warned.add_argument("--trend-level", type=float, help="The straight line's chance a warning needs (default: "
                        "the dashboard's level, tuned to the false-warning budget on the cell's healthy runs)")
    warned.add_argument("--out", help="Model directory (default data/models/warning-causes-<simulator>)")
    from .case_memory import CALIBRATION_INCIDENTS
    memory = commands.add_parser("calibrate-case-memory", help="Play the physics cell's generated incidents (known "
                                 "causes A-E) once and keep them, so the demo's case memory starts calibrated on "
                                 "that cell (CPU, minutes)")
    memory.add_argument("--incidents", type=int, default=CALIBRATION_INCIDENTS,
                        help=f"Generated incident episodes (default {CALIBRATION_INCIDENTS})")
    memory.add_argument("--out", help="Directory (default data/models/case-memory or EMBODIQ_CASE_MEMORY_DIR)")
    seeds = commands.add_parser("evaluate-seeds", help="Score each model beside its simple baseline over several "
                                "seeds (offline replays and generated incidents); writes a JSON report. Slow: "
                                "minutes, more with real TSPulse and Chronos")
    from .multi_seed import CASE_SEEDS, CAUSE_SEEDS, HEALTHY_SEEDS, STORY_SEEDS
    join = lambda values: ",".join(map(str, values))  # noqa: E731
    seeds.add_argument("--out", default="data/multi-seed-report.json", help="Report file (JSON)")
    seeds.add_argument("--story-seeds", default=join(STORY_SEEDS), help="Full-story seeds, comma separated")
    seeds.add_argument("--healthy-seeds", default=join(HEALTHY_SEEDS), help="Healthy-run seeds, comma separated")
    seeds.add_argument("--case-seeds", default=join(CASE_SEEDS),
                       help="Case-memory generation seeds, comma separated (empty: skip)")
    seeds.add_argument("--cause-seeds", default=join(CAUSE_SEEDS),
                       help="Likely-causes training seeds, comma separated (empty: skip)")
    seeds.add_argument("--likely-causes-model", default=str(likely_causes_dir()),
                       help="Model for the early warning's likely-causes gate, as in the demo")
    seeds.add_argument("--no-tspulse", action="store_true", help="Bands only, even when TSPulse is set up")
    seeds.add_argument("--no-chronos", action="store_true", help="Straight-line trend only, even when Chronos is "
                       "set up")
    from .datasets import datasets as known_datasets
    seeds.add_argument("--dataset", action="append", choices=sorted(known_datasets()),
                       help="Also benchmark on a public dataset (repeatable): fit on its training split, replay its "
                            "held-out split from files (no network), score each method beside its baseline against its recorded "
                            "faults. Needs setup-dataset once")
    seeds.add_argument("--dataset-dir", help="The dataset's unpacked files (default: data/datasets/NAME/raw of the "
                       "main checkout, or EMBODIQ_DATASETS_DIR/NAME/raw)")
    seeds.add_argument("--skip-simulator", action="store_true", help="Only the dataset sections; no simulated runs")
    seeds.add_argument("--simulator", choices=sorted(SIMULATORS), default="legacy",
                       help=f"{simulator_help} (default legacy here, so earlier reports reproduce)")
    seeds.add_argument("--story-scenario", help="The fault scenario the story seeds play (default: full-story on "
                       "the legacy cell, physics-story on the physics cell); a built-in name or a scenario file")
    seeds.add_argument("--network-smoke-seconds", type=int, default=0,
                       help="With --dataset: also send this many seconds of the held-out split over the real OPC UA "
                            "path into the collector and compare with the replay from files (600 = 10 minutes)")
    seeds.add_argument("--fair", action="store_true",
                       help="Only the fair setup (#72): each model as its docs say it works best (Chronos history "
                            "sweep at every size set up, TSPulse with 512 points and the vendor AD pipeline) "
                            "beside every simple baseline, every threshold tuned to one rate of false positives on held-out "
                            "healthy time; on the --dataset sections and, with --simulator physics, the physics cell")
    seeds.add_argument("--report", action="store_true",
                       help="The one report (#73): the fair setup on every --dataset and on the physics cell (Track "
                            "1; --skip-simulator leaves it out), the final scoring rules, the early-warning gate "
                            "both ways (signal-only vs today's cause table) and the decision gate; writes --out "
                            "(JSON) and the same report as a scorecard page beside it (.html)")
    bridge =commands.add_parser("calibrate-air-supply", help="The bridge (#71): measure MetroPT-3's training split, "
                                 "transfer what it can to the physics cell's air supply and check healthy simulated "
                                 "runs side by side; writes a JSON report. Needs setup-dataset metropt-3 once")
    from .air_bridge import add_arguments as bridge_arguments
    bridge_arguments(bridge)
    dataset_setup = commands.add_parser("setup-dataset", help="Download a public dataset once (checksum and licence "
                                        "recorded) into data/datasets/NAME of the main checkout")
    dataset_setup.add_argument("name", choices=sorted(known_datasets()))
    dataset_setup.add_argument("--dir", help="Where to keep it (default: data/datasets/NAME of the main checkout, or "
                               "EMBODIQ_DATASETS_DIR/NAME)")
    setup = commands.add_parser("setup-model", help="Download the local model file once and check the local runtime serves it")
    setup.add_argument("--model", choices=MODELS, help=f"Model profile (default: EMBODIQ_MODEL or {DEFAULT_MODEL})")
    setup.add_argument("--models-dir", default=MODELS_DIR, help=f"Where model files are kept (default {MODELS_DIR})")
    setup.add_argument("--url", help="Local runtime URL (default: EMBODIQ_MODEL_URL or the loopback default)")
    setup.add_argument("--check-only", action="store_true", help="Report what is missing; download nothing")
    tspulse_setup = commands.add_parser("setup-tspulse", help="Download the TSPulse health-score weights once "
                                        "(4 MB, pinned revision) and fit their healthy limits")
    tspulse_setup.add_argument("--models-dir", help="Where the TSPulse files are kept "
                               "(default: EMBODIQ_TSPULSE_DIR or data/models/tspulse-r1)")
    tspulse_setup.add_argument("--revision", choices=("main", "dualhead"), default="main",
                               help="main (the health score, default) or dualhead (the model card's similarity-search "
                                    "revision, 4.3 MB; fair setup #72)")
    chronos_setup = commands.add_parser("setup-chronos", help="Download the Chronos-Bolt tiny forecast weights once "
                                        "(35 MB, pinned revision; needs the chronos dependency group)")
    chronos_setup.add_argument("--models-dir", help="Where the Chronos files are kept "
                               "(default: EMBODIQ_CHRONOS_DIR or data/models/chronos-bolt-tiny; per size its own)")
    chronos_setup.add_argument("--size", choices=("tiny", "small", "base", "2"), default="tiny",
                               help="Chronos-Bolt size, or 2 for Chronos-2 (fair setup #72): tiny 35 MB, small 191 MB, "
                                    "base 821 MB, Chronos-2 478 MB")
    rehearse = commands.add_parser("rehearse", help="Demo rehearsal, network off (#60): checks every one-time setup "
                                   "piece, blocks outbound network at OS level (macOS sandbox-exec), plays the demo "
                                   "story (physics-demo on the physics cell, full-story on the legacy cell) with the "
                                   "real local models and writes a pass/fail checklist and a log")
    rehearse.add_argument("--simulator", choices=sorted(SIMULATORS), default=DEFAULT_SIMULATOR,
                          help=f"Which cell's demo story to rehearse (default {DEFAULT_SIMULATOR})")
    rehearse.add_argument("--out", help="Rehearsal directory (default data/rehearsals/<time>)")
    rehearse.add_argument("--run-seconds", type=positive, default=60.0, help="Playback seconds (default 60)")
    rehearse.add_argument("--language", choices=LANGUAGES, default="de",
                          help="Site language (default de); the other language is worded on request")
    rehearse.add_argument("--seed", type=int, help="Seed for the run (default: the scenario's)")
    rehearse.add_argument("--likely-causes-model",
                          help="Trained likely-causes model directory (default the selected cell's, as for demo)")
    rehearse.add_argument("--tspulse-dir", help="TSPulse files (default: EMBODIQ_TSPULSE_DIR or data/models/tspulse-r1)")
    rehearse.add_argument("--chronos-dir", help="Chronos files (default: EMBODIQ_CHRONOS_DIR or "
                          "data/models/chronos-bolt-tiny)")
    rehearse.add_argument("--check-only", action="store_true", help="Only check the setup pieces and the network "
                          "block method; start nothing")
    rehearse.add_argument("--no-sandbox", action="store_true", help="Use the weaker in-process network guard "
                          "instead of sandbox-exec")
    rehearse.add_argument("--inside", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if hasattr(args, "endpoint"):
        endpoint = urlparse(args.endpoint)
        try:
            port = endpoint.port
        except ValueError:
            parser.error("The endpoint port must be an integer between 1 and 65535")
        if (endpoint.scheme != "opc.tcp" or endpoint.hostname != "127.0.0.1"
                or not port or endpoint.username or endpoint.password):
            parser.error("This simulation-only experiment requires an opc.tcp://127.0.0.1:PORT/path endpoint")
    if hasattr(args, "broker"):
        from .robot import parse_broker
        try:
            parse_broker(args.broker)
        except ValueError as error:
            parser.error(str(error))
    if getattr(args, "scenario", None) == "held" and not args.primary_host:
        parser.error("robot scenario held needs --primary-host (the host whose absence makes it hold data)")
    if args.command in ("simulate", "demo"):
        args.settings = {name: getattr(args, name) for name in OVERHEAT_SETTINGS if getattr(args, name) is not None}
        scenario = args.scenario if args.command == "simulate" else args.conveyor_scenario
        if args.settings and scenario != "overheat":
            parser.error("--overload-multiple and --overload-start need "
                         + ("--scenario overheat" if args.command == "simulate" else "--conveyor-scenario overheat"))
        if scenario == "overheat":
            if args.seed is None:  # demo's --seed defaults to None (the packaging scenario's own seed)
                args.seed = 0
            try:
                check_settings("overheat", args.settings)
            except SettingsError as error:
                parser.error(str(error))
    if getattr(args, "ticks", None) is not None and args.ticks < 0:
        parser.error("--ticks must not be negative")
    if hasattr(args, "limit") and not 1 <= args.limit <= 1000:
        parser.error("--limit must be between 1 and 1000")
    if hasattr(args, "port") and not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if args.command in ("demo", "dashboard") and args.model:
        # The flag wins over EMBODIQ_MODEL for this process: every reader of `local_model.settings()` sees it.
        os.environ["EMBODIQ_MODEL"] = args.model
    logging.basicConfig(level=logging.WARNING)
    try:
        if args.command == "train-likely-causes":
            from .likely_causes import DEFAULT_INCIDENTS, PHYSICS_INCIDENTS, train
            physics = args.simulator != "legacy"
            incidents = args.incidents or (PHYSICS_INCIDENTS if physics else DEFAULT_INCIDENTS)
            if not (20 if physics else 100) <= incidents <= 100000:
                parser.error(f"--incidents must be between {20 if physics else 100} and 100000")
            train(incidents, args.seed, args.out or likely_causes_dir(args.simulator),
                  log=lambda message: print(message, flush=True), simulator=args.simulator)
            return
        if args.command == "train-warning-causes":
            from .warning_causes import DEFAULT_INCIDENTS, PHYSICS_INCIDENTS, train
            physics = args.simulator != "legacy"
            incidents = args.incidents or (PHYSICS_INCIDENTS if physics else DEFAULT_INCIDENTS)
            if not 20 <= incidents <= 100000:
                parser.error("--incidents must be between 20 and 100000")
            if args.trend_level is not None and not 0 <= args.trend_level <= 1:
                parser.error("--trend-level must be a chance from 0 to 1")
            train(incidents, args.seed, args.out, log=lambda message: print(message, flush=True),
                  simulator=args.simulator,
                  levels=None if args.trend_level is None else {"trend": args.trend_level})
            return
        if args.command == "calibrate-case-memory":
            if not 20 <= args.incidents <= 100000:
                parser.error("--incidents must be between 20 and 100000")
            from .packaging_demo import calibrate_case_memory
            calibrate_case_memory(args.incidents, args.out)
            return
        if args.command == "rehearse":
            from .rehearsal import main as rehearse_main
            raise SystemExit(rehearse_main(args))
        if args.command == "evaluate-seeds":
            from .multi_seed import DatasetMissing, main as evaluate_seeds
            if args.skip_simulator and not args.dataset:
                parser.error("--skip-simulator needs at least one --dataset")
            try:
                evaluate_seeds(args, lambda message: print(message, flush=True))
            except DatasetMissing as error:
                parser.exit(1, f"{error}\n")
            return
        if args.command == "calibrate-air-supply":
            from .air_bridge import run as calibrate_air_supply
            from .datasets import DatasetMissing
            try:
                raise SystemExit(calibrate_air_supply(args, lambda message: print(message, flush=True)))
            except DatasetMissing as error:
                parser.exit(1, f"{error}\n")
        if args.command == "setup-dataset":
            from .datasets import setup_dataset
            raise SystemExit(setup_dataset(args.name, args.dir))
        if args.command == "setup-tspulse":
            from .setup_model import setup_tspulse
            raise SystemExit(setup_tspulse(args.models_dir, revision=args.revision))
        if args.command == "setup-chronos":
            from .setup_model import setup_chronos
            raise SystemExit(setup_chronos(args.models_dir, size=args.size))
        if args.command == "setup-model":
            config = settings()
            raise SystemExit(setup_model(profile(args.model or config["model"]), args.models_dir,
                                         args.url or config["base_url"], args.check_only))
        if args.command == "demo":
            from .demo import demo
            if args.with_robot and args.live_investigation:
                parser.error("--with-robot does not use the investigator; run it without --live-investigation")
            overheat, story_errors = None, ()  # the chosen demo's typed errors, printed without a traceback
            if args.conveyor_scenario == "overheat":
                from .overheat_demo import MomentMissed
                story_errors = MomentMissed
                for flag, used in (("--packaging", args.packaging), ("--with-robot", args.with_robot),
                                   ("--live-investigation", args.live_investigation)):
                    if used:
                        parser.error(f"--conveyor-scenario overheat runs on its own; drop {flag}")
                overheat = {"seed": args.seed, "settings": args.settings}
            packaging = None
            if args.packaging:
                if args.with_robot:
                    parser.error("--packaging runs on its own; drop --with-robot")
                if not 1 <= args.run_seconds <= 3600:
                    parser.error("--run-seconds must be between 1 and 3600")
                from .fault_scenarios import ScenarioError, load_scenario
                from .simulators import default_scenario, plays
                scenario_name = args.fault_scenario or default_scenario(args.simulator)
                try:
                    chosen = load_scenario(scenario_name)
                except ScenarioError as error:
                    parser.error(str(error))
                if not plays(args.simulator, chosen):
                    other = next(name for name in sorted(SIMULATORS) if plays(name, chosen))
                    parser.error(f"Fault scenario {chosen['name']} is a {other} cell scenario; play it with "
                                 f"--simulator {other}, or pick a fault scenario of the {args.simulator} cell")
                from .likely_causes import check_confidence_level
                try:
                    check_confidence_level(args.confidence_level)
                except ValueError as error:
                    parser.error(str(error))
                from .early_warning import check_budget
                try:
                    check_budget(args.warning_budget)
                except ValueError as error:
                    parser.error(str(error))
                model = args.likely_causes_model or str(likely_causes_dir(args.simulator))
                packaging = {"scenario_name": scenario_name, "seed": args.seed, "run_seconds": args.run_seconds,
                             "likely_causes": {"model": model,
                                               "confidence_level": args.confidence_level},
                             "warning_budget": args.warning_budget,
                             # The local model words each fault episode's evidence pack (#54), through the
                             # automatic investigation flow; without it the template writes every explanation.
                             "live_explanation": args.live_investigation, "language": args.language,
                             "simulator": args.simulator}
            try:
                asyncio.run(demo(args.live_investigation, args.duration, args.with_robot, args.step_seconds,
                                 packaging, overheat))
            except story_errors as error:
                parser.exit(1, f"{error}\n")
        elif args.command == "simulate":
            asyncio.run(simulate(args.endpoint, args.period, args.scenario, args.seed, args.settings))
        elif args.command == "broker":
            from .broker import run
            raise SystemExit(run(args.port))
        elif args.command == "simulate-robot":
            from .robot import simulate as simulate_robot
            simulate_robot(args.broker, args.username, args.password, args.scenario, args.period, args.ticks,
                           args.group, args.edge_node, args.device, args.primary_host)
        elif args.command == "collect-mqtt":
            from .mqtt_recorder import record
            record(args.db, args.broker, args.source, args.username, args.password, args.seconds,
                   args.allow_publish, args.reorder_timeout, args.host_id)
        elif args.command == "collect":
            async def run():
                stop = asyncio.Event()
                timer = asyncio.get_running_loop().call_later(args.seconds, stop.set) if args.seconds else None
                try:
                    await collect(args.db, args.endpoint, args.source, stop)
                finally:
                    if timer:
                        timer.cancel()
            asyncio.run(run())
        elif args.command == "dashboard":
            config = None
            if args.workspace_config:
                from pathlib import Path
                config = json.loads(Path(args.workspace_config).read_text())
            serve(args.db, args.port, workflow_path=args.workflow_db, workspace_config=config, procedure_catalog=args.procedure_catalog,
                  language=args.language)
        else:
            table = "observations" if args.command == "recent" else "collection_diagnostics"
            print(json.dumps(read_rows(args.db, table, args.limit), indent=2))
    except KeyboardInterrupt:
        pass
    except (sqlite3.Error, ValueError, OSError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
