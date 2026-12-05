"""Causal digital twin: a structural causal model fitted on the discovered graph.

Every node gets a mechanism  x_j(t) = f_j(parents_j(t-1..t-L)) + e_j  with f_j linear
(continuous nodes) or logistic (the fault target, which emits a per-minute hazard).
Because mechanisms only read the past, a forward rollout is a plain loop over time
and an intervention do(X=x) is literally "overwrite X every step". That is the
whole point: the twin answers interventional questions, a classifier cannot.

Risk = P(at least one fault in the horizon) = 1 - prod_t (1 - h_t), averaged over
Monte-Carlo noise paths. Scenarios are batched along the path axis and share
random numbers, so differences between scenarios are not drowned in MC noise.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .discovery import CausalGraph, _logit_ll
from .schema import BY_NAME, TARGET


@dataclass
class Mechanism:
    target: str
    parents: list[str]
    mu: np.ndarray
    sd: np.ndarray
    w: np.ndarray      # weights on standardised features, intercept first
    sigma: float       # residual std (0 for the target)
    r2: float          # holdout fit (R2, or AUC for the target)

    def lag_coefs(self, L):
        """Raw-unit coefficients per parent: {parent: array over lags 1..L}."""
        w = self.w[1:] / self.sd
        return {p: w[k * L:(k + 1) * L] for k, p in enumerate(self.parents)}


def _features(X, cols, L, idx):
    """Rows idx of the lagged design for parent columns `cols` (lags 1..L)."""
    if not cols:
        return np.zeros((len(idx), 0))
    return np.column_stack([X[idx - tau, c] for c in cols for tau in range(1, L + 1)])


class Twin:
    def __init__(self, graph: CausalGraph, L: int | None = None, ridge: float = 1e-3):
        self.graph, self.names = graph, list(graph.variables)
        self.L = L or graph.meta.get("max_lag", 2)
        self.ridge = ridge
        self.mech: dict[str, Mechanism] = {}

    # ------------------------------------------------------------------ fit
    def fit(self, X: np.ndarray, rows: np.ndarray | None = None, holdout: float = 0.2):
        L, T = self.L, len(X)
        idx_all = np.arange(L, T)
        idx = idx_all if rows is None else idx_all[rows]
        for name in self.names:
            role = BY_NAME[name].role if name in BY_NAME else "state"
            if role in ("setpoint", "clock"):
                continue
            self.fit_node(name, X, idx, self.graph.parents(name), holdout)
        return self

    def fit_node(self, name: str, X: np.ndarray, idx: np.ndarray, parents: list[str], holdout: float = 0.2):
        """Fit one mechanism on rows idx (each row needs L rows of history before it)."""
        L, j = self.L, self.names.index(name)
        cut = int(len(idx) * (1 - holdout))
        cols = [self.names.index(p) for p in parents]
        F = _features(X, cols, L, idx)
        y = X[idx, j]
        mu, sd = F.mean(0), np.where(F.std(0) > 0, F.std(0), 1.0)
        A = np.column_stack([np.ones(len(F)), (F - mu) / sd])
        if name == TARGET:
            _, w = _logit_ll(A, y)
            score = _auc(A[cut:] @ _logit_ll(A[:cut], y[:cut])[1], y[cut:]) if cut < len(y) - 10 else float("nan")
            sigma = 0.0
        else:
            w = _ridge(A, y, self.ridge)
            if cut < len(y) - 10:
                w_tr = _ridge(A[:cut], y[:cut], self.ridge)
                score = 1 - (y[cut:] - A[cut:] @ w_tr).var() / max(y[cut:].var(), 1e-12)
            else:
                score = float("nan")
            sigma = float(np.std(y - A @ w))
        self.mech[name] = Mechanism(name, list(parents), mu, sd, w, sigma, float(score))

    def update_node(self, name: str, X: np.ndarray, prior: Mechanism,
                    scale: dict[str, float] | None = None, jitter: dict[str, float] | None = None,
                    rows: np.ndarray | None = None, rng=None, halflife: float | None = None):
        """Re-level one mechanism on post-change data.

        Slopes come from the prior (optionally rescaled per parent by an experiment, or
        jittered to express that they are unverified since the change); the intercept and
        noise level are re-estimated on the post-change rows. A level shift is identifiable
        from a few minutes of data, a slope is not until the lever has been moved. With a
        half-life the level tracks the recent operating point: while a slope is unverified, a
        level averaged over hours is biased wherever the lever has since moved."""
        L = self.L
        idx = np.arange(L, len(X)) if rows is None else rows
        cols = [self.names.index(p) for p in prior.parents]
        A = (_features(X, cols, L, idx) - prior.mu) / prior.sd
        y = X[idx, self.names.index(name)]
        w = prior.w.copy()
        for k, p in enumerate(prior.parents):
            sl = slice(1 + k * L, 1 + (k + 1) * L)
            f = (scale or {}).get(p, 1.0)
            if jitter and p in jitter and rng is not None:
                f *= 1 + jitter[p] * rng.standard_normal()
            w[sl] *= f
        res = y - A @ w[1:]
        if halflife:
            wt = 0.5 ** ((len(res) - 1 - np.arange(len(res))) / halflife)
            w[0] = float(np.sum(wt * res) / wt.sum())
        else:
            w[0] = float(res.mean())
        sigma = float(res.std()) if len(y) > 5 else prior.sigma
        self.mech[name] = Mechanism(name, list(prior.parents), prior.mu, prior.sd, w,
                                    max(sigma, 0.5 * prior.sigma), float("nan"))

    def residuals(self, X: np.ndarray, name: str) -> np.ndarray:
        """One-step-ahead standardised residuals of a node on data X (drift monitor)."""
        m = self.mech[name]
        idx = np.arange(self.L, len(X))
        F = _features(X, [self.names.index(p) for p in m.parents], self.L, idx)
        pred = np.column_stack([np.ones(len(F)), (F - m.mu) / m.sd]) @ m.w
        return (X[idx, self.names.index(name)] - pred) / max(m.sigma, 1e-9)

    # -------------------------------------------------------------- rollout
    def risk(self, history, scenarios, horizon=60, paths=200, seed=0) -> np.ndarray:
        """P(fault within horizon) per scenario."""
        return self.simulate(history, scenarios, horizon, paths, seed)[0]

    def simulate(self, history: np.ndarray, scenarios: list[dict], horizon: int = 60,
                 paths: int = 200, seed: int = 0, schedule=None):
        """history: last >= L rows of X. scenarios: list of {var: value} (do-interventions).
        schedule: optional h -> {var: value}, a time-varying do() applied on top (experiments).
        Returns (risk per scenario, mean trajectory (S, horizon, d))."""
        S, L, d = len(scenarios), self.L, len(self.names)
        rng = np.random.default_rng(seed)
        buf = np.repeat(history[-L:][None], S * paths, axis=0).astype(float)  # (N, L, d), last row = t-1
        do = np.full((S, d), np.nan)
        for s, sc in enumerate(scenarios):
            for k, v in sc.items():
                do[s, self.names.index(k)] = v
        do = np.repeat(do, paths, axis=0)
        noise = rng.standard_normal((horizon, paths, d))  # common random numbers across scenarios
        surv = np.ones(S * paths)
        tgt = self.names.index(TARGET)
        clock = [j for j, n in enumerate(self.names) if BY_NAME.get(n) and BY_NAME[n].role == "clock"]
        traj = np.empty((horizon, S, d))
        for h in range(horizon):
            new = buf[:, -1, :].copy()          # setpoints persist
            for j, name in enumerate(self.names):
                m = self.mech.get(name)
                if m is None:
                    continue
                cols = [self.names.index(p) for p in m.parents]
                F = np.concatenate([buf[:, L - tau, c][:, None] for c in cols for tau in range(1, L + 1)],
                                   axis=1) if cols else np.zeros((len(buf), 0))
                eta = m.w[0] + ((F - m.mu) / m.sd) @ m.w[1:]
                if name == TARGET:
                    hz = 1 / (1 + np.exp(-np.clip(eta, -30, 30)))
                    surv *= 1 - hz
                    new[:, j] = hz
                else:
                    new[:, j] = eta + m.sigma * np.tile(noise[h, :, j], S)
            for j in clock:
                new[:, j] = buf[:, -1, j] + 1 / 60
            pinned = ~np.isnan(do)
            new[pinned] = do[pinned]
            if schedule is not None:
                for k, v in schedule(h).items():
                    new[:, self.names.index(k)] = v
            buf = np.concatenate([buf[:, 1:], new[:, None]], axis=1)
            traj[h] = new.reshape(S, paths, d).mean(axis=1)
        return 1 - surv.reshape(S, paths).mean(axis=1), traj.transpose(1, 0, 2)

    # --------------------------------------------------------- explanation
    def long_run_gain(self, src: str, dst: str) -> float:
        """Steady-state effect of a unit step in src on dst through the direct edge only."""
        m = self.mech.get(dst)
        return mech_gain(m, src, self.L) if m is not None else 0.0


def mech_gain(m: Mechanism, src: str, L: int) -> float:
    if src not in m.parents:
        return 0.0
    c = m.lag_coefs(L)
    if m.target == TARGET:
        return float(c[src].sum())              # logit units, no dynamics
    ar = c[m.target].sum() if m.target in c else 0.0
    return float(c[src].sum() / max(1 - ar, 1e-3))


class TwinEnsemble:
    """Bootstrap twins on one graph: spread of their answers is the effect uncertainty."""

    def __init__(self, graph: CausalGraph, X: np.ndarray, k: int = 8, block: int = 240, seed: int = 0):
        self.main = Twin(graph).fit(X)
        rng = np.random.default_rng(seed)
        n = len(X) - self.main.L
        self.members = []
        for _ in range(k):
            starts = rng.integers(0, max(n - block, 1), size=int(np.ceil(n / block)))
            rows = np.concatenate([np.arange(s, min(s + block, n)) for s in starts])[:n]
            self.members.append(Twin(graph).fit(X, rows=np.sort(rows), holdout=0.0))

    def risk_ci(self, history, scenarios, horizon=60, paths=150, seed=0, q=(5, 95)):
        R = np.stack([t.risk(history, scenarios, horizon, paths, seed) for t in self.members])
        mean = self.main.risk(history, scenarios, horizon, paths * 2, seed)
        return mean, np.percentile(R, q[0], axis=0), np.percentile(R, q[1], axis=0)


def _ridge(A, y, lam):
    G = A.T @ A
    reg = lam * len(A) * np.eye(A.shape[1])
    reg[0, 0] = 0
    return np.linalg.solve(G + reg, A.T @ y)


def _auc(score, y):
    pos, neg = score[y > 0.5], score[y < 0.5]
    if len(pos) == 0 or len(neg) == 0:
        return float("nan")
    ranks = np.argsort(np.argsort(np.concatenate([pos, neg]))) + 1
    return float((ranks[: len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))
