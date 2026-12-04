"""Align heterogeneous historian exports onto one regular grid.

Inputs are what plants actually hand over: a wide sensor log with mixed sample
rates and gaps, and a sparse event log (alarms, work orders). Events become
variables the causal search can reason about:

* `MAINTENANCE`   -> `service_age`  (hours since last service, a clock that resets)
* `SPINDLE_FAULT` -> `fault`        (0/1 per grid step, the failure target)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .plant import TAGS

TAG_TO_VAR = {tag: var for var, (tag, _, _) in TAGS.items()}
MAX_GAP = 10  # steps; longer gaps stay missing and those rows are dropped


def align(sensors: pd.DataFrame, events: pd.DataFrame, freq: str = "1min",
          service_age0: float | None = None) -> pd.DataFrame:
    df = (sensors.set_index("timestamp").sort_index()
          .rename(columns=TAG_TO_VAR)
          .resample(freq).mean())
    df = df.interpolate(limit=MAX_GAP, limit_area="inside").ffill(limit=MAX_GAP)

    ev = events.copy()
    ev["timestamp"] = pd.to_datetime(ev["timestamp"])
    ev["slot"] = ev["timestamp"].dt.floor(freq)
    step_h = pd.Timedelta(freq) / pd.Timedelta(hours=1)

    fault = pd.Series(0.0, index=df.index)
    hits = ev.loc[ev.event == "SPINDLE_FAULT", "slot"]
    fault.loc[fault.index.intersection(hits)] = 1.0
    df["fault"] = fault

    service = pd.Series(False, index=df.index)
    service.loc[service.index.intersection(ev.loc[ev.event == "MAINTENANCE", "slot"])] = True
    # Hours since last service; before the first service in the window we need an
    # anchor, which the CMMS provides (or we start counting from the window edge).
    block = service.cumsum()
    age = df.groupby(block).cumcount() * step_h
    first = block == 0
    age[first] += service_age0 if service_age0 is not None else 0.0
    df["service_age"] = age.astype(float)
    return df.dropna()


def time_to_event_label(fault: pd.Series, horizon: int) -> pd.Series:
    """1 if a fault occurs within the next `horizon` steps (used by the predictive baseline)."""
    f = fault.to_numpy()
    c = np.concatenate([[0], np.cumsum(f)])
    n = len(f)
    idx = np.arange(n)
    end = np.minimum(idx + 1 + horizon, n)
    return pd.Series((c[end] - c[np.minimum(idx + 1, n)]) > 0, index=fault.index).astype(int)
