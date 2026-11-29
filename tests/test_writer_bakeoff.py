"""The writer bake-off (#59) measured offline: two fake local models at the model seam on the same evidence pack,
scored beside the template and the retrieval baseline, and a blind rating sheet that hides which writer is which."""
import json

from embodiq import bakeoff
from test_follow_up import grounded
from test_model_explanation import Fake, air_leak, model_dir, tampered, invented_number, worded  # noqa: F401


class Named(Fake):
    """A fake local model with its own name: it words explanations with `answer`, follow-ups like test_follow_up's."""

    def __init__(self, served_name, title, answer=worded):
        super().__init__(answer)
        self.served_name, self.title = served_name, title

    def chat(self, messages, *, timeout, tools=None, schema=None, max_tokens=2400):
        if schema["name"] == "follow_up_answer":
            view = json.loads(messages[-1]["content"])
            return {"content": json.dumps(grounded(view["question"], view)), "tool_calls": [], "finish_reason": "stop"}
        return super().chat(messages, timeout=timeout, tools=tools, schema=schema, max_tokens=max_tokens)


def results(pack, good, bad, runs=2):
    out = {"models": {}}
    for model in (good, bad):
        out["models"][model.served_name] = {"title": model.title, "runs": [
            {"explanations": {"en": bakeoff.explanations([pack], model, "en", timeout=5)},
             "follow_ups": bakeoff.follow_ups([pack], model, timeout=5)} for _ in range(runs)]}
    return out


def test_the_bake_off_reads_no_truth_scenario_or_scorecard():
    """No leakage (owner rule 2): the models see only `writer.prompt` / `follow_up.prompt` (each tested to hold the
    pack alone); the bake-off itself imports nothing that knows the injected faults."""
    import ast
    from pathlib import Path
    tree = ast.parse(Path(bakeoff.__file__).read_text())
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) for alias in node.names}
    imported |= {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert not imported & {"truth", "fault_scenarios", "scorecard", "packaging", "store", "workflow"}


def test_latency_is_median_p90_and_max():
    assert bakeoff.latency([10, 2, 7, 4, 30, 5, 6, 8, 9, 3]) == {"n": 10, "median": 6.5, "p90": 10, "max": 30}
    assert bakeoff.latency([]) == {"n": 0, "median": None, "p90": None, "max": None}


def test_each_model_is_scored_beside_the_template_on_the_same_pack_with_its_fallback_reasons(air_leak):
    good, bad = Named("good", "Good model"), Named("bad", "Bad model", tampered(invented_number))
    found = results(air_leak, good, bad)
    summary = {m: bakeoff.explanation_summary([r["explanations"]["en"]["rows"] for r in entry["runs"]])
               for m, entry in found["models"].items()}
    assert summary["good"]["model_written"] == {"runs": [1, 1], "min": 1, "max": 1}
    assert summary["good"]["fallback_rate"] == 0 and summary["good"]["tied"]["runs"] == [1, 1]
    assert summary["bad"]["fallback_rate"] == 1 and summary["bad"]["fallback_reasons"] == {"numbers_units_ids": 2}
    assert summary["bad"]["template_higher"]["runs"] == [1, 1]
    assert summary["bad"]["same_path_every_run"] == 1 and summary["bad"]["latency"]["n"] == 2
    assert bakeoff.template_baseline([air_leak], "en") == {"packs": 1, "passes_check": 1, "full_score": 1}
    follow = bakeoff.follow_up_summary(found["models"]["good"]["runs"][0]["follow_ups"]["rows"])
    assert follow["questions"] == 10 and set(follow) >= {"model_alone", "baseline", "latency"}


def test_the_rating_sheet_hides_which_writer_wrote_each_option(air_leak):
    good, bad = Named("gemma-4-e4b-it-q4_0", "Gemma 4 E4B"), Named("qwen3-4b", "Qwen3-4B", tampered(invented_number))
    found = results(air_leak, good, bad, runs=1)
    items, key = bakeoff.rating_sheet(found, [air_leak], explanations_per_language=1, follow_up_items=2)
    page = bakeoff.sheet_html(items)
    assert [i["kind"] for i in items] == ["explanation", "follow-up", "follow-up"]
    for item, answer in zip(items, key):
        assert [o["label"] for o in item["options"]] == ["A", "B", "C"]
        writers = sorted(o["writer"] for o in answer["options"].values())
        baseline = "template" if item["kind"] == "explanation" else "retrieval"
        assert writers == sorted([baseline, "gemma-4-e4b-it-q4_0", "qwen3-4b"])
    # No identity anywhere in the page or the items: not the model names, titles, or the template label.
    for hidden in ("gemma", "Gemma", "qwen", "Qwen", "Fake local model", '"writer"', "data-writer", "Worded by",
                   "Written by a fixed template"):
        assert hidden not in page and hidden not in json.dumps(items)
    # The rejected model text is still rated (as checked), and the key says it failed the check.
    explanation = key[0]["options"]
    assert {v["writer"]: v["check_passed"] for v in explanation.values()} == {
        "template": True, "gemma-4-e4b-it-q4_0": True, "qwen3-4b": False}
    assert "2345" in page  # the bad model's invented number is visible to the rater: it is its real text
