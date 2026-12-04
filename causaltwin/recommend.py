"""Smallest intervention that brings fault risk under a target.

Effort of a plan = sum over moved levers of cost x |relative change in %|. The
search is exhaustive on a grid (single levers, then pairs of the most efficient
levers), refined by bisection, so the answer is the cheapest move the twin knows
of rather than whatever a gradient happened to find.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .schema import ACTIONABLE, BY_NAME
from .twin import Twin

GRID = 33


@dataclass
class Plan:
    moves: dict[str, float]               # var -> new value
    risk: float
    effort: float
    meets_target: bool
    ci: tuple[float, float] | None = None
    verified: float | None = None
    detail: list[dict] = field(default_factory=list)


def _effort(moves, current):
    return float(sum(BY_NAME[k].cost * abs(v - current[k]) / max(abs(current[k]), 1e-9) * 100
                     for k, v in moves.items()))


def _grid(var, current):
    lo, hi = BY_NAME[var].bounds
    vals = np.linspace(lo, hi, GRID)
    return np.unique(np.append(vals, np.clip(current[var], lo, hi)))


def _round(var, x):
    step = {"feed_rate": 5, "fan_speed": 1, "load": 0.5, "humidity": 0.5,
            "acoustic_level": 0.5}.get(var, 0.1)
    return float(np.round(x / step) * step)


def recommend(twin: Twin, history: np.ndarray, current: dict, target: float,
              horizon: int = 60, paths: int = 160, seed: int = 0, max_plans: int = 3):
    levers = [v.name for v in ACTIONABLE]
    base = float(twin.risk(history, [{}], horizon, paths, seed)[0])
    if base <= target:
        return base, [], [], [], {}

    # 1) single levers on a grid
    scen, owner = [], []
    for v in levers:
        for x in _grid(v, current):
            scen.append({v: float(x)})
            owner.append(v)
    risks = twin.risk(history, scen, horizon, paths, seed)

    singles, response = [], {}
    for v in levers:
        idx = [k for k, o in enumerate(owner) if o == v]
        xs = np.array([scen[k][v] for k in idx])
        rs = risks[idx]
        response[v] = {"x": xs.round(3).tolist(), "risk": rs.round(4).tolist()}
        ok = [k for k in range(len(xs)) if rs[k] <= target]
        if ok:
            k = min(ok, key=lambda k: abs(xs[k] - current[v]))
            x = _bisect(twin, history, v, current[v], xs[k], target, horizon, paths, seed)
        else:
            x = xs[int(np.argmin(rs))]
        x = _round(v, x)
        r = float(twin.risk(history, [{v: x}], horizon, paths, seed)[0])
        singles.append(Plan({v: x}, r, _effort({v: x}, current), r <= target))

    # 2) pairs of the most efficient levers (risk drop per unit effort)
    eff = sorted((p for p in singles if p.effort > 0 and base - p.risk > 0.005),
                 key=lambda p: -(base - p.risk) / p.effort)
    pairs = []
    top = [list(p.moves)[0] for p in eff[:3]]
    for a in range(len(top)):
        for b in range(a + 1, len(top)):
            va, vb = top[a], top[b]
            ga, gb = _toward(va, current, singles), _toward(vb, current, singles)
            sc = [{va: float(x), vb: float(y)} for x in ga for y in gb]
            rr = twin.risk(history, sc, horizon, paths, seed)
            cands = [(s, r) for s, r in zip(sc, rr) if r <= target]
            if cands:
                s, r = min(cands, key=lambda c: _effort(c[0], current))
                s = {k: _round(k, v) for k, v in s.items()}
                pairs.append(Plan(s, float(r), _effort(s, current), True))

    plans = sorted(singles + pairs, key=lambda p: (not p.meets_target, p.effort if p.meets_target else p.risk))
    seen, out = set(), []
    for p in plans:
        key = tuple(sorted(p.moves))
        if key in seen or (p.meets_target is False and out):
            continue
        seen.add(key)
        out.append(p)
        if len(out) == max_plans:
            break
    for p in out:
        p.detail = [{"var": k, "from": round(current[k], 3), "to": v,
                     "pct": round((v - current[k]) / current[k] * 100, 1),
                     "lever": BY_NAME[k].lever} for k, v in p.moves.items()]
    no_effect = [p for p in singles if base - p.risk < 0.01]
    return base, out, singles, no_effect, response


def _toward(var, current, singles):
    """9 values from current towards (and a bit past) the single-lever answer."""
    p = next(s for s in singles if var in s.moves)
    lo, hi = BY_NAME[var].bounds
    end = current[var] + 1.3 * (p.moves[var] - current[var])
    return np.clip(np.linspace(current[var], end, 9)[1:], lo, hi)


def _bisect(twin, history, var, x0, x1, target, horizon, paths, seed, iters=7):
    """x1 meets the target, x0 (current) does not; shrink toward the smallest move."""
    a, b = x0, x1
    for _ in range(iters):
        m = (a + b) / 2
        if twin.risk(history, [{var: m}], horizon, paths, seed)[0] <= target:
            b = m
        else:
            a = m
    return b
