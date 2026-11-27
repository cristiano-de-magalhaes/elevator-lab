"""Summary statistics over Monte Carlo replications (numpy only, no scipy)."""

from __future__ import annotations

import math

import numpy as np

# two-sided 95 % Student t critical values, df = 1..30
_T95 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160,
        2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056,
        2.052, 2.048, 2.045, 2.042]


def t95(df: int) -> float:
    if df < 1:
        return float("nan")
    if df <= 30:
        return _T95[df - 1]
    if df <= 60:
        return 2.042 + (2.000 - 2.042) * (df - 30) / 30
    if df <= 120:
        return 2.000 + (1.980 - 2.000) * (df - 60) / 60
    return 1.96


def summarize(values) -> dict:
    """mean, sd, 95 % confidence interval of the mean, min, max over non-missing values."""
    vals = [float(v) for v in values if v is not None and not (isinstance(v, float) and math.isnan(v))]
    n = len(vals)
    if n == 0:
        return {"n": 0, "mean": None, "sd": None, "ci_low": None, "ci_high": None, "min": None, "max": None}
    a = np.asarray(vals)
    mean = float(a.mean())
    sd = float(a.std(ddof=1)) if n > 1 else 0.0
    half = t95(n - 1) * sd / math.sqrt(n) if n > 1 else float("nan")
    r = lambda x: None if x is None or math.isnan(x) else round(x, 4)
    return {"n": n, "mean": r(mean), "sd": r(sd), "ci_low": r(mean - half), "ci_high": r(mean + half),
            "min": r(float(a.min())), "max": r(float(a.max()))}


def paired_difference(a, b) -> dict:
    """b - a over the same replications (common random numbers => much tighter than unpaired)."""
    pairs = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    out = summarize([y - x for x, y in pairs])
    lo, hi = out["ci_low"], out["ci_high"]
    out["significant"] = bool(lo is not None and hi is not None and (lo > 0 or hi < 0))
    out["wins"] = sum(1 for x, y in pairs if y > x)
    out["losses"] = sum(1 for x, y in pairs if y < x)
    return out
