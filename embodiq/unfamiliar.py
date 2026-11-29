"""Unfamiliar pattern: a separate calibrated check that an incident episode's evidence fits no known cause, so
Embodiq says "unfamiliar pattern" instead of forcing a known cause on it. It means Embodiq has no basis to name a
cause, not that the cause is new (glossary). It is an inference, never an observation (ADR 0001).

How it works (distance from known training data, with a conformal outlier p-value; Bates et al., Ann. Stat. 2023):
1. Describe each incident with the likely-causes features plus how the station was left at the timeout (`EXTRA`):
   whether the rod was still at its retracted end while commanded out.
2. Put each number on the scale of the known causes' fit incidents: its quantile among them, 0 to 1, so no single
   long-tailed number can dominate. A missing number gets a "missing" indicator. The station state counts `WEIGHT`
   per difference: more than all the numbers together, so a state no known incident showed always stands out. The
   score of an incident is its distance to its `K`-th nearest fit incident.
3. Calibrate on the calibration incidents (known causes, never fitted on): an incident's outlier p-value is the
   share of calibration incidents at least as far, (1 + count) / (n + 1). It is flagged unfamiliar when the p-value
   is below `ALPHA`, so on incidents like the known ones at most `ALPHA` are flagged by mistake.
4. Measure on held-out incidents: false unfamiliar flags on the known causes' test incidents, and unfamiliar
   catches on generated incidents of the unfamiliar fault (E). E is used only here, never to fit or calibrate.

Limit: an unfamiliar fault whose evidence looks like a known cause's on every feature is not caught.

The check sits beside the likely-causes model: same training run and directory, its own id and version.
"""

import hashlib
import math
from pathlib import Path

MODEL_ID = "unfamiliar-pattern"
TITLE = "Unfamiliar pattern · distance to known training incidents, conformal outlier p-value"
LABEL = "Unfamiliar pattern"
EXTRA = ("rod_at_retracted_end",)
K = 5
ALPHA = 0.01  # at most 1% of incidents of known causes flagged unfamiliar by mistake
QUANTILES = 101  # quantile grid kept per number
WEIGHT = 10.0  # distance per station-state difference: above the most all the numbers can add (about 5)
FILE = "unfamiliar.npz"


def extra(history, source, at):
    """How the station was left at the timeout: 1 if the rod was still at its retracted end while commanded out."""
    signals = history.get(source, {})
    return [1.0 if at(signals.get("RetractedSensor"), 0) is True and at(signals.get("ValveCommand"), 0) is True
            else 0.0]


class Check:
    """A fitted check: `p_values(rows)` gives each row's conformal outlier p-value against the known causes."""

    def __init__(self, points, grid, calibration, alpha=ALPHA, version=None):
        from sklearn.neighbors import NearestNeighbors
        import numpy as np
        self.grid, self.alpha = np.asarray(grid), alpha
        self.points = np.asarray(points)
        self.calibration = np.sort(np.asarray(calibration))
        self.neighbours = NearestNeighbors(n_neighbors=min(K, len(self.points))).fit(self.points)
        self.version = version or hashlib.sha256(
            self.points.tobytes() + self.calibration.tobytes()).hexdigest()[:12]

    def transform(self, rows):
        return _transform(rows, self.grid)

    @classmethod
    def fit(cls, fit_rows, calibration_rows, alpha=ALPHA):
        """Fit on the known causes' fit incidents (the last len(EXTRA) columns are the station state), calibrate on
        their calibration incidents."""
        import numpy as np
        import warnings
        fit_rows = np.asarray(fit_rows, dtype=float)
        with warnings.catch_warnings():  # a number no fit incident reported: all-NaN quantiles, shown as 0.5
            warnings.simplefilter("ignore", RuntimeWarning)
            grid = np.nanquantile(fit_rows[:, :-len(EXTRA)], np.linspace(0, 1, QUANTILES), axis=0)
        draft = cls(_transform(fit_rows, grid), grid, [0.0], alpha)
        return cls(draft.points, grid, draft.scores(calibration_rows), alpha)

    def scores(self, rows):
        # k-distance: how far the K-th nearest fit incident is (the usual kNN outlier score).
        distances, _ = self.neighbours.kneighbors(self.transform(rows))
        return distances.max(axis=1)

    def p_values(self, rows):
        scores = self.scores(rows)
        return outlier_p(self.calibration, scores), scores

    def flag(self, p_value):
        return bool(p_value < self.alpha)

    def save(self, directory):
        import numpy as np
        np.savez(Path(directory) / FILE, points=self.points, grid=self.grid, calibration=self.calibration)

    @classmethod
    def load(cls, directory, alpha=ALPHA, version=None):
        import numpy as np
        with np.load(Path(directory) / FILE) as data:
            return cls(data["points"], data["grid"], data["calibration"], alpha, version)


def outlier_p(calibration, scores):
    """Conformal outlier p-values: the share of calibration scores at least as high, (1 + count) / (n + 1)."""
    import numpy as np
    calibration = np.sort(np.asarray(calibration))
    at_least = len(calibration) - np.searchsorted(calibration, np.asarray(scores) - 1e-12, side="left")
    return (1 + at_least) / (1 + len(calibration))


class Baseline:
    """The simple baseline the check is scored against: unfamiliar if the classifier's top probability is below a
    threshold. The threshold is calibrated the same way, on the same calibration incidents, at the same `ALPHA`."""
    RULE = "Unfamiliar if the top cause probability is below a threshold (calibrated at the same 1%)"

    def __init__(self, calibration_top, alpha=ALPHA):
        import numpy as np
        self.calibration, self.alpha = np.sort(1 - np.asarray(calibration_top, dtype=float)), alpha

    def p_values(self, top):
        import numpy as np
        return outlier_p(self.calibration, 1 - np.asarray(top, dtype=float))

    def threshold(self):
        """The top probability below which an incident is flagged (None when the calibration set is too small)."""
        k = math.ceil(self.alpha * (len(self.calibration) + 1)) - 2  # flagged when at most k scores are as high
        return None if k < 0 else round(float(1 - self.calibration[::-1][k]), 4)


def wilson(count, n, z=1.96):
    """95% Wilson score interval for a share, in percent, or None for no incidents."""
    if not n:
        return None
    share = count / n
    middle = (share + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(share * (1 - share) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [round(100 * max(0.0, middle - half), 1), round(100 * min(1.0, middle + half), 1)]


def measure(known_p, unfamiliar_p, alpha=ALPHA):
    """Held-out measures: false unfamiliar flags on known causes, unfamiliar catches on the unfamiliar fault, each
    with its 95% interval."""
    known = sum(bool(p < alpha) for p in known_p)
    caught = sum(bool(p < alpha) for p in unfamiliar_p)
    n, m = len(known_p), len(unfamiliar_p)
    return {"alpha": alpha, "known_incidents": n, "unfamiliar_incidents": m,
            "false_flags": round(100 * known / n, 1) if n else None, "false_flags_ci": wilson(known, n),
            "caught": round(100 * caught / m, 1) if m else None, "caught_ci": wilson(caught, m)}


def view(payload):
    """The unfamiliar-pattern part of a likely-causes view, as shown."""
    check = payload.get("unfamiliar")
    if check is None:
        return None
    flag = check["flag"]
    text = (f"The evidence fits no known cause (outlier p-value {check['p_value']:.3f}, not a probability: the "
            f"share of known-cause calibration incidents at least this far out, below {check['alpha']}). "
            "Embodiq has no basis to name a cause; it does not mean the cause is new." if flag else
            "The evidence resembles the known causes' training incidents.")
    return {"flag": flag, "label": LABEL if flag else None, "text": text, "p_value": check["p_value"],
            "alpha": check["alpha"], "distance": check["distance"], "model": check["model"],
            "baseline": check.get("baseline"), "inference": TITLE}


def first_checks(procedures):
    """The approved generic first-checks SOP (tagged `{"first_checks": true}`, the same one the incident explanation's
    tag lookup falls back to) among an incident's applicable procedures, with its steps, or None."""
    from .procedures import FIRST_CHECKS, tagged
    item = tagged(procedures or (), FIRST_CHECKS)
    return item and {"id": item["id"], "version": item["version"], "title": item["title"],
                     "language": item.get("language"), "source": item["source"], "steps": item["steps"]}


def card(check, measures, baseline=None):
    return {"id": MODEL_ID, "title": TITLE, "version": check.version, "k": K, "alpha": check.alpha,
            "features_extra": list(EXTRA), "calibration_incidents": int(len(check.calibration)),
            "measures": measures, "baseline": baseline, "file": FILE}


def _transform(rows, grid):
    """Numbers to their fit-incident quantile (0 to 1) plus missing indicators; the station state times WEIGHT."""
    import numpy as np
    rows = np.asarray(rows, dtype=float)
    numbers, state = rows[:, :-len(EXTRA)], rows[:, -len(EXTRA):]
    levels = np.linspace(0, 1, len(grid))
    quantiles = np.column_stack([
        np.interp(numbers[:, j], grid[:, j], levels) if np.isfinite(grid[:, j]).all() else np.full(len(rows), 0.5)
        for j in range(numbers.shape[1])])
    missing = np.isnan(numbers)
    return np.hstack([np.where(missing, 0.0, quantiles), missing.astype(float), WEIGHT * np.nan_to_num(state)])
