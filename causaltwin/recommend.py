"""Smallest intervention that brings fault risk under a target.

Effort of a plan = sum over moved levers of cost x |relative change in %|.

1. Every actionable lever alone, on a grid across its limits, refined by bisection.
2. Combinations (pairs, then triples if nothing has met the target yet) of the most
   efficient levers, each swept from its current value toward the limit on its
   helpful side.
3. The cheapest combination that meets the target is shrunk by bisection along its
   own direction, so the answer is the smallest proportional move that still works.

Plans aim MARGIN below the target, so the twin's own error does not put half of them
just over the line.

All candidates of a stage are scored in one batched rollout with common random
numbers, so comparisons between plans are not noise.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations, product

import numpy as np

from .schema import ACTIONABLE, BY_NAME
from .twin import Twin

GRID = 33
MARGIN = 0.015   # plan to target - 1.5 pt: about the twin's typical error on a plan (set on dev plants)
STEP = {"feed_rate": 5, "fan_speed": 1, "load": 0.5, "humidity": 0.5, "acoustic_level": 0.5}


@dataclass
class Plan:
    moves: dict[str, float]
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
    return np.unique(np.append(np.linspace(lo, hi, GRID), np.clip(current[var], lo, hi)))


def _round(var, x):
    s = STEP.get(var, 0.1)
    lo, hi = BY_NAME[var].bounds
    return float(np.clip(np.round(x / s) * s, lo, hi))


def _rounded(moves, current):
    out = {k: _round(k, v) for k, v in moves.items()}
    return {k: v for k, v in out.items() if abs(v - current[k]) > 1e-9}


def recommend(twin: Twin, history: np.ndarray, current: dict, target: float,
              horizon: int = 60, paths: int = 160, seed: int = 0, max_plans: int = 3,
              margin: float = MARGIN, fixed: dict | None = None):
    """fixed: settings the operator already committed to. They stay held in every scenario and
    count as the current value of their lever (a plan may move them again)."""
    fixed = fixed or {}
    current = {**current, **fixed}
    R = lambda scen: twin.risk(history, [{**fixed, **s} for s in scen], horizon, paths, seed)
    levers = [v.name for v in ACTIONABLE]
    base = float(R([{}])[0])
    if base <= target:
        return base, [], [], [], {}
    target = max(target - margin, target / 2)     # aim inside the target, not on its edge

    # 1) single levers
    scen, owner = [], []
    for v in levers:
        for x in _grid(v, current):
            scen.append({v: float(x)})
            owner.append(v)
    risks = R(scen)
    singles, response, direction = [], {}, {}
    for v in levers:
        idx = [k for k, o in enumerate(owner) if o == v]
        xs, rs = np.array([scen[k][v] for k in idx]), risks[idx]
        response[v] = {"x": xs.round(3).tolist(), "risk": rs.round(4).tolist()}
        best = xs[int(np.argmin(rs))]
        direction[v] = np.sign(best - current[v])
        ok = [k for k in range(len(xs)) if rs[k] <= target]
        if ok:
            k = min(ok, key=lambda k: abs(xs[k] - current[v]))
            x = _shrink(R, {v: xs[k]}, current, target)
        else:
            x = {v: best}
        x = _rounded(x, current) or {v: _round(v, best)}
        r = float(R([x])[0])
        singles.append(Plan(x, r, _effort(x, current), r <= target))

    # 2) combinations of the most efficient levers, swept toward their helpful limit
    useful = sorted((p for p in singles if base - p.risk > 0.005 and p.effort > 0),
                    key=lambda p: -(base - p.risk) / p.effort)
    top = [next(iter(p.moves)) for p in useful[:4]]
    combos = []
    for size, steps in ((2, 8), (3, 5)):
        if size == 3 and any(p.meets_target for p in singles + combos):
            break
        for group in combinations(top, size):
            axes = []
            for v in group:
                lo, hi = BY_NAME[v].bounds
                end = hi if direction[v] > 0 else lo
                axes.append(current[v] + (end - current[v]) * np.linspace(0, 1, steps + 1)[1:])
            sc = [dict(zip(group, map(float, vals))) for vals in product(*axes)]
            rr = R(sc)
            hits = [(s, r) for s, r in zip(sc, rr) if r <= target]
            if hits:
                s, _ = min(hits, key=lambda c: _effort(c[0], current))
                s = _rounded(_shrink(R, s, current, target), current)
            else:
                s = _rounded(sc[int(np.argmin(rr))], current)
            if s:
                s = _prune(R, s, current, target)
                r = float(R([s])[0])
                combos.append(Plan(s, r, _effort(s, current), r <= target))

    plans = sorted(singles + combos, key=lambda p: (not p.meets_target, p.effort if p.meets_target else p.risk))
    seen, out = set(), []
    for p in plans:
        key = tuple(sorted(p.moves))
        if key in seen or (not p.meets_target and out):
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


def _prune(R, moves, current, target, tiny=2.0):
    """Drop levers moved by less than `tiny` % when the plan still works without them."""
    for k in sorted(moves, key=lambda k: abs(moves[k] - current[k]) / max(abs(current[k]), 1e-9)):
        if len(moves) == 1 or abs(moves[k] - current[k]) / max(abs(current[k]), 1e-9) * 100 >= tiny:
            continue
        rest = {j: v for j, v in moves.items() if j != k}
        if R([rest])[0] <= target or R([rest])[0] <= R([moves])[0] + 1e-3:
            moves = rest
    return moves


def _shrink(R, moves, current, target, iters=8):
    """Smallest fraction t of the move (current -> moves) that still meets the target."""
    a, b = 0.0, 1.0
    at = lambda t: {k: current[k] + t * (v - current[k]) for k, v in moves.items()}
    for _ in range(iters):
        m = (a + b) / 2
        if R([at(m)])[0] <= target:
            b = m
        else:
            a = m
    return at(b)
