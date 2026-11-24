"""One report for both tracks, and the early-warning gate measured both ways (#73, spec #62):
`python -m embodiq evaluate-seeds --report --dataset uci-hydraulic --dataset metropt-3 --dataset skab --out FILE`.
It writes FILE (JSON) and the same report as a scorecard page beside it (FILE with .html, rendered by the scorecard's
own renderer: no new page set).

Track 1 is the simulated physics cell, Track 2 the public datasets. On every track the fair setup (#72,
`embodiq.fair_setup`) runs first: each method's threshold tuned to one false-warning rate on held-out healthy time
only. This module then:

1. Scores every physics run by the final scoring rules (owner Q14; `scorecard.stop_episode_section`): hit inside ②
   out of spec → ③ stop with lead to ③, miss for a stop with nothing inside (a sudden fault is a miss with no lead
   possible), every warning in no stop window false (one before a part's ② also on its own line), not detectable and
   out-of-spec-without-a-stop counted apart; per wear-speed band (② to ③) and onset type, read from the recorded
   faults after the run. The datasets keep their own scoring (`scorecard.recorded_fault_section`): a window from out of
   spec (else when the fault began) to the stop (else its repair).
2. Measures the early-warning gate both ways on every track with a forecast series (the physics cell's stroke times,
   MetroPT-3's panel pressure):
   - signal-only (owner Q7, default): warn when the chance that the series reaches its limit at ANY step within 8 h
     reaches the level, 2 checks in a row; the level from the false-warning budget on validation healthy time. The
     path methods' chance is a true path probability (the share of bootstrapped paths that reach it); Chronos-Bolt's
     is the largest single-step chance read off its quantiles, a lower bound of it (K1), and says so. The
     straight line with bootstrapped residual paths is its headline (the straight line is the main warning, Q3);
   - the cause-table gate (today's, the comparison): the dashboard's own early warning (`early_warning.Watcher`) as it
     ships, the straight line's 8 h estimate and Chronos at the 0.5 setting, one check to open, a warning hidden when
     the likely causes named are all sudden or random (the gradual/sudden table) or the pattern is unfamiliar. Where
     no likely-causes model exists for the source, the table has nothing to read and passes every warning; the
     report says so. Its effect is measured apart: the same early warning with the table off.
3. Decision gate: a learned model is kept on a track only where it beats every simple baseline of its family on the
   same runs (at least as many hits, no more false warnings per healthy hour, better on one of hits, false rate or
   timing). Real data decides; the physics result is reported beside it and any disagreement is listed.

Every number carries its label: simulated (physics cell), real analogue (a public dataset), a setting (assumed, not
measured) or measured on this machine (CPU cost). A chance is "not calibrated" until about 80 independent stop
episodes per probability band exist (K5). Simulation and public analogues only: no number here is evidence about a
real factory.
"""

import json
from pathlib import Path
import tempfile

from . import fair_setup
from .fair_setup import SETTINGS, raised, family_of, healthy_mask
from .multi_seed import spread

NOTE = ("Simulation and public analogues only: the simulated physics cell and public datasets replayed from files. "
        "No number here is evidence about a real machine or a real factory.")
LABELS = {"simulated": "simulated (physics cell): the simulator's output, not a real machine",
          "real analogue": "real analogue: a public dataset replayed from files, not a pneumatic cell, not a factory",
          "setting": "setting (assumed): chosen before any result, not measured",
          "measured": "measured on this machine (CPU cost, wall time)"}
STOPS_PER_BAND = 80  # K5: one probability band checked within ±10 points needs about 81 independent outcomes
SIGNAL_ONLY = "straight-line-bootstrap"  # the signal-only gate's headline method (the straight line, Q3)
TODAY = {"trend": "cause-table · straight-line trend", "chronos": "cause-table · Chronos"}
TODAY_TITLES = {"trend": "Today's gate · straight line reaches the limit within 8 h (1 check), gradual/sudden table",
                "chronos": "Today's gate · Chronos largest single-step chance ≥ 0.5 setting (1 check), gradual/sudden "
                           "table"}
# Decided by the owner on 2026-11-24, so no longer open: every Chronos size is set up and run (a size not set up on a
# machine is listed under "off"), and the demo's TSPulse is loaded with mask_type "user" like the fair setup (P56).
OPEN_DECISIONS = [
    "Default simulator: unchanged (legacy). This report's Track 1 is the physics cell; switching the demo's default is "
    "the owner's.",
    "The decision rule and the scoring rules for overlapping recorded faults are the implementer's (#73); the owner "
    "may change them.",
    "Demo with physics fault scenarios (P38): the scorecard can now score a physics run's recorded faults, but the "
    "likely causes and case memory still learn from legacy-cell incidents; lifting the demo's refusal is the owner's."]


def calibration_status(stops):
    """K5: a chance is not calibrated until about 80 independent stop episodes per probability band exist."""
    return {"status": "not calibrated", "independent_stop_episodes": stops, "needed_per_band": STOPS_PER_BAND,
            "why": f"{stops} independent stop episodes on this track; a reliability check needs about "
                   f"{STOPS_PER_BAND} per probability band (K5), so no chance here is a measured frequency"}


# ---- The physics cell (Track 1) --------------------------------------------------------------------------------

def _kind(method):
    return "deviation" if family_of(method) == "detection" else "early_warning"


def _renewed(shown, truth):
    """False warnings on a healthy run counted as the threshold tuning counts them: one per opening and one more for
    every 8 h (machine) it stays open."""
    from .scorecard import at
    end = at(truth["machine_start"]).timestamp() + truth["run_seconds"]
    renew = SETTINGS["renew_hours"] * 3600 / truth["compression"]
    total = 0
    for w in shown:
        began = at(w["payload"].get("declared_at") or w["started_at"]).timestamp()
        ended = at(w["ended_at"]).timestamp() if w.get("ended_at") else end
        total += 1 + int(max(0.0, ended - began) // renew)
    return total


def pooled_row(method, title, role, label, sections, healthy, healthy_hours, threshold=None, extra=None):
    """One method over the physics test seeds by the final scoring rules: `sections` its `stop_episode_section` per
    story seed, `healthy` (openings, as tuned) per healthy test seed (every warning there is false)."""
    rows = [r for s in sections for r in s["rows"]]
    scored = [r for r in rows if r["result"] == "Hit" or r["result"].startswith("Miss")]
    total = lambda label: sum(next(m["value"] for m in s["measures"] if m["label"] == label)  # noqa: E731
                              for s in sections)
    noun = "deviations" if _kind(method) == "deviation" else "early warnings"
    groups = {}
    for key in ("speed_band", "onset"):
        groups[key] = {}
        for s in sections:
            for name, g in s["groups"][key].items():
                into = groups[key].setdefault(name, {"stops": 0, "hits": 0, "misses": 0})
                for field in into:
                    into[field] += g[field]
    openings, counted = sum(h[0] for h in healthy), sum(h[1] for h in healthy)
    row = {"method": method, "title": title, "role": role, "family": family_of(method), "label": label,
           "runs": "physics test seeds", "time_unit": "h", "threshold": threshold,
           "stops": len(scored), "hits": sum(r["result"] == "Hit" for r in scored),
           "misses": sum(r["result"] != "Hit" for r in scored),
           "misses_sudden": sum(r["result"].startswith("Miss (sudden") for r in scored),
           "hits_shared": sum(bool(r["shared"]) for r in scored),
           "lead_to_stop": spread([r["lead_hours"] for r in scored if r["result"] == "Hit"]),
           "delay": spread([r["delay_hours"] for r in scored if r["result"] == "Hit"]),
           "false_story": total(f"False {noun}"),
           "false_before_out_of_spec": total(f"False {noun} before ② out of spec (real wear seen early)"),
           "false_while_out_of_spec_no_stop": total(f"False {noun} while a part was out of spec, no stop following"),
           "out_of_spec_no_stop": total("Out of spec, no stop in the run"),
           "not_detectable": total("Not detectable with these sensors"),
           "false_healthy": openings, "healthy_hours": round(healthy_hours, 2),
           "false_per_healthy_hour": round(counted / healthy_hours, 4) if healthy_hours else None,
           "false_per_healthy_hour_rule": "on the healthy test seeds, as the tuning counts them: one per opening "
                                          f"and one more per {SETTINGS['renew_hours']:g} h it stays open",
           "groups": groups,
           "faults": {fid: {"hits": sum(r["fault"] == fid and r["result"] == "Hit" for r in rows),
                            "of": sum(r["fault"] == fid for r in rows),
                            "results": sorted({r["result"] for r in rows if r["fault"] == fid})}
                      for fid in sorted({r["fault"] for r in rows})}}
    return row | (extra or {})


def today_gate(evidence, forecaster, likely_causes, series=None, tag="today"):
    """The dashboard's own early warning (today's gate) on one replayed run's evidence, into its own inference
    store beside it: {"trend": warnings, "chronos": warnings}."""
    from .early_warning import DEFAULT_THRESHOLD, TREND_ID, Watcher
    from .inferences import read_inferences
    from .multi_seed import drain
    path = Path(evidence).with_name(f"{tag}.sqlite")
    path.unlink(missing_ok=True)
    drain(Watcher(evidence, path, forecaster, DEFAULT_THRESHOLD, likely_causes, series=series))
    shown = read_inferences(path, kind="early_warning", limit=10 ** 7)
    return {"trend": [w for w in shown if w["model"]["id"] == TREND_ID],
            "chronos": [w for w in shown if w["model"]["id"] != TREND_ID]}


def _today_forecaster(forecasters):
    """The forecaster the dashboard ships (Chronos-Bolt tiny) if it is here, else the first one set up."""
    return next((f for f in forecasters if getattr(f, "size", None) == "tiny"), forecasters[0] if forecasters
                else None)


def physics_track(forecasters=(), likely_causes=None, run_seconds=60, workdir=None, log=None, off=(), seeds=None,
                  story_scenario=None):
    """Track 1: the fair setup on the physics cell, every row scored again by the final rules, and today's gate."""
    from .scorecard import stop_episode_section
    say = log or (lambda message: None)
    keep = {}
    fair = fair_setup.evaluate_physics_fair(forecasters, None, run_seconds, workdir, say, off, story_scenario, seeds,
                                            keep=keep)
    runs, thresholds = keep["runs"], keep["thresholds"]
    hours = sum(r["healthy_hours"] for r in runs["healthy"])
    label = "simulated (physics cell) · test seeds only; threshold tuned on the validation healthy seeds"
    rows = []
    for fair_row in fair["rows"]:
        method, theta = fair_row["method"], thresholds[fair_row["method"]]["value"]
        rules = fair_setup.open_close(method)
        story = [stop_episode_section(r["truth"], raised(r["tracks"][method], theta, method, *rules), _kind(method))
                 for r in runs["story"]]
        healthy = [(len(raised(r["tracks"][method], theta, method, *rules)),
                    fair_setup.counted_as_tuned(r["tracks"][method], healthy_mask(r["truth"], None), theta, method))
                   for r in runs["healthy"]]
        rows.append(pooled_row(method, fair_row["title"], fair_row["role"], label, story, healthy, hours,
                               fair_row["threshold"], {"cost": fair_row.get("cost"), "gate": "signal-only"
                                                       if family_of(method) == "forecast" else None}))
    forecaster = _today_forecaster(forecasters)
    gate = {}
    for tag, causes in (("today", likely_causes), ("today-no-table", None)):
        if tag == "today-no-table" and likely_causes is None:
            break
        say(f"Report (physics): today's gate{' with its cause table' if causes else ''} on the test seeds...")
        found = {group: [today_gate(r["evidence"], forecaster, causes, tag=tag) for r in runs[group]]
                 for group in ("story", "healthy")}
        for method in ("trend", "chronos"):
            if method == "chronos" and forecaster is None:
                continue
            story = [stop_episode_section(r["truth"], f[method], "early_warning")
                     for r, f in zip(runs["story"], found["story"])]
            healthy = [(len(f[method]), _renewed(f[method], r["truth"])) for r, f in zip(runs["healthy"],
                                                                                    found["healthy"])]
            gate.setdefault(tag, {})[method] = pooled_row(
                TODAY[method], TODAY_TITLES[method], "baseline" if method == "trend" else "learned", label, story,
                healthy, hours, {"setting": "hours ≤ 8" if method == "trend" else "chance ≥ 0.5 (setting)",
                                 "open_after": 1, "close_after": 2},
                {"gate": "cause-table", "cause_table": causes is not None})
    return {"label": "simulated", "track": "physics", "fair": fair, "rows": rows,
            "gate": gate_section("physics", rows, gate, likely_causes is not None, forecaster),
            "settings": {"seeds": fair["seeds"], "story_scenario": fair["story_scenario"], "run_seconds": run_seconds}}


# ---- A public dataset (Track 2) ---------------------------------------------------------------------------------

def _band_of(fault):
    from .scorecard import at, speed_band
    if not fault.get("stop_at"):
        return "no ③ stop stated"
    began = at(fault.get("out_of_spec_at") or fault["began_at"])
    return speed_band(0.0, (at(fault["stop_at"]) - began).total_seconds() / 3600)


def _onset_of(fault):
    return fault["params"].get("onset_class") or "not stated by the dataset"


def dataset_groups(sections, tests):
    """Hits and misses per wear-speed band and onset type, from the dataset's own recorded faults (read after the
    run): a section per test run, its rows one per recorded fault scored."""
    groups = {"speed_band": {}, "onset": {}}
    for section, run in zip(sections, tests):
        faults = {f["id"]: f for f in run["truth"]["recorded_faults"]}
        for row in section["rows"]:
            if not row["scored"]:
                continue
            fault = faults[row["fault"]]
            for key, name in (("speed_band", _band_of(fault)), ("onset", _onset_of(fault))):
                into = groups[key].setdefault(name, {"stops": 0, "hits": 0, "misses": 0})
                into["stops"] += 1
                into["hits" if row["result"] == "Hit" else "misses"] += 1
    return groups


def strict_healthy(shown, tests):
    """P4: false warnings and healthy hours when healthy means every recorded fault of ANY kind is out of the way
    (UCI Hydraulic: valve scoring with the pump, accumulator and cooler at optimal too). The dataset's rule counts
    other components' time as healthy; this is the other reading, beside it."""
    from .scorecard import at
    count, seconds = 0, 0.0
    for found, run in zip(shown, tests):
        truth = run["truth"]
        start = at(truth["machine_start"])
        end = start.timestamp() + truth["run_seconds"]
        spans = [(at(f["began_at"]).timestamp(), at(f["repaired_at"] or f.get("stop_at")).timestamp()
                  if (f["repaired_at"] or f.get("stop_at")) else end) for f in truth["recorded_faults"]]
        covered = [(a.timestamp(), b.timestamp()) for a, b in run["covered"]] if run["covered"] else \
            [(start.timestamp(), end)]
        # Healthy seconds: covered time minus the union of every fault span.
        edges = sorted(spans)
        merged = []
        for a, b in edges:
            if merged and a <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        for a, b in covered:
            seconds += (b - a) - sum(max(0.0, min(b, y) - max(a, x)) for x, y in merged)
        for w in found:
            when = at(w["payload"].get("declared_at") or w["started_at"]).timestamp()
            if not any(x <= when < y for x, y in merged):
                count += 1
    hours = seconds / 3600
    return {"false": count, "healthy_hours": round(hours, 4),
            "false_per_healthy_hour": round(count / hours, 4) if hours else None,
            "rule": "healthy = outside every recorded fault of any kind (all components at optimal); openings only"}


def dataset_track(name, directory=None, scorer=None, forecasters=(), workdir=None, log=None, off=()):
    """Track 2, one public dataset: the fair setup's rows (the dataset's own scoring), split by band and onset, P4's
    other healthy reading, and the gate both ways when it has a forecast series."""
    from .scorecard import at
    say = log or (lambda message: None)
    keep = {}
    fair = fair_setup.evaluate_dataset_fair(name, directory, scorer, forecasters, workdir, say, off, keep=keep)
    tests = keep["tests"]
    rows = []
    for fair_row in fair["rows"]:
        kept = [k for k in keep["methods"][fair_row["method"]] if tests[k["run"]]["label"] in fair_row["scored_runs"]]
        sections = [k["section"] for k in kept]
        runs = [tests[k["run"]] for k in kept]
        rows.append(fair_row | {"groups": dataset_groups(sections, runs),
                                "strict_healthy": strict_healthy([k["shown"] for k in kept], runs),
                                "gate": "signal-only" if fair_row["family"] == "forecast" else None})
    gate = {}
    forecaster = _today_forecaster(forecasters)
    every_run = next((r["runs"] for r in rows if len(r["scored_runs"]) == len(tests)), None)
    if any(r["series"] for r in tests):
        say(f"Report ({name}): today's gate on the test split...")
        found = []
        for run in tests:
            shown = today_gate(run["evidence"], forecaster, None, series=run["part"].series())
            begin = run["score_from"]
            found.append({m: [w for w in ws if begin is None or at(w["started_at"]) >= begin]
                          for m, ws in shown.items()})
        for method in ("trend", "chronos"):
            if method == "chronos" and forecaster is None:
                continue
            sections = [fair_setup.dataset_section(run, TODAY[method], f[method], keep["early_hours"])
                        for run, f in zip(tests, found)]
            row = fair_setup.dataset_row(TODAY[method], sections, {"setting": "hours ≤ 8" if method == "trend"
                                                                   else "chance ≥ 0.5 (setting)", "open_after": 1,
                                                                   "close_after": 2},
                                         every_run, rows[0]["label"], [tests[0]["part"].series().signal], None)
            row.update(title=TODAY_TITLES[method], scored_runs=[run["label"] for run in tests], role="baseline" if method == "trend" else "learned",
                       family="forecast", gate="cause-table", cause_table=False,
                       groups=dataset_groups(sections, tests),
                       false_positives_counted_as_tuned={"count": sum(_renewed(f[method], r["truth"])
                                                                   for r, f in zip(tests, found))})
            hours = row["healthy_hours"]
            row["false_positives_counted_as_tuned"]["per_healthy_hour"] = round(
                row["false_positives_counted_as_tuned"]["count"] / hours, 4) if hours else None
            gate.setdefault("today", {})[method] = row
    return {"label": "real analogue", "track": name, "fair": fair, "rows": rows,
            "gate": gate_section(name, rows, gate, False, forecaster) if gate else None}


# ---- Both tracks: the gate, the decision ----------------------------------------------------------------------

def compare(row):
    """The numbers the decision and the gate compare, from a physics row or a dataset row."""
    if "stops" in row:
        return {"hits": row["hits"], "of": row["stops"], "false_rate": row["false_per_healthy_hour"],
                "lead": row["lead_to_stop"]["median"], "delay": row["delay"]["median"],
                "early": row["false_before_out_of_spec"]}
    # Every dataset row counts false positives as the tuning does (renewals included); no fallback (review T4).
    return {"hits": row["hits"], "of": row["episodes"],
            "false_rate": row["false_positives_counted_as_tuned"]["per_healthy_hour"],
            "lead": (row.get("lead_to_stop") or {}).get("median"), "delay": row["detection_delay"]["median"],
            "early": row.get("false_positives_before_out_of_spec")}


def decided_by(mine, other):
    """What makes `mine` beat `other` on the same runs, or None when it does not: at least as many hits, no more
    false warnings per healthy hour, and better on one of hits, false rate or timing (a longer median lead to the stop
    where both have one, else a shorter median delay), checked in that order."""
    a, b = compare(mine), compare(other)
    if a["false_rate"] is None or b["false_rate"] is None:
        return None  # no healthy test time on one side: no rate to compare (`decision` says so)
    fa, fb = a["false_rate"], b["false_rate"]
    if a["hits"] < b["hits"] or fa > fb:
        return None
    if a["hits"] > b["hits"]:
        return f"hits ({a['hits']} vs {b['hits']} of {a['of']})"
    if fa < fb:
        return f"false warnings per healthy h ({a['false_rate']} vs {b['false_rate']})"
    if a["lead"] is not None and b["lead"] is not None:
        return f"timing only (median lead {a['lead']} vs {b['lead']})" if a["lead"] > b["lead"] else None
    if a["delay"] is not None and (b["delay"] is None or a["delay"] < b["delay"]):
        return f"timing only (median delay {a['delay']} vs {b['delay']})"
    return None


def beats(mine, other):
    return decided_by(mine, other) is not None


def thin(row):
    """The hit share's 95 % interval is wider than 40 points (e.g. 2 of 4: 15-85 %): too few stops to tell methods
    apart on hits."""
    from .unfamiliar import wilson
    c = compare(row)
    ci = wilson(c["hits"], c["of"])
    return {"hit_share_ci_95": ci, "thin": ci is None or ci[1] - ci[0] > 40}


def gate_section(track, rows, today, table_active, forecaster):
    """The gate both ways on one track: the signal-only rows (every forecast method at its budget level) and today's
    cause-table gate, and what the table itself did."""
    signal = [r for r in rows if r.get("gate") == "signal-only"]
    cause = list((today.get("today") or {}).values())
    stops = compare(signal[0])["of"] if signal else 0
    out = {"signal_only": [r["method"] for r in signal], "cause_table": [r["method"] for r in cause],
           "cause_table_active": table_active,
           "cause_table_note": "the likely-causes model named causes at each warning (trained on legacy-cell incidents, "
                               "not this cell's: P26/P38)" if table_active else
           "no likely-causes model exists for this source, so the gradual/sudden table has nothing to read and "
           "passes every warning; today's gate differs here only by its settings (8 h estimate, 0.5, one check)",
           "forecaster": getattr(forecaster, "title", None), "rows": signal + cause,
           "calibration": calibration_status(stops), "headline": SIGNAL_ONLY}
    head = next((r for r in signal if r["method"] == SIGNAL_ONLY), None)
    trend = (today.get("today") or {}).get("trend")
    if head and trend:
        one, other = decided_by(head, trend), decided_by(trend, head)
        out["verdict"] = (f"signal-only beats the cause-table gate on {one}" if one else
                          f"the cause-table gate beats signal-only on {other}" if other else
                          "neither beats the other (each is better on something, or they tie)")
        if thin(head)["thin"]:
            out["verdict"] += f"; thin evidence (hit share 95 % interval {thin(head)['hit_share_ci_95']} %)"
        out["compared"] = {"signal_only": compare(head), "cause_table": compare(trend)}
    plain = (today.get("today-no-table") or {}).get("trend")
    if plain and trend:
        a, b = compare(trend), compare(plain)
        out["table_effect"] = {"hits_lost": b["hits"] - a["hits"], "false_prevented_healthy":
                               plain["false_healthy"] - trend["false_healthy"],
                               "false_prevented_story": plain["false_story"] - trend["false_story"],
                               "table_off": plain}
    return out


def decision(tracks):
    """Per learned row and track: kept only where it beats every simple baseline of its family on the same runs.
    Real data decides; a disagreement with the physics cell is listed. Review T2/S5: a baseline never tuned is left
    out (named in `not_tuned_baselines`); a learned row never tuned is undecided; a trade-off (neither side dominates)
    is "not kept" only when every rate in it was matched on validation, else undecided (P53)."""
    entries = []
    for name, track in tracks.items():
        rows = track["rows"]
        for row in (r for r in rows if r["role"] == "learned"):
            same = [b for b in rows if b["role"] == "baseline" and b["family"] == row["family"]
                    and b["runs"] == row["runs"]]
            bases = [b for b in same if b["threshold"]["tuned"]]
            beaten_by = [b["method"] for b in bases if not beats(row, b)]
            entry = {"model": row["method"], "track": name, "label": track["label"],
                     "kept": not beaten_by and bool(bases), "not_beaten": beaten_by,
                     "baselines": [b["method"] for b in bases],
                     "not_tuned_baselines": [b["method"] for b in same if not b["threshold"]["tuned"]],
                     "beats_on": {b["method"]: decided_by(row, b) for b in bases if beats(row, b)},
                     **compare(row), **thin(row)}
            unmatched = [r["threshold"]["rate_note"] for r in (row, *bases) if not r["threshold"]["rate_matched"]]
            dominated = any(beats(b, row) for b in bases)
            if not row["threshold"]["tuned"]:
                entry.update(kept=None, undecided=row["threshold"]["rate_note"])
            elif entry["false_rate"] is None or any(compare(b)["false_rate"] is None for b in bases):
                entry.update(kept=None, undecided="no healthy test time on the same runs, so no false-positive rate "
                                                  "to compare")
            elif beaten_by and unmatched and not dominated:
                entry.update(kept=None, undecided="a trade-off against " + ", ".join(beaten_by) + " with the false-"
                             "positive rate not matched on validation, so neither verdict is fair; " + unmatched[0])
            entries.append(entry)
    real = [e for e in entries if e["label"] == "real analogue"]
    simulated = {e["model"]: e for e in entries if e["label"] == "simulated"}
    kept_real = sorted({e["model"] + (" (thin evidence)" if e["thin"] else "") for e in real if e["kept"]})
    disagreements = []
    for model, sim in simulated.items():
        for e in (r for r in real if r["model"] == model):
            if e["kept"] != sim["kept"]:
                decides = {True: "keep", False: "the simple rule ships", None: "undecided"}[e["kept"]]
                disagreements.append(f"{model}: {verdict_text(sim)} on the physics cell, {verdict_text(e)} on "
                                     f"{e['track']}; real data decides: {decides}")
    untested = sorted(m for m in simulated if not any(e["model"] == m for e in real))
    return {"rule": "kept on a track only where it beats every simple baseline of its family on the same runs: at "
                    "least as many hits, no more false warnings per healthy hour, and better on hits, false rate or "
                    "timing; real data decides",
            "entries": entries, "kept_on_real_data": kept_real, "disagreements": disagreements,
            "only_simulated": untested,
            "note": "Several Chronos contexts are tried on the same test runs; keeping the best one of them would be a "
                    "choice made on test data, so each context stands alone."}


def verdict_text(entry):
    """A decision entry's verdict as shown: kept, not kept, or undecided and why."""
    if entry["kept"] is None:
        return f"undecided ({entry['undecided']})"
    return ("kept" if entry["kept"] else "not kept") + (" (thin evidence)" if entry["thin"] else "")


def baseline_wins(tracks):
    return [f"{name}: {line}" for name, t in tracks.items() for line in t["fair"]["baseline_wins"]]


def evaluate(out, datasets=None, physics=True, scorer=None, forecasters=(), likely_causes=None, workdir=None,
             log=None, off=(), seeds=None, story_scenario=None, run_seconds=60):
    """Run both tracks and write the report to `out` (JSON) and `out` with .html (the scorecard page). `datasets`:
    {name: files directory or None}."""
    workdir = Path(workdir or tempfile.mkdtemp(prefix="embodiq-report-"))
    tracks = {}
    for name, directory in (datasets or {}).items():
        tracks[name] = dataset_track(name, directory, scorer, forecasters, workdir / name, log, off)
    if physics:
        tracks["physics"] = physics_track(forecasters, likely_causes, run_seconds, workdir / "physics", log, off,
                                          seeds, story_scenario)
    report = {"note": NOTE, "labels": LABELS, "settings": {"fair_setup": SETTINGS,
                                                           "stops_per_band_to_calibrate": STOPS_PER_BAND},
              "tracks": tracks, "decision": decision(tracks), "baseline_wins": baseline_wins(tracks),
              "open_owner_decisions": OPEN_DECISIONS, "off": list(off)}
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, default=fair_setup.json_value))
    from .scorecard import render
    out.with_suffix(".html").write_bytes(render(card(report)))
    return report


# ---- The scorecard page ---------------------------------------------------------------------------------------

def _rate(value):
    return None if value is None else round(value, 4)


def card(report):
    """The report as scorecard sections (`embodiq.scorecard`'s shape), for its own renderer."""
    from .scorecard import column, measure
    sections = []
    d = report["decision"]
    sections.append({
        "id": "decision", "title": "Decision gate: is each learned model kept? (real data decides)",
        "note": f"{d['rule']}. {d['note']} {NOTE}",
        "measures": [measure("Learned models kept on real data", ", ".join(d["kept_on_real_data"]) or "none"),
                     measure("Disagreements between tracks", len(d["disagreements"])),
                     *(measure(f"Disagreement {i + 1}", line) for i, line in enumerate(d["disagreements"]))],
        "columns": [column("model", "Learned model"), column("track", "Track"), column("label", "Label"),
                    column("hits", "Hits"), column("of", "Of"), column("false_rate", "False per healthy h"),
                    column("lead", "Median lead"), column("delay", "Median delay"), column("verdict", "Kept"),
                    column("beaten", "Not beaten: baselines")],
        "rows": [e | {"verdict": verdict_text(e),
                      "beaten": ", ".join(e["not_beaten"]) or "–"}
                 for e in d["entries"]]})
    for name, track in report["tracks"].items():
        gate = track["gate"]
        if gate:
            unit = "h" if track["track"] == "physics" else "s"
            rows = [{"method": r["method"], "gate": r["gate"], **compare(r),
                     "cause_table": "on" if r.get("cause_table") else "off" if r["gate"] == "cause-table" else "–",
                     "chance": "lower bound (largest single-step)" if r["method"].startswith("chronos")
                     or r["method"] == TODAY["chronos"] else "path probability"
                     if r["method"] not in ("straight-line-trend", TODAY["trend"]) else "hours to the limit"}
                    for r in gate["rows"]]
            measures = [measure("Cause table", "active" if gate["cause_table_active"] else "inactive"),
                        measure("Verdict", gate.get("verdict")),
                        measure("Chances", f"{gate['calibration']['status']} "
                                           f"({gate['calibration']['independent_stop_episodes']} independent stop "
                                           f"episodes; about {STOPS_PER_BAND} per probability band needed)")]
            if gate.get("table_effect"):
                effect = gate["table_effect"]
                measures += [measure("Hits the table lost", effect["hits_lost"]),
                             measure("False warnings the table prevented (healthy seeds)",
                                     effect["false_prevented_healthy"])]
            sections.append({
                "id": f"gate-{name}", "title": f"Early-warning gate both ways · {name} ({track['label']})",
                "note": "Signal-only: the chance of reaching the limit at any step within 8 h, 2 checks in a row, the "
                        "level from the false-warning budget on validation healthy time. Cause-table: today's early "
                        f"warning with its settings and the gradual/sudden table; {gate['cause_table_note']}. Times in "
                        f"{unit}.",
                "measures": measures,
                "columns": [column("method", "Method"), column("gate", "Gate"), column("cause_table", "Table"),
                            column("chance", "Chance"), column("hits", "Hits"), column("of", "Of"),
                            column("false_rate", "False per healthy h"), column("early", "Before ② (early line)"),
                            column("lead", "Median lead", unit), column("delay", "Median delay", unit)],
                "rows": rows})
        sections.append(_track_section(name, track))
    sections.append({"id": "baseline-wins", "title": "Where a simple baseline wins",
                     "note": "Every dimension where a baseline beats a learned model on the same runs (#72's lines).",
                     "measures": [measure("Lines", len(report["baseline_wins"]))],
                     "columns": [column("line", "Baseline wins")],
                     "rows": [{"line": line} for line in report["baseline_wins"]]})
    sections.append({"id": "open-decisions", "title": "Open owner decisions", "note": None,
                     "measures": [], "columns": [column("line", "Decision")],
                     "rows": [{"line": line} for line in report["open_owner_decisions"]]})
    return {"benchmark": {"title": "Benchmark report: both tracks, the early-warning gate both ways",
                          "tracks": list(report["tracks"]), "note": NOTE}, "sections": sections}


def threshold_status(threshold):
    """How a row's threshold came about, as shown (review T2/S5): matched, rate not matched, or not tuned."""
    if not threshold["tuned"]:
        return "not tuned (opens nothing; not compared)"
    return "rate matched on validation" if threshold["rate_matched"] else threshold["rate_note"]


def _track_section(name, track):
    from .scorecard import column, measure
    physics = track["track"] == "physics"
    unit = "h" if physics else "s"
    rows = []
    for r in track["rows"]:
        c = compare(r)
        lead = r["lead_to_stop"] if physics else r.get("lead_to_stop") or {}
        delay = r["delay"] if physics else r["detection_delay"]
        rows.append({"method": r["method"], "role": r["role"], "label": r["label"].split(" · ")[0],
                     "hits": c["hits"], "of": c["of"], "misses": r["misses"],
                     "sudden": r.get("misses_sudden"), "shared": r.get("hits_shared"), "n": delay["n"], "median": delay["median"],
                     "low": delay["low"], "high": delay["high"], "lead": lead.get("median"),
                     "false_rate": _rate(c["false_rate"]), "early": c["early"],
                     "not_detectable": r.get("not_detectable"),
                     "strict": (r.get("strict_healthy") or {}).get("false_per_healthy_hour"),
                     "bands": "; ".join(f"{k} {g['hits']}/{g['stops']}" for k, g in r["groups"]["speed_band"].items()),
                     "onsets": "; ".join(f"{k} {g['hits']}/{g['stops']}" for k, g in r["groups"]["onset"].items()),
                     "tuning": threshold_status(r["threshold"])})
    columns = [column("method", "Method"), column("role", "Role"), column("label", "Label"), column("hits", "Hits"),
               column("of", "Of"), column("misses", "Misses"), column("n", "N"),
               column("median", "Median delay", unit), column("low", "Low", unit), column("high", "High", unit),
               column("lead", "Median lead", unit), column("false_rate", "False per healthy h"),
               column("early", "Before ② (early line)"), column("bands", "Hits per ② → ③ band"),
               column("onsets", "Hits per onset"), column("tuning", "Threshold")]
    if physics:
        columns[6:6] = [column("sudden", "Misses · sudden"), column("shared", "Hits with shared credit"),
                        column("not_detectable", "Not detectable")]
    else:
        columns.append(column("strict", "False per healthy h · all components optimal (P4)"))
    note = ("Simulated physics cell, test seeds only, final scoring rules (② out of spec → ③ stop)." if physics else
            "Real analogue (a public dataset replayed from files), test split only, the dataset's own scoring.")
    return {"id": f"track-{name}", "title": f"Every method beside its baselines · {name} ({track['label']})",
            "note": note + " Thresholds tuned to one false-warning rate on validation healthy time only.",
            "measures": [measure("Methods", len(rows)),
                         measure("Target false warnings per healthy h (setting)",
                                 SETTINGS["target_false_positives_per_healthy_hour"])],
            "columns": columns, "rows": rows}


# ---- The command ---------------------------------------------------------------------------------------------

def main(args, say=print):
    """`evaluate-seeds --report`: every `--dataset` and, unless `--skip-simulator`, the physics cell."""
    from .multi_seed import seed_list
    scorer, forecasters, off = fair_setup.load_models(not args.no_tspulse, not args.no_chronos, say)
    likely = None
    if args.likely_causes_model:
        from .likely_causes import LikelyCauses, ModelMissing
        try:
            likely = LikelyCauses(args.likely_causes_model)
            say(f"Cause-table gate: likely causes on, model {likely.version} (trained on legacy-cell incidents)")
        except ModelMissing as error:
            off.append(f"Cause-table gate without likely causes (the table passes every warning): {error}")
    physics = not args.skip_simulator
    if physics and getattr(args, "simulator", "legacy") != "physics":
        say("Report: Track 1 runs on the physics cell (the legacy cell is not one of #62's tracks); the default "
            "simulator stays as it is")
    seeds = {"test_story_seeds": list(seed_list(args.story_seeds)) or SETTINGS["physics"]["test_story_seeds"],
             "test_healthy_seeds": list(seed_list(args.healthy_seeds)) or SETTINGS["physics"]["test_healthy_seeds"]}
    datasets = {name: args.dataset_dir for name in args.dataset or ()}
    report = evaluate(args.out, datasets, physics, scorer, forecasters, likely, log=say, off=off, seeds=seeds,
                      story_scenario=args.story_scenario)
    say(f"Report written to {args.out} and {Path(args.out).with_suffix('.html')}")
    for name, track in report["tracks"].items():
        gate = track["gate"]
        if gate and gate.get("verdict"):
            say(f"Gate ({name}, {track['label']}): {gate['verdict']} · {gate['compared']}")
    d = report["decision"]
    say(f"Kept on real data: {', '.join(d['kept_on_real_data']) or 'no learned model'}")
    for line in d["disagreements"]:
        say(f"Disagreement: {line}")
    return report
