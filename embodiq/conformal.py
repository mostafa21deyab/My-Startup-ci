"""The class-conditional conformal wrapper every likely-causes model shares (the likely causes at the fault report,
`likely_causes`, and at the early warning's open, `warning_causes`): hinge nonconformity, calibration per cause,
and each cause's p-value. A cause is listed at a confidence level when its p-value is at least 1 - that level."""


def nonconformity(probabilities):
    """Hinge nonconformity, 1 - p(cause), rounded to 0.01: near-certain incidents tie at 0, so a clear one is never
    left with an empty list. Coarser scores keep the conformal guarantee valid (only more conservative)."""
    import numpy as np
    return np.round(1 - probabilities, 2)


def calibrated(alphas, labels):
    """The wrapper calibrated on held-out incidents: their nonconformity `alphas` (of their true cause), per cause
    `labels`."""
    from crepes import ConformalClassifier
    conformal = ConformalClassifier()
    conformal.fit(alphas, bins=labels)
    return conformal


def p_values(conformal, probabilities):
    """Class-conditional p-values of every cause learnt (columns in the order learnt), from a classifier's
    probabilities."""
    import numpy as np
    alphas = nonconformity(probabilities)
    return np.array([conformal.predict_p(alphas, np.full(len(alphas), index), smoothing=False)[:, index]
                     for index in range(probabilities.shape[1])]).T
