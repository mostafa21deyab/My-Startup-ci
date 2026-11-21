"""Opt-in real local model check of follow-up answers (#56): ask each saved evidence pack's fixed question set
(`follow_up.questions`: 7 answerable, 3 off-pack) to each local model and to the retrieval baseline, and grade
both the same way (`follow_up.grade`).

Packs come from workflow stores of earlier runs (for example `demo --packaging`, retained data). Only the loopback
local runtime is called (ADR 0005). Real inference running is not evidence of quality: read the grades, the
fallback reasons and where the baseline wins. Simulated packs only; this says nothing about a real factory.

    uv run python scripts/follow-up-bench.py --workflow DIR/workflow.sqlite [--workflow ...] \
        --model gemma-4-e4b --model qwen3-4b-instruct-2507 --out results.json
"""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from embodiq.follow_up import graded, questions, tally  # noqa: E402
from embodiq.local_model import DEFAULT_URL, MODELS, LocalModel, LocalModelError  # noqa: E402


def packs(paths):
    found = []
    for path in paths:
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as db:
            found += [json.loads(row[0]) for row in db.execute("SELECT payload FROM evidence_packs ORDER BY rowid")]
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workflow", action="append", required=True, help="A workflow.sqlite holding evidence packs")
    parser.add_argument("--model", action="append", choices=sorted(MODELS), help="Local model profile (repeatable)")
    parser.add_argument("--url", default=DEFAULT_URL, help="Loopback local runtime URL")
    parser.add_argument("--timeout", type=float, default=120, help="Seconds per request (default 120)")
    parser.add_argument("--out", help="Write every row, record and summary to this JSON file")
    args = parser.parse_args()
    chosen, results = packs(args.workflow), {}
    print(f"{len(chosen)} evidence packs from {len(args.workflow)} workflow store(s)", flush=True)
    for model_id in args.model or ["gemma-4-e4b"]:
        model = LocalModel(args.url, model_id)
        state = model.status()
        if state["model"] != "ready":
            print(f"{model_id}: not served at {args.url} ({state['error'] or 'model missing'}); skipped", flush=True)
            continue
        try:
            print(f"{model.title}: loaded in {model.load():.1f} s", flush=True)
        except LocalModelError as error:
            print(f"{model_id}: did not load: {error}; skipped", flush=True)
            continue
        rows, records = [], []
        for pack in chosen:
            for item in questions(pack):
                row, record = graded(pack, item, model, timeout=args.timeout)
                rows.append(row)
                records.append(record | {"pack_id": pack["id"], "question_id": item["id"]})
                reason = (record["shown"]["fallback"] or {}).get("reason") or ""
                print(f"  {pack['id']} {item['id']:<16} {row['shown']:<9} {row['status']:<15} "
                      f"model {'ok' if row['model_alone'] else '--'} baseline {'ok' if row['baseline'] else '--'} "
                      f"{row['seconds']:>5} s {reason[:140]}", flush=True)
            # Saved after every pack: a long run stopped early keeps what it measured (summary says how many).
            results[model_id] = {"title": model.title, "summary": tally(rows), "rows": rows, "records": records}
            if args.out:
                Path(args.out).write_text(json.dumps(results, indent=1, ensure_ascii=False))
        print(f"{model.title}: {json.dumps(tally(rows))}", flush=True)


if __name__ == "__main__":
    main()
