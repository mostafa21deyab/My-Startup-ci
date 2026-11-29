"""Opt-in real local model check of the writer (#54, #55): word saved evidence packs with each local model, in each
language, and score the model's text against the template in the same language (the yardstick) with the same
checks, on the same packs. Reusable for the model bake-off (#59).

Packs come from workflow stores of earlier runs (for example `demo --packaging`, retained data): incident episodes'
and warning episodes' packs (#75) alike, each row and the summary saying which (`episode`). Only the loopback
local runtime is called (ADR 0005). Real inference running is not evidence of quality: read the scores and the
fallback reasons. The checks are rule checks (numbers, IDs, citations, SOP steps); no human has rated the text, so
a score says nothing about fluency. Simulated packs only; this says nothing about a real factory.

    uv run python scripts/writer-bench.py --workflow DIR/workflow.sqlite [--workflow ...] \
        --model gemma-4-e4b --model qwen3-4b-instruct-2507 --language en --language de --out results.json

Output: {model_id: {"title", "languages": {language: {"summary", "rows", "records"}}}}.
"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from embodiq.language import LANGUAGES  # noqa: E402
from embodiq.inferences import packs_beside  # noqa: E402
from embodiq.local_model import DEFAULT_URL, MODELS, LocalModel, LocalModelError  # noqa: E402
from embodiq.writer import comparison, summary, write  # noqa: E402


def packs(paths):
    """The evidence packs of each workflow file, kept in the inference store beside it (owner decision J9)."""
    return [pack for path in paths for pack in packs_beside(path)]


def bench(model, chosen, language, timeout, out=print):
    """Word every pack with `model` in `language`: {summary, rows, records}."""
    rows, records = [], []
    for pack in chosen:
        record = write(pack, model, timeout=timeout, language=language)
        row = comparison(pack, record)
        rows.append(row)
        records.append(record)
        reason = (record["explanation"].get("fallback") or {}).get("reason") or ""
        out(f"  {language} {pack['id']} {row['episode']:<8} {pack['machine']:<16} {row['writer']:<8} "
            f"model {row['model_score'] or '–':>5} "
            f"template {row['template_score']} {row['seconds']:>5} s {reason[:160]}")
    return {"summary": summary(rows), "rows": rows, "records": records}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workflow", action="append", required=True, help="A workflow.sqlite; its evidence packs are read from the inferences.sqlite beside it")
    parser.add_argument("--model", action="append", choices=sorted(MODELS), help="Local model profile (repeatable)")
    parser.add_argument("--language", action="append", choices=LANGUAGES,
                        help="Explanation language (repeatable; default: every language)")
    parser.add_argument("--url", default=DEFAULT_URL, help="Loopback local runtime URL")
    parser.add_argument("--timeout", type=float, default=180, help="Seconds per request (default 180)")
    parser.add_argument("--out", help="Write every row, record and summary to this JSON file")
    args = parser.parse_args()
    chosen, results = packs(args.workflow), {}
    print(f"{len(chosen)} evidence packs from {len(args.workflow)} workflow store(s)", flush=True)

    def say(line):
        print(line, flush=True)
    for model_id in args.model or ["gemma-4-e4b"]:
        model = LocalModel(args.url, model_id)
        state = model.status()
        if state["model"] != "ready":
            say(f"{model_id}: not served at {args.url} ({state['error'] or 'model missing'}); skipped")
            continue
        try:
            say(f"{model.title}: loaded in {model.load():.1f} s")
        except LocalModelError as error:
            say(f"{model_id}: did not load: {error}; skipped")
            continue
        results[model_id] = {"title": model.title, "languages": {}}
        for language in args.language or LANGUAGES:
            results[model_id]["languages"][language] = found = bench(model, chosen, language, args.timeout, say)
            say(f"{model.title} [{language}]: {json.dumps(found['summary'])}")
            if args.out:  # after each language, so a long run keeps what it has
                Path(args.out).write_text(json.dumps(results, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
