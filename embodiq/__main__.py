import argparse
import asyncio
import json
import logging
import sqlite3
from urllib.parse import urlparse

from .collector import collect
from .simulator import ENDPOINT, simulate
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
    collector = commands.add_parser("collect")
    collector.add_argument("--endpoint", default=ENDPOINT)
    collector.add_argument("--source", default="conveyor-sim")
    collector.add_argument("--seconds", type=positive)
    for name in ("collect", "recent", "diagnostics"):
        command = collector if name == "collect" else commands.add_parser(name)
        command.add_argument("--db", default="data/observations.sqlite")
        if name != "collect":
            command.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    if hasattr(args, "endpoint"):
        endpoint = urlparse(args.endpoint)
        if (endpoint.scheme != "opc.tcp" or endpoint.hostname != "127.0.0.1"
                or not endpoint.port or endpoint.username or endpoint.password):
            parser.error("This simulation-only experiment requires an opc.tcp://127.0.0.1:PORT/path endpoint")
    if hasattr(args, "limit") and not 1 <= args.limit <= 1000:
        parser.error("--limit must be between 1 and 1000")
    logging.basicConfig(level=logging.WARNING)
    try:
        if args.command == "simulate":
            asyncio.run(simulate(args.endpoint, args.period))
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
        else:
            table = "observations" if args.command == "recent" else "collection_diagnostics"
            print(json.dumps(read_rows(args.db, table, args.limit), indent=2))
    except KeyboardInterrupt:
        pass
    except (sqlite3.Error, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
