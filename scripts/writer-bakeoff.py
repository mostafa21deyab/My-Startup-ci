"""Opt-in writer bake-off on the real local runtime (#59): each local model on the same saved evidence packs, in
each language, the incident explanation and the follow-up answers, beside the template and the retrieval baseline.
Records fallback rate and reasons, the score against the baseline, latency, the load time from unloaded, and the
memory the runtime reports. Several runs per pack show the spread; the model order flips every run.

Only the loopback runtime is called (ADR 0005). Unloading a model and reading its memory use Ollama's own API
(/api/generate keep_alive 0, /api/ps); on another runtime those numbers are left out. Rule checks and timings on
simulated packs only: not a fluency rating (see `--sheet`), and nothing about a real factory.

    uv run python scripts/writer-bakeoff.py --workflow DIR/workflow.sqlite [--workflow ...] --runs 2 \
        --out bakeoff.json
    uv run python scripts/writer-bakeoff.py --workflow ... --report bakeoff.json            # print the tables
    uv run python scripts/writer-bakeoff.py --workflow ... --sheet bakeoff.json --sheet-out sheet.html \
        --key-out key.json                                                                 # blind rating sheet
"""
import argparse
from contextlib import closing
import json
from pathlib import Path
import platform
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from embodiq import bakeoff  # noqa: E402
from embodiq.language import LANGUAGES  # noqa: E402
from embodiq.local_model import DEFAULT_URL, MODELS, LocalModel, LocalModelError  # noqa: E402


def packs(paths):
    found = []
    for path in paths:
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as db:
            found += [json.loads(row[0]) for row in db.execute("SELECT payload FROM evidence_packs ORDER BY rowid")]
    return found


class Runtime:
    """Ollama's native API on the same loopback runtime (unload, memory); None-returning on other runtimes."""

    def __init__(self, url):
        self.native = LocalModel(url.removesuffix("/v1"), next(iter(MODELS)))

    def get(self, path):
        try:
            return self.native.request("GET", path, None, 5)
        except LocalModelError:
            return None

    def loaded(self):
        found = self.get("/api/ps")
        return None if found is None else [
            {"name": m.get("name"), "size": m.get("size"), "size_vram": m.get("size_vram"),
             "context_length": m.get("context_length")} for m in found.get("models", [])]

    def unload_all(self):
        for model in self.loaded() or []:
            try:
                self.native.request("POST", "/api/generate", {"model": model["name"], "keep_alive": 0}, 30)
            except LocalModelError:
                return False
        for _ in range(60):
            if not self.loaded():
                return True
            time.sleep(0.5)
        return False


def run(args):
    chosen = packs(args.workflow)
    runtime = Runtime(args.url)
    say = lambda line: print(line, flush=True)  # noqa: E731
    results = {"meta": {"packs": len(chosen), "pack_ids": [p["id"] for p in chosen], "workflows": args.workflow,
                        "languages": args.language or list(LANGUAGES), "runs": args.runs,
                        "machine": platform.platform(), "runtime_version": (runtime.get("/api/version") or {}).get(
                            "version"), "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                        "load_average_start": bakeoff.load_average()},
               "baselines": {"template": {lang: bakeoff.template_baseline(chosen, lang)
                                          for lang in args.language or LANGUAGES}},
               "models": {}}
    say(f"{len(chosen)} evidence packs; template baseline {json.dumps(results['baselines'])}")
    model_ids = args.model or ["gemma-4-e4b", "qwen3-4b-instruct-2507"]

    def save():
        if args.out:
            Path(args.out).write_text(bakeoff.dumps(results))
    for number in range(args.runs):
        order = model_ids if number % 2 == 0 else model_ids[::-1]
        for model_id in order:
            model = LocalModel(args.url, model_id)
            if model.status()["model"] != "ready":
                say(f"{model_id}: not served at {args.url}; skipped")
                continue
            entry = results["models"].setdefault(model_id, {"title": model.title, "loads": [], "runs": []})
            unloaded = runtime.unload_all()
            try:
                seconds = model.load()
            except LocalModelError as error:
                say(f"{model_id}: did not load: {error}; skipped")
                continue
            memory = runtime.loaded()
            entry["loads"].append({"seconds": round(seconds, 1), "from_unloaded": unloaded, "memory": memory,
                                   "load_average": bakeoff.load_average()})
            say(f"{model.title} run {number + 1}: loaded in {seconds:.1f} s (from unloaded: {unloaded}); "
                f"runtime reports {memory}")
            this = {"explanations": {}, "follow_ups": None}
            entry["runs"].append(this)
            languages = args.language or list(LANGUAGES)
            for language in (languages if number % 2 == 0 else languages[::-1]):
                this["explanations"][language] = bakeoff.explanations(chosen, model, language,
                                                                      timeout=args.timeout, out=say)
                found = bakeoff.explanation_summary([this["explanations"][language]["rows"]])
                say(f"{model.title} [{language}] {json.dumps(found)}")
                save()
            if number < args.follow_up_runs:
                this["follow_ups"] = bakeoff.follow_ups(chosen, model, timeout=args.timeout, out=say)
                say(f"{model.title} follow-ups {json.dumps(bakeoff.follow_up_summary(this['follow_ups']['rows']))}")
                save()
    results["meta"]["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    save()


def report(results):
    out = {"baselines": results["baselines"], "models": {}}
    for model_id, entry in results["models"].items():
        langs = sorted({lang for r in entry["runs"] for lang in r["explanations"]})
        out["models"][model_id] = {
            "title": entry["title"], "loads": [load["seconds"] for load in entry["loads"]],
            "memory": [m for load in entry["loads"] for m in load["memory"] or []][:1],
            "explanations": {lang: bakeoff.explanation_summary([r["explanations"][lang]["rows"] for r in entry["runs"]
                                                                if lang in r["explanations"]]) for lang in langs},
            "follow_ups": bakeoff.follow_up_summary([row for r in entry["runs"] if r["follow_ups"]
                                                     for row in r["follow_ups"]["rows"]])}
    print(bakeoff.dumps(out))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workflow", action="append", required=True, help="A workflow.sqlite holding evidence packs")
    parser.add_argument("--model", action="append", choices=sorted(MODELS), help="Local model profile (repeatable)")
    parser.add_argument("--language", action="append", choices=LANGUAGES, help="Explanation language (repeatable)")
    parser.add_argument("--runs", type=int, default=1, help="Runs per pack (default 1)")
    parser.add_argument("--follow-up-runs", type=int, default=1, help="Runs that also ask the follow-ups")
    parser.add_argument("--url", default=DEFAULT_URL, help="Loopback local runtime URL")
    parser.add_argument("--timeout", type=float, default=180, help="Seconds per request (default 180)")
    parser.add_argument("--out", help="Write every row, record and summary to this JSON file")
    parser.add_argument("--report", help="Print the summary tables of a results file and exit")
    parser.add_argument("--sheet", help="Build a blind rating sheet from a results file and exit")
    parser.add_argument("--sheet-out", help="Where to write the rating sheet HTML")
    parser.add_argument("--key-out", help="Where to write the sheet's key (which option is which writer)")
    args = parser.parse_args()
    if args.report:
        return report(json.loads(Path(args.report).read_text()))
    if args.sheet:
        items, key = bakeoff.rating_sheet(json.loads(Path(args.sheet).read_text()), packs(args.workflow))
        Path(args.sheet_out).write_text(bakeoff.sheet_html(items))
        Path(args.key_out).write_text(bakeoff.dumps(key))
        return print(f"{len(items)} items -> {args.sheet_out}; key -> {args.key_out}")
    run(args)


if __name__ == "__main__":
    main()
