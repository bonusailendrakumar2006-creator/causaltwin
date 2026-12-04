"""Time-lagged causal discovery: block-PCMCI.

Reference: Runge et al., "Detecting and quantifying causal associations in large
nonlinear time series datasets", Science Advances 5 (2019).

Plant signals are slow (thermal time constants of minutes), so X(t-1) and X(t-2)
are nearly collinear. Lag-wise PCMCI then conditions each lag on its twin and
throws both away. We test a variable's whole lag block X(t-1..t-L) at once:

  PC1  for target Y, prune candidate blocks that add nothing once the strongest
       other blocks are conditioned on. Leaves a small superset of parents.
  MCI  test block X -> Y conditioning on parents(Y) and parents(X). Conditioning on
       the driver's own causes removes the autocorrelation false positives that
       sink plain Granger tests on plant data.

Continuous targets use a partial F-test; the binary fault target uses a logistic
likelihood-ratio test (a linear test on a 1%-rate event is badly underpowered).
p-values are Benjamini-Hochberg corrected. Edge stability is the fraction of
block-bootstrap resamples in which the link survives.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.stats import chi2, f as f_dist


@dataclass
class Link:
    source: str
    target: str
    lag: int          # dominant lag inside the block
    r: float          # signed partial correlation of the block (sqrt partial R2)
    p: float          # FDR-adjusted
    stability: float = 1.0


@dataclass
class CausalGraph:
    variables: list[str]
    links: list[Link]
    n_samples: int
    meta: dict = field(default_factory=dict)

    def parents(self, target: str) -> list[str]:
        return [l.source for l in self.links if l.target == target]

    def edges(self, self_loops: bool = False) -> list[Link]:
        return [l for l in self.links if self_loops or l.source != l.target]

    def edge_set(self) -> set[tuple[str, str]]:
        return {(l.source, l.target) for l in self.edges()}


# --------------------------------------------------------------------- tests
def _ols_rss(A, y):
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    r = y - A @ coef
    return float(r @ r), coef


def _logit_ll(A, y, iters: int = 25, ridge: float = 1e-4):
    """Log-likelihood of a logistic fit by IRLS (Newton). Small ridge for separation."""
    w = np.zeros(A.shape[1])
    w[0] = np.log((y.mean() + 1e-6) / (1 - y.mean() + 1e-6))
    for _ in range(iters):
        eta = np.clip(A @ w, -30, 30)
        mu = 1 / (1 + np.exp(-eta))
        W = mu * (1 - mu) + 1e-9
        H = A.T @ (A * W[:, None]) + ridge * np.eye(A.shape[1])
        step = np.linalg.solve(H, A.T @ (y - mu) - ridge * w)
        w += step
        if np.max(np.abs(step)) < 1e-7:
            break
    eta = np.clip(A @ w, -30, 30)
    return float(np.sum(y * eta - np.log1p(np.exp(eta)))), w


def block_test(xb, y, Z, binary: bool):
    """Does block xb (n, L) add information about y given Z? Returns (signed r, p, dominant lag)."""
    n, L = xb.shape
    A0 = np.column_stack([np.ones(n)] + ([Z] if Z is not None and Z.size else []))
    A1 = np.column_stack([A0, xb])
    if binary:
        ll0, _ = _logit_ll(A0, y)
        ll1, w = _logit_ll(A1, y)
        stat = max(2 * (ll1 - ll0), 0.0)
        p = float(chi2.sf(stat, L))
        # Nagelkerke: Cox-Snell R2 rescaled by its ceiling, which is ~0.1 for a 1%-rate event.
        r2 = (1 - np.exp(-stat / n)) / max(1 - np.exp(2 * ll0 / n), 1e-12)
        beta = w[-L:]
    else:
        rss0, _ = _ols_rss(A0, y)
        rss1, coef = _ols_rss(A1, y)
        dof = max(n - A1.shape[1], 1)
        F = ((rss0 - rss1) / L) / max(rss1 / dof, 1e-12)
        p = float(f_dist.sf(max(F, 0.0), L, dof))
        r2 = max(rss0 - rss1, 0.0) / max(rss0, 1e-12)
        beta = coef[-L:]
    sign = 1.0 if beta.sum() >= 0 else -1.0
    return sign * float(np.sqrt(r2)), p, int(np.argmax(np.abs(beta))) + 1


class PCMCI:
    def __init__(self, max_lag: int = 2, pc_alpha: float = 0.1, alpha: float = 1e-4,
                 min_effect: float = 0.05, max_conds: int = 4, max_conds_px: int = 2):
        self.L, self.pc_alpha, self.alpha, self.min_effect = max_lag, pc_alpha, alpha, min_effect
        self.max_conds, self.max_conds_px = max_conds, max_conds_px

    def _design(self, X, is_bin):
        T, d = X.shape
        L = self.L
        Xs = (X - X.mean(0)) / np.where(X.std(0) > 0, X.std(0), 1)
        y = np.where(is_bin, X, Xs)[L:]                               # (n, d) at t; binary kept 0/1
        blocks = np.stack([Xs[L - tau: T - tau] for tau in range(1, L + 1)], axis=2)  # (n, d, L)
        return y, blocks

    @staticmethod
    def _Z(blocks, rows, conds):
        return (np.concatenate([blocks[rows, c, :] for c in conds], axis=1) if conds else None)

    def _pc1(self, y, blocks, rows, j, binary):
        d = blocks.shape[1]
        parents = list(range(d))
        strength = {c: np.inf for c in parents}
        for q in range(self.max_conds + 1):
            if len(parents) - 1 < q:
                break
            drop = []
            for c in parents:
                conds = [o for o in parents if o != c][:q]
                r, p, _ = block_test(blocks[rows, c, :], y[rows, j], self._Z(blocks, rows, conds), binary)
                strength[c] = min(strength[c], abs(r))
                if p > self.pc_alpha:
                    drop.append(c)
            parents = sorted((c for c in parents if c not in drop), key=lambda c: -strength[c])
        return parents

    def fit(self, X: np.ndarray, names: list[str], rows=None, binary: tuple[str, ...] = (),
            exogenous: tuple[str, ...] = ()) -> CausalGraph:
        """`exogenous`: variables with no inbound links except their own past (clocks, weather)."""
        is_bin = np.array([v in binary for v in names])
        y, blocks = self._design(X, is_bin)
        n, d, _ = blocks.shape
        rows = np.arange(n) if rows is None else rows
        exo = {names.index(v) for v in exogenous if v in names}

        P = {}
        for j in range(d):
            P[j] = [j] if j in exo else self._pc1(y, blocks, rows, j, is_bin[j])

        tests = []
        for j in range(d):
            cands = [j] if j in exo else range(d)
            for i in cands:
                conds = [c for c in P[j] if c != i][: self.max_conds]
                conds += [c for c in P[i][: self.max_conds_px] if c not in conds and c != i]
                r, p, lag = block_test(blocks[rows, i, :], y[rows, j], self._Z(blocks, rows, conds), is_bin[j])
                tests.append((i, j, lag, r, p))

        p_adj = _bh([t[4] for t in tests])
        links = [Link(names[i], names[j], lag, round(r, 4), float(pa))
                 for (i, j, lag, r, _), pa in zip(tests, p_adj)
                 if pa < self.alpha and (abs(r) >= self.min_effect or i == j)]
        return CausalGraph(list(names), links, len(rows),
                           meta={"max_lag": self.L, "alpha": self.alpha, "pc_alpha": self.pc_alpha,
                                 "min_effect": self.min_effect, "n_tests": len(tests)})

    def fit_with_stability(self, X, names, n_boot: int = 10, block: int = 240, seed: int = 0,
                           **kw) -> CausalGraph:
        base = self.fit(X, names, **kw)
        if n_boot <= 0:
            return base
        rng = np.random.default_rng(seed)
        n = X.shape[0] - self.L
        counts: dict[tuple, int] = {}
        for _ in range(n_boot):
            starts = rng.integers(0, max(n - block, 1), size=int(np.ceil(n / block)))
            rows = np.concatenate([np.arange(s, min(s + block, n)) for s in starts])[:n]
            for l in self.fit(X, names, rows=rows, **kw).links:
                counts[(l.source, l.target)] = counts.get((l.source, l.target), 0) + 1
        for l in base.links:
            l.stability = round(counts.get((l.source, l.target), 0) / n_boot, 2)
        base.meta["n_boot"] = n_boot
        return base


def _bh(p):
    p = np.asarray(p, float)
    m = len(p)
    order = np.argsort(p)
    ranked = np.minimum.accumulate((p[order] * m / np.arange(1, m + 1))[::-1])[::-1]
    out = np.empty(m)
    out[order] = np.clip(ranked, 0, 1)
    return out
