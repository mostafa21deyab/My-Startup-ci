"""Writer bake-off (#59): two local models on the same evidence packs, both languages, the incident explanation and
the follow-up answers, each beside its simple baseline (the fixed template, the retrieval baseline) on the same
packs and questions.

Pure measurement and reporting: it calls only the model seam (`chat`, like `writer` and `follow_up`) and imports no
truth store, scenario or scorecard. The runtime-specific parts (unloading a model, reading its memory) are in
`scripts/writer-bakeoff.py`.

What is measured is rule checks and timings on simulated packs. No human rated the text; `rating_sheet` builds a
blind side-by-side sheet for that (model identity hidden, the template a third anonymous option).
"""
import html
import json
import os
import random
import statistics

from . import follow_up, writer
from .explanation import score, template


def latency(values):
    """Median, 90th percentile (nearest rank) and maximum of request times in seconds."""
    values = sorted(v for v in values if v is not None)
    if not values:
        return {"n": 0, "median": None, "p90": None, "max": None}
    rank = max(0, -(-9 * len(values) // 10) - 1)
    return {"n": len(values), "median": round(statistics.median(values), 1), "p90": round(values[rank], 1),
            "max": round(values[-1], 1)}


def load_average():
    try:
        return round(os.getloadavg()[0], 1)
    except OSError:
        return None


def explanations(packs, model, language, *, timeout, out=None):
    """Word every pack once in `language`: {rows, records}. A row is `writer.comparison` plus the machine's load
    average when the request ended (timings taken under load are not comparable)."""
    rows, records = [], []
    for pack in packs:
        record = writer.write(pack, model, timeout=timeout, language=language)
        row = writer.comparison(pack, record) | {"load": load_average()}
        rows.append(row)
        records.append(record)
        if out:
            reason = (record["explanation"].get("fallback") or {}).get("reason") or ""
            out(f"  {language} {pack['id']} {row['writer']:<8} model {row['model_score'] or '-':>5} template "
                f"{row['template_score']} {row['seconds']:>5} s load {row['load']} {reason[:140]}")
    return {"rows": rows, "records": records}


def follow_ups(packs, model, *, timeout, out=None):
    """Every pack's fixed question set (`follow_up.questions`) to the model and the retrieval baseline: {rows,
    records}. English only: follow-up answers have no German path yet (#56)."""
    rows, records = [], []
    for pack in packs:
        for item in follow_up.questions(pack):
            row, record = follow_up.graded(pack, item, model, timeout=timeout)
            rows.append(row | {"load": load_average()})
            records.append(record | {"pack_id": pack["id"], "question_id": item["id"]})
            if out:
                out(f"  {pack['id']} {item['id']:<16} {row['shown']:<9} model "
                    f"{'ok' if row['model_alone'] else '--'} baseline {'ok' if row['baseline'] else '--'} "
                    f"{row['seconds']:>5} s")
    return {"rows": rows, "records": records}


def template_baseline(packs, language):
    """The template on the same packs: how many pass the writer's check, and its #53 score."""
    scores = [score(template(pack, language), pack, language) for pack in packs]
    return {"packs": len(packs), "passes_check": sum(writer.check(template(p, language), p, language)["passes"]
                                                     for p in packs),
            "full_score": sum(s["passed"] == s["total"] for s in scores)}


def _spread(values):
    return {"runs": values, "min": min(values), "max": max(values)} if values else None


def explanation_summary(runs):
    """One model, one language, over runs (each a list of rows on the same packs): fallback rate and reasons, the
    score against the template, latency over every request, and whether each pack got the same path every run."""
    if not runs:
        return None
    packs = len(runs[0])
    per_run = [writer.summary(rows) for rows in runs]
    reasons = {}
    for found in per_run:
        for check, count in found["fallback_reasons"].items():
            reasons[check] = reasons.get(check, 0) + count
    paths = {}
    for rows in runs:
        for row in rows:
            paths.setdefault(row["pack_id"], set()).add(row["writer"])
    loads = [row["load"] for rows in runs for row in rows if row.get("load") is not None]
    return {"packs": packs, "runs": len(runs),
            "model_written": _spread([s["model_written"] for s in per_run]),
            "fallbacks": _spread([s["fallbacks"] for s in per_run]),
            "model_failed": _spread([s["model_failed"] for s in per_run]),
            "fallback_rate": round(sum(s["fallbacks"] + s["model_failed"] for s in per_run) / (packs * len(runs)), 3),
            "fallback_reasons": dict(sorted(reasons.items(), key=lambda item: (-item[1], item[0]))),
            "template_higher": _spread([s["template_scored_higher"] for s in per_run]),
            "tied": _spread([s["tied"] for s in per_run]),
            "model_higher": _spread([s["model_scored_higher"] for s in per_run]),
            "same_path_every_run": sum(len(found) == 1 for found in paths.values()),
            "latency": latency([row["seconds"] for rows in runs for row in rows]),
            "load_average": latency(loads)}


def follow_up_summary(rows):
    if not rows:
        return None
    return follow_up.tally(rows) | {"latency": latency([r["seconds"] for r in rows])}


# ---- Blind rating sheet -------------------------------------------------------------------------------------------

def _explanation_text(explanation):
    """An explanation as plain blocks for a rater: heading, lines with their citations, the SOP steps."""
    blocks = []
    for section in explanation["sections"]:
        lines = [f"{line['text']} [{', '.join(f'#{i}' for i in line['evidence'])}]" for line in section["lines"]]
        steps = [("⚠ " if step.get("safety") else "") + step["instruction"] for step in section.get("steps", [])]
        blocks.append({"heading": section["heading"], "lines": lines, "steps": steps})
    return blocks


def _answer_text(shown):
    if shown["status"] == "not_in_evidence":
        return [{"heading": "", "lines": [shown["refusal"]], "steps": []}]
    return [{"heading": "", "lines": [f"{line['text']} [{', '.join(f'#{i}' for i in line['evidence'])}]"
                                      for line in shown["lines"]],
             "steps": [("⚠ " if s.get("safety") else "") + s["instruction"] for s in shown["steps"]]}]


def rating_sheet(results, packs, *, seed=59, explanations_per_language=6, follow_up_items=10):
    """Pick items for a blind human rating, from the first run of each model: per item the same pack (and question),
    each model's own text (as checked, shown or not) and the baseline (template / retrieval), in a random order
    per item, labelled A, B, C. Returns (items, key); the key alone says which letter is which writer and whether
    the check passed. Items where a model gave no text at all are skipped (an empty option would reveal it)."""
    rng = random.Random(seed)
    by_id = {pack["id"]: pack for pack in packs}
    models = list(results["models"])
    items, key = [], []

    def add(kind, language, pack_id, question, options):
        rng.shuffle(options)
        number = len(items) + 1
        items.append({"item": number, "kind": kind, "language": language, "pack_id": pack_id, "question": question,
                      "options": [{"label": "ABC"[i], "blocks": o["blocks"]} for i, o in enumerate(options)]})
        key.append({"item": number, "options": {"ABC"[i]: {"writer": o["writer"], "check_passed": o["passed"]}
                                                for i, o in enumerate(options)}})
    languages = sorted({lang for m in models for lang in results["models"][m]["runs"][0]["explanations"]})
    for language in languages:
        records = {m: {r["pack_id"]: r for r in results["models"][m]["runs"][0]["explanations"][language]["records"]}
                   for m in models}
        candidates = [pid for pid in by_id if all((records[m].get(pid) or {}).get("model_explanation")
                                                  for m in models)]
        for pack_id in sorted(rng.sample(candidates, min(explanations_per_language, len(candidates)))):
            pack = by_id[pack_id]
            options = [{"writer": "template", "passed": True, "blocks": _explanation_text(template(pack, language))}]
            for m in models:
                record = records[m][pack_id]
                options.append({"writer": m, "passed": record["check"]["passes"],
                                "blocks": _explanation_text(record["model_explanation"])})
            add("explanation", language, pack_id, None, options)
    asked = {m: {(r["pack_id"], r["question_id"]): r for r in (results["models"][m]["runs"][0].get("follow_ups") or
                                                              {}).get("records", [])} for m in models}
    pairs = [k for k in asked[models[0]] if all((asked[m].get(k) or {}).get("model_answer") for m in models)]
    for pack_id, question_id in sorted(rng.sample(pairs, min(follow_up_items, len(pairs)))):
        first = asked[models[0]][(pack_id, question_id)]
        options = [{"writer": "retrieval", "passed": True, "blocks": _answer_text(first["baseline_answer"])}]
        for m in models:
            record = asked[m][(pack_id, question_id)]
            options.append({"writer": m, "passed": record["check"]["passes"],
                            "blocks": _answer_text(record["model_answer"])})
        add("follow-up", "en", pack_id, first["shown"]["question"], options)
    return items, key


SHEET_STYLE = """
:root{--bg:#fbfaf7;--fg:#1d1d1b;--muted:#5f5e59;--line:#d9d6cc;--card:#fff;--accent:#2f5d8a}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#181816;--fg:#ecebe6;--muted:#a8a69e;
--line:#3a3934;--card:#22221f;--accent:#8db7e0}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif}
main{max-width:1280px;margin:0 auto;padding:24px 16px}h1{font-size:22px;margin:0 0 8px}
.muted{color:var(--muted)}.item{border-top:1px solid var(--line);padding:20px 0}
.options{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(300px,1fr))}
.option{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px}
.option h3{margin:0 0 6px;font-size:16px}.option h4{margin:10px 0 2px;font-size:13px;color:var(--muted)}
.option ul,.option ol{margin:0;padding-left:18px}.rate{margin-top:10px;display:grid;gap:6px}
.scale{display:flex;flex-wrap:wrap;gap:4px 14px}label{display:flex;gap:6px;align-items:center;min-height:44px;min-width:44px}select,button,textarea{font:inherit}
textarea{width:100%;min-height:44px}button{min-height:44px;padding:0 16px}pre{white-space:pre-wrap}
"""

SHEET_SCRIPT = """
const KEY='embodiq-rating-sheet-59';
const form=document.getElementById('ratings');
function collect(){const out={};for(const el of form.elements){if(!el.name)continue;
 if(el.type==='radio'){if(el.checked)out[el.name]=el.value}else if(el.value)out[el.name]=el.value}return out}
function save(){try{localStorage.setItem(KEY,JSON.stringify(collect()))}catch(e){}}
try{const saved=JSON.parse(localStorage.getItem(KEY)||'{}');for(const el of form.elements){if(!(el.name in saved))continue;
 if(el.type==='radio')el.checked=el.value===saved[el.name];else el.value=saved[el.name]}}catch(e){}
form.addEventListener('input',save);
document.getElementById('export').addEventListener('click',()=>{
 document.getElementById('out').textContent=JSON.stringify(collect(),null,1)});
"""


def sheet_html(items, title="Blind rating sheet: incident explanations and follow-up answers"):
    """A self-contained page a person fills in: per item, three anonymous options side by side, each rated for
    clarity and natural language (1-5), plus a preferred option and a note. Ratings stay in this browser; "Show my
    ratings" prints them as JSON to send back. No writer identity is in the page."""
    e = html.escape

    def blocks(option):
        out = []
        for block in option["blocks"]:
            if block["heading"]:
                out.append(f"<h4>{e(block['heading'])}</h4>")
            if block["lines"]:
                out.append("<ul>" + "".join(f"<li>{e(line)}</li>" for line in block["lines"]) + "</ul>")
            if block["steps"]:
                out.append("<ol>" + "".join(f"<li>{e(step)}</li>" for step in block["steps"]) + "</ol>")
        return "".join(out)

    def scale(name):
        return "".join(f'<label><input type="radio" name="{e(name)}" value="{n}">{n}</label>' for n in range(1, 6))
    parts = []
    for item in items:
        n = item["item"]
        what = (f"Follow-up question: “{e(item['question'])}”" if item["kind"] == "follow-up"
                else "Incident explanation")
        natural = "German" if item["language"] == "de" else "English"
        options = "".join(
            f'<div class="option" lang="{e(item["language"])}"><h3>Option {o["label"]}</h3>{blocks(o)}'
            '<div class="rate"><div>Clear to a maintenance technician (1 poor – 5 very clear)</div>'
            f'<div class="scale">{scale(str(n) + "-" + o["label"] + "-clear")}</div>'
            f'<div>Natural {natural} (1 – 5)</div>'
            f'<div class="scale">{scale(str(n) + "-" + o["label"] + "-natural")}</div></div></div>'
            for o in item["options"])
        prefer = "".join(f'<label><input type="radio" name="{n}-prefer" value="{o["label"]}">{o["label"]}</label>'
                         for o in item["options"])
        parts.append(f'<section class="item"><h2>Item {n} · {what} · {item["language"].upper()} · pack '
                     f'{e(item["pack_id"])}</h2><div class="options">{options}</div><div class="rate">'
                     f'<div>Which would you rather show the team?</div><div class="scale">{prefer}</div>'
                     f'<textarea name="{n}-note" placeholder="Note (optional)"></textarea></div></section>')
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>Writer rating sheet</title>'
            f'<style>{SHEET_STYLE}</style></head><body><main><h1>{e(title)}</h1>'
            '<p class="muted">Each item shows the same evidence pack worded three ways, in a random order. The writer '
            'of each option is hidden: one is a fixed template (or, for follow-ups, the evidence pack\'s own lines), '
            'the others are local language models. Code already checked numbers, units, IDs, citations and steps '
            'against the evidence; rate only how clear and natural the text reads. Citations like [#14] point to '
            'evidence records. ⚠ marks a safety step (always the SOP\'s approved wording). Simulated incidents only.'
            '</p><form id="ratings">' + "".join(parts) +
            '<section class="item"><button type="button" id="export">Show my ratings</button>'
            '<p class="muted">Copy the JSON below and send it back. Ratings are kept in this browser only.</p>'
            '<pre id="out"></pre></section></form></main>'
            f'<script>{SHEET_SCRIPT}</script></body></html>')


def dumps(value):
    return json.dumps(value, indent=1, ensure_ascii=False)
