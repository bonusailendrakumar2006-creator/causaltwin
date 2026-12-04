"""What a typical predictive-maintenance stack would do, kept honest so we can beat it.

* `Predictor`   gradient-boosted classifier, P(fault in next H min | current sensors).
                Good at "will it fail", and the source of the most common analytics
                mistake: editing an input feature and calling the new score a what-if.
* `corr_graph`  edge wherever lagged |corr| clears a threshold.
* `granger`     pairwise (bivariate) Granger tests, BH-corrected.
"""
from __future__ import annotations

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance

from .discovery import _bh, block_test
from .ingest import time_to_event_label


class Predictor:
    def __init__(self, features: list[str], horizon: int = 60):
        self.features, self.horizon = features, horizon
        # Regularised on purpose: an unconstrained GBM memorises time periods through
        # (service_age, ambient) combinations and loses ~1 pt of holdout AUC.
        self.model = HistGradientBoostingClassifier(max_iter=150, learning_rate=0.05, max_depth=3,
                                                    min_samples_leaf=300, l2_regularization=5.0,
                                                    random_state=0)

    def fit(self, df):
        y = time_to_event_label(df["fault"], self.horizon).to_numpy()
        X = df[self.features].to_numpy()
        cut = int(len(X) * 0.8)
        self.model.fit(X[:cut], y[:cut])
        from sklearn.metrics import roc_auc_score
        self.auc = float(roc_auc_score(y[cut:], self.model.predict_proba(X[cut:])[:, 1]))
        sub = slice(cut, None, max(1, (len(X) - cut) // 2000))
        imp = permutation_importance(self.model, X[sub], y[sub], scoring="roc_auc",
                                     n_repeats=3, random_state=0)
        self.importance = dict(zip(self.features, np.maximum(imp.importances_mean, 0).round(4)))
        self.model.fit(X, y)
        return self

    def risk(self, snapshot: dict) -> float:
        return float(self.model.predict_proba(np.array([[snapshot[f] for f in self.features]]))[0, 1])

    def naive_whatif(self, snapshot: dict, change: dict) -> float:
        """The anti-pattern: overwrite the feature, re-score. Correlational, not causal."""
        return self.risk({**snapshot, **change})


def corr_graph(X, names, thr: float = 0.3, lag: int = 1):
    edges = set()
    for i, a in enumerate(names):
        for j, b in enumerate(names):
            if i != j and abs(np.corrcoef(X[:-lag, i], X[lag:, j])[0, 1]) >= thr:
                edges.add((a, b))
    return edges


def granger(X, names, L: int = 2, alpha: float = 1e-4, binary: tuple[str, ...] = ()):
    Xs = (X - X.mean(0)) / np.where(X.std(0) > 0, X.std(0), 1)
    T = len(X)
    y = Xs[L:].copy()
    for k, n in enumerate(names):
        if n in binary:
            y[:, k] = X[L:, k]
    lags = np.stack([Xs[L - t: T - t] for t in range(1, L + 1)], axis=2)
    tests = []
    for j, b in enumerate(names):
        for i, a in enumerate(names):
            if i != j:
                _, p, _ = block_test(lags[:, i, :], y[:, j], lags[:, j, :], b in binary)
                tests.append((a, b, p))
    p_adj = _bh([t[2] for t in tests])
    return {(a, b) for (a, b, _), pa in zip(tests, p_adj) if pa < alpha}
