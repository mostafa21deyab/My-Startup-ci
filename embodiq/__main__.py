import argparse
import asyncio
import json
import logging
import sqlite3
from urllib.parse import urlparse

from .collector import collect
from .dashboard import serve
from .simulator import ENDPOINT, SCENARIOS, simulate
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
    sim.add_argument("--scenario", choices=SCENARIOS, default="fault")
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
    walkthrough = commands.add_parser("demo", help="One owned fictional simulator/collector/workspace walkthrough (keyless by default)")
    walkthrough.add_argument("--live-investigation", action="store_true", help="Explicit opt-in to the privately configured real provider, with one automatic attempt")
    walkthrough.add_argument("--duration", type=positive, help="Stop this owned demo after this many seconds (default: Ctrl-C)")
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
    if hasattr(args, "limit") and not 1 <= args.limit <= 1000:
        parser.error("--limit must be between 1 and 1000")
    if hasattr(args, "port") and not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    logging.basicConfig(level=logging.WARNING)
    try:
        if args.command == "demo":
            from .demo import demo
            asyncio.run(demo(args.live_investigation, args.duration))
        elif args.command == "simulate":
            asyncio.run(simulate(args.endpoint, args.period, args.scenario))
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
            serve(args.db, args.port, workflow_path=args.workflow_db, workspace_config=config, procedure_catalog=args.procedure_catalog)
        else:
            table = "observations" if args.command == "recent" else "collection_diagnostics"
            print(json.dumps(read_rows(args.db, table, args.limit), indent=2))
    except KeyboardInterrupt:
        pass
    except (sqlite3.Error, ValueError, OSError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
