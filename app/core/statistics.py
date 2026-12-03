"""Descriptive statistics used by NetMetrics.

summarize(values) -> n, min, max, mean, median, stddev (sample, n-1) and p95 (nearest rank).
Not every statistic is meaningful for every measurement; pass `fields` to keep only the
applicable ones (the others are returned as None), following the blueprint's matrix.
"""
from __future__ import annotations

import math
import statistics as _st
from typing import Iterable, Optional, Sequence

ALL_FIELDS = ("n", "min", "max", "mean", "median", "stddev", "p95")


def percentile_nearest_rank(sorted_values: Sequence[float], pct: int) -> float:
    """Nearest-rank percentile: the value at rank ceil(pct/100 * n) of the sorted data."""
    n = len(sorted_values)
    if n == 0:
        raise ValueError("percentile of empty data")
    rank = (pct * n + 99) // 100          # integer ceil, avoids 0.95*20 = 18.999... issues
    return float(sorted_values[max(rank, 1) - 1])


def summarize(values: Iterable[Optional[float]], fields: Sequence[str] = ALL_FIELDS) -> Optional[dict]:
    data = sorted(float(v) for v in values if v is not None and not math.isnan(v))
    n = len(data)
    if n == 0:
        return None
    full = {
        "n": n,
        "min": data[0],
        "max": data[-1],
        "mean": _st.fmean(data),
        "median": float(_st.median(data)),
        "stddev": _st.stdev(data) if n > 1 else None,
        "p95": percentile_nearest_rank(data, 95),
    }
    return {k: (full[k] if k in fields or k == "n" else None) for k in ALL_FIELDS}
