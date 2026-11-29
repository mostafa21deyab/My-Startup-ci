"""Simple rule baselines for an air supply (#67; research note "Pneumatic simulators and datasets", MetroPT-3): a
fixed pressure threshold, a rolling z-score and a compressor duty-cycle change. Each is a deviation evaluator like
the healthy bands (`baseline.Evaluator`: the same persistence, inference kind and payload, so the scorecard and the
board read them the same way); only the value judged and its band differ.

- Fixed threshold: a pressure below a stated limit (`fixed_threshold`, a plain band with no fitting).
- Rolling z-score (`RollingZ`): a report more than `k` standard deviations from the mean of the same signal's reports
  in the `window_seconds` before it (at least `min_reports` of them). No fitting: the window is its own baseline.
- Duty-cycle change (`DutyChange`): the share of the last `window_seconds` the compressor was loaded (its intake
  signal in the `loaded` state), judged at every report once `min_covered` of the window has reports no more than
  `max_step_seconds` apart; above its healthy band (median + k·MAD of the same share on the training split, one-sided:
  an air leak makes the compressor load more, a stopped one less).

Every number here is a setting, not tuned (#72 tunes at a matched false-positive rate).
"""

import hashlib
import json
from statistics import median

from .baseline import Evaluator, K, MAD_SCALE, PERSIST
from .store import instant


def _model(model_id, title, params):
    version = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:12]
    return {"id": model_id, "version": version, "title": title, "persist": params["persist"], "gate": None,
            "condition": "line_speed", **params}


def fixed_threshold(source, signal, unit, low, why, persist=PERSIST, model_id="fixed-threshold"):
    """A band from `low` up (no upper limit): the healthy bands' evaluator judges it unchanged."""
    params = {"method": f"{signal} below {low:g} {unit}", "low": low, "why": why, "persist": persist}
    band = {"source": source, "signal": signal, "unit": unit, "line_speed": None, "median": low, "mad": None,
            "low": low, "high": 1e9, "samples": None}
    return {"model": _model(model_id, f"Fixed threshold · {signal} below {low:g} {unit}", params), "bands": [band]}


def rolling_z(source, signal, unit, window_seconds=3600, k=K, min_reports=60, persist=PERSIST, model_id="rolling-z"):
    params = {"method": "rolling z-score against the reports before it", "source": source, "signal": signal,
              "unit": unit, "window_seconds": window_seconds, "k": k, "min_reports": min_reports, "persist": persist}
    return {"model": _model(model_id, f"Rolling z-score · {signal} vs its last {window_seconds / 3600:g} h, "
                                      f"|z| > {k:g}", params), "bands": []}


class RollingZ(Evaluator):
    def judge(self, state, machine, row, value):
        p = self.baseline["model"]
        if (row["source"], row["signal"]) != (p["source"], p["signal"]) or type(value) not in (int, float):
            return None
        t = instant(row["source_timestamp"]).timestamp()
        window = state.setdefault("window", [])
        while window and window[0][0] < t - p["window_seconds"]:
            window.pop(0)
        band = None
        if len(window) >= p["min_reports"]:
            values = [v for _, v in window]
            mean = sum(values) / len(values)
            sd = (sum((v - mean) ** 2 for v in values) / (len(values) - 1)) ** 0.5
            if sd > 0:
                band = {"low": round(mean - p["k"] * sd, 4), "median": round(mean, 4),
                        "high": round(mean + p["k"] * sd, 4), "unit": p["unit"]}
        window.append([t, value])
        return None if band is None else (p["signal"], value, band)


def duty_share(window, t, loaded, spec):
    """Take the first report at `t` (seconds on the source clock; a later report at the same moment changes only
    `loaded`). `loaded`: whether the compressor is loaded from now on (None = not known yet). Returns the loaded
    share (0-1) of the last `window_seconds` at a new moment, or None (same moment, or too little of the window
    has reports). `window` is a plain dict, kept as the evaluator's state."""
    last, new = window.get("t"), window.get("t") is None or t > window["t"]
    if new and last is not None and window.get("loaded") is not None and t - last <= spec["max_step_seconds"]:
        on = (t - last) * bool(window["loaded"])
        window["spans"].append([t, t - last, on])
        window["covered"] += t - last
        window["on"] += on
    window.setdefault("spans", [])
    window.setdefault("covered", 0.0)
    window.setdefault("on", 0.0)
    window["loaded"] = loaded
    if not new:
        return None
    window["t"] = t
    spans, begin = window["spans"], t - spec["window_seconds"]
    while spans and spans[0][0] <= begin:  # wholly before the window
        _, dt, on = spans.pop(0)
        window["covered"] -= dt
        window["on"] -= on
    covered, on = window["covered"], window["on"]
    if spans and spans[0][0] - spans[0][1] < begin:  # the oldest span straddles the window's start: its part inside
        cut = begin - (spans[0][0] - spans[0][1])
        covered, on = covered - cut, on - cut * (spans[0][2] > 0)
    if covered < spec["min_covered"] * spec["window_seconds"] - 1e-6:
        return None
    return round(max(0.0, on) / covered, 4)


def duty_change(source, signal, loaded_value, healthy_shares, fitted_on, window_seconds=7200, min_covered=1.0,
                max_step_seconds=60, k=K, persist=PERSIST, model_id="duty-change"):
    """The duty rule with its band fitted from `healthy_shares` (shares on the training split)."""
    middle = median(healthy_shares)
    mad = median(abs(s - middle) for s in healthy_shares) * MAD_SCALE
    params = {"method": "compressor loaded share over a trailing window, above median + k·MAD of the training split",
              "source": source, "signal": signal, "loaded_value": loaded_value, "window_seconds": window_seconds,
              "min_covered": min_covered, "max_step_seconds": max_step_seconds, "k": k, "persist": persist,
              "band": {"low": 0.0, "median": round(middle, 4), "high": round(middle + k * mad, 4), "unit": "share"},
              "fitted_on": fitted_on, "samples": len(healthy_shares)}
    return {"model": _model(model_id, f"Compressor duty change · loaded share of the last {window_seconds / 3600:g} h "
                                      f"above median + {k:g}·MAD", params), "bands": []}


def shares(reports, spec):
    """The loaded share after each (time in seconds, intake signal value or None) report, where defined."""
    window, out, value = {}, [], None
    for t, comp in reports:
        if comp is not None:
            value = comp
        share = duty_share(window, t, None if value is None else value == spec["loaded_value"], spec)
        if share is not None:
            out.append(share)
    return out


class DutyChange(Evaluator):
    def judge(self, state, machine, row, value):
        p = self.baseline["model"]
        if row["source"] != p["source"]:
            return None
        if row["signal"] == p["signal"]:
            state["intake"] = value
        t = instant(row["source_timestamp"]).timestamp()
        intake = state.get("intake")
        share = duty_share(state.setdefault("duty", {}), t, None if intake is None else intake == p["loaded_value"],
                           p)
        return None if share is None else (p["signal"], share, p["band"])
