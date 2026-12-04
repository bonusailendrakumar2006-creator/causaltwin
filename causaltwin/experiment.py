"""Interventional confirmation by switchback experiment.

Observational discovery proposes edges; a switchback test on the machine settles
them. The lever alternates between +delta and -delta in fixed periods (a standard
design in process plants and A/B-tested platforms), and every sensor's settled
mean is compared across the two arms. A variable that moves is a confirmed
descendant of the lever; one that does not is causally inert to it, whatever its
correlation said.

In this repository the "machine" is a fork of the simulated line. On a real asset
the same function drives the setpoint through the PLC during a planned window.
"""
from __future__ import annotations

import numpy as np
from scipy.stats import ttest_ind

from .plant import Plant, TAGS


def switchback(plant: Plant, var: str, delta: float = 0.10, period: int = 30,
               periods: int = 16, settle: int = 12, seed: int = 0):
    lab = plant.fork(1, seed)
    base = float(lab.s[var][0])
    arms = {+1: {n: [] for n in TAGS}, -1: {n: [] for n in TAGS}}
    for k in range(periods):
        sign = 1 if k % 2 == 0 else -1
        do = {var: base * (1 + sign * delta)}
        acc = {n: [] for n in TAGS}
        for m in range(period):
            lab._tick(do)
            if m >= settle:
                for n in TAGS:
                    acc[n].append(float(lab.s[n][0]))
        for n in TAGS:
            arms[sign][n].append(np.mean(acc[n]))
    out = {}
    for n in TAGS:
        if n == var:
            continue
        hi, lo = np.array(arms[+1][n]), np.array(arms[-1][n])
        p = float(ttest_ind(hi, lo, equal_var=False).pvalue)
        out[n] = {"effect": float(hi.mean() - lo.mean()), "p": p, "moved": p < 0.01}
    return {"var": var, "delta": delta, "minutes": period * periods, "base": base, "effects": out}
