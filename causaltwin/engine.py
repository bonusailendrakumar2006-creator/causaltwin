"""Live engine: stream -> align -> discover -> twin -> monitor -> recommend.

Drift handling is mechanism-local. Each node's one-step residual is watched; a
sustained bias means that node's mechanism changed (pump wear, a drifting sensor)
while the rest of the graph is still valid. The node is re-levelled on post-change
data at once, its slopes are marked unverified (wider ensemble spread), and a
planned switchback on the live line re-identifies the slope a plan depends on.
"""
from __future__ import annotations

import threading
import time

import numpy as np
import pandas as pd

from . import explain
from .baselines import Predictor
from .discovery import PCMCI, Link, _bh, block_test
from .experiment import switchback
from .ingest import align, time_to_event_label
from .plant import FAULT_MODES, Plant
from .recommend import recommend
from .schema import ACTIONABLE, BY_NAME, NAMES, ROOTS, SCHEMA, TARGET

LEVERS = {v.name for v in ACTIONABLE}
from .twin import TwinEnsemble, _features, mech_gain

WINDOW = 14 * 1440
HORIZON = 60
DRIFT_Z = 1.5          # |mean standardised residual| over DRIFT_SPAN that counts as a shift
DRIFT_SPAN = 30
MIN_REFIT = 30         # minutes of post-change data before a drifted node is re-levelled
RELEVEL_HALFLIFE = 60  # minutes; the re-levelled intercept follows the recent operating point
SLOPE_DOUBT = 0.5      # relative spread on a drifted node's slopes until an experiment checks them
REBUILD_EVERY = 12 * 60
STRUCT_MIN = 120       # post-change rows before a drifted node's causal parents are re-tested
STRUCT_ALPHA = 1e-4    # FDR level for a new parent found on post-change rows
STRUCT_POWER = 0.99    # a link is dropped only if, at its old strength, the test would surely see it
STRUCT_KEEP_P = 0.05   # ...and the data show no significant trace of it (false drop < 1 %)
STRUCT_FRACTION = 0.5  # power is judged for a link at half its old strength; a weakened link is kept by p
FEATURES = [n for n in NAMES if n != TARGET]
ARROW = "→"


class Engine:
    def __init__(self, seed: int = 21, warmup_days: int = 14, boot: int = 8):
        self.lock = threading.RLock()
        self.plant = Plant(seed=seed)
        self.held = {}         # settings the operator committed to: the twin's "settings held" includes them
        self.t0 = pd.Timestamp("2026-11-20 00:00")
        self.service_age0 = float(self.plant.s["service_age"][0])
        self.sensors, self.events = self.plant.run(warmup_days * 1440, self.t0)
        self.boot = boot
        self.version, self.changelog, self.drift = 0, [], {}
        self.graph = self.ens = self.pred = None
        self.last_build_t = 0
        self.timings = {}
        self.rebuild("initial build")

    # --------------------------------------------------------------- data
    @property
    def now(self) -> pd.Timestamp:
        return self.t0 + pd.Timedelta(minutes=self.plant.t)

    def frame(self) -> pd.DataFrame:
        first = self.sensors.timestamp.min()
        done = self.events.loc[(self.events.event == "MAINTENANCE") & (self.events.timestamp < first), "timestamp"]
        anchor = ((first - done.max()) if len(done) else (first - self.t0)) / pd.Timedelta(hours=1)
        anchor += 0.0 if len(done) else self.service_age0
        return align(self.sensors, self.events, service_age0=anchor)[NAMES].tail(WINDOW)

    def _ingest(self, s, e):
        self.sensors = pd.concat([self.sensors, s], ignore_index=True)
        self.events = pd.concat([self.events, e], ignore_index=True)
        keep = self.now - pd.Timedelta(minutes=WINDOW + 2 * 1440)
        self.sensors = self.sensors[self.sensors.timestamp >= keep]
        self.df = self.frame()
        self.X = self.df.to_numpy()

    def _log(self, kind, text, **extra):
        self.changelog.insert(0, {"t": self.now.isoformat(), "kind": kind, "text": text, **extra})
        del self.changelog[60:]

    # -------------------------------------------------------------- build
    def rebuild(self, reason: str):
        with self.lock:
            t = time.perf_counter()
            df = self.frame()
            X = df.to_numpy()
            # While a change is still being learned, the global graph comes from pre-change rows:
            # discovery on a window that mixes two regimes invents links into the changed node.
            # The changed node's own links come from its local re-test (_check_structure).
            cut = None
            if self.drift:
                c = min(int(np.searchsorted(df.index.values, np.datetime64(d["since"]))) for d in self.drift.values())
                if c >= len(X) // 2:
                    cut = c
                else:
                    self._log("absorb", "Changed mechanisms now fill most of the window; refitted as the new normal: "
                              + ", ".join(BY_NAME[n].tag for n in self.drift) + ".")
                    self.drift.clear()
            graph = PCMCI().fit(X[:cut], NAMES, binary=(TARGET,), exogenous=ROOTS)
            self.timings["discovery_s"] = round(time.perf_counter() - t, 2)

            t = time.perf_counter()
            pre = TwinEnsemble(graph, X[:cut], k=8) if cut else None   # clean priors, before restructuring
            self._restructure(graph)
            ens = TwinEnsemble(graph, X, k=8)
            if self.drift:
                # A drifted mechanism's prior must come from rows before the change; fitting it on a
                # window that mixes both regimes bends its slopes.
                if pre is not None:
                    ens.prior = {n: [tw.mech[n] for tw in [pre.main] + pre.members]
                                 for n in self.drift if n in pre.main.mech}
                for name, d in self.drift.items():
                    self._refit_node(ens, X, df.index, name, d)
            self.timings["twin_fit_s"] = round(time.perf_counter() - t, 2)

            t = time.perf_counter()
            pred = Predictor(FEATURES, HORIZON).fit(df)
            self.timings["predictor_fit_s"] = round(time.perf_counter() - t, 2)

            if self.graph is not None:
                self._diff(self.graph, graph)
            self.graph, self.ens, self.pred, self.df, self.X = graph, ens, pred, df, X
            self.version += 1
            self.last_build_t = self.plant.t
            self._log("build", f"Model v{self.version}: {reason}. {len(graph.edges())} causal links, "
                               f"{len(X):,} samples, {int(df[TARGET].sum())} fault events in window.")
            self._cache = {}
        threading.Thread(target=self._stability, args=(self.version, X), daemon=True).start()

    def _stability(self, version, X):
        g = PCMCI().fit_with_stability(X, NAMES, n_boot=self.boot, binary=(TARGET,), exogenous=ROOTS)
        with self.lock:
            if version != self.version:
                return
            stab = {(l.source, l.target): l.stability for l in g.links}
            for l in self.graph.links:
                l.stability = stab.get((l.source, l.target), 0.0)
            self.graph.meta["n_boot"] = self.boot
            self._cache = {}

    def _refit_node(self, ens: TwinEnsemble, X, index, name, d):
        """Re-level a drifted mechanism; slopes stay unverified until an experiment scales them."""
        if not hasattr(ens, "prior"):
            ens.prior = {}
        if name not in ens.prior:
            ens.prior[name] = [tw.mech[name] for tw in [ens.main] + ens.members]
        since = int(np.searchsorted(index.values, np.datetime64(d["since"])))
        n_post = len(X) - since
        d["rows"] = int(n_post)
        if d.get("structure"):
            # the mechanism's parents changed: learn it from post-change rows only
            L = ens.main.L
            idx = np.arange(max(since, L), len(X))
            prior0 = ens.prior[name][0]
            parents = ens.main.graph.parents(name)
            for tw in [ens.main] + ens.members:
                tw.fit_node(name, X, idx, parents, holdout=0.0)
            d["gains"] = {p: [round(mech_gain(prior0, p, L), 3), round(mech_gain(ens.main.mech[name], p, L), 3)]
                          for p in sorted(set(prior0.parents) | set(parents)) if p != name}
            d["verified"] = sorted(p for p in parents if p != name)
            d["state"] = "re-learned"
            return
        if n_post < MIN_REFIT:
            d["state"] = "collecting"
            return
        L = ens.main.L
        Xs = X[max(since - L, 0):]
        prior0 = ens.prior[name][0]
        scale = {}
        for var, g_obs in d.get("measured", {}).items():     # mechanism gain measured by experiment
            pred = mech_gain(prior0, var, L)
            if abs(pred) > 1e-9:
                scale[var] = g_obs / pred
        unverified = {p: SLOPE_DOUBT for p in prior0.parents if p != name and p not in scale}
        rng = np.random.default_rng(7)
        hl = RELEVEL_HALFLIFE if unverified else None   # all slopes measured: use every post-change row
        ens.main.update_node(name, Xs, prior0, scale=scale, halflife=hl)
        for tw, pr in zip(ens.members, ens.prior[name][1:]):
            tw.update_node(name, Xs, pr, scale=scale, jitter={**unverified, **{p: 0.08 for p in scale}}, rng=rng,
                           halflife=hl)
        d["gains"] = {p: [round(mech_gain(prior0, p, L), 3), round(mech_gain(ens.main.mech[name], p, L), 3)]
                      for p in prior0.parents if p != name}
        d["verified"] = sorted(scale)
        d["state"] = "calibrated" if scale else "re-levelled"

    def _diff(self, old, new):
        a, b = old.edge_set(), new.edge_set()
        for s, t in sorted(b - a):
            self._log("edge+", f"New causal link {BY_NAME[s].tag} {ARROW} {BY_NAME[t].tag}.")
        for s, t in sorted(a - b):
            self._log("edge-", f"Link {BY_NAME[s].tag} {ARROW} {BY_NAME[t].tag} no longer supported by data.")

    # -------------------------------------------------------------- stream
    def advance(self, minutes: int):
        with self.lock:
            self._ingest(*self.plant.run(minutes, self.t0))
            new = self._monitor(self.df, self.X, minutes)
            if new or self.plant.t - self.last_build_t >= REBUILD_EVERY:
                self.rebuild("drift on " + ", ".join(BY_NAME[n].tag for n in new) if new else "scheduled refresh")
            else:
                for name, d in self.drift.items():
                    self._refit_node(self.ens, self.X, self.df.index, name, d)
                self._cache = {}
            self._check_structure()

    # ------------------------------------------------------- structure
    def _check_structure(self):
        """Once a drifted mechanism has enough post-change rows, re-test its causal parents on
        those rows only. A broken link is removed, a new one added: the graph itself updates."""
        changed = False
        for name, d in self.drift.items():
            if d.get("kind") != "machine" or d.get("structure") or name not in self.ens.main.mech:
                continue
            since = int(np.searchsorted(self.df.index.values, np.datetime64(d["since"])))
            due = STRUCT_MIN * 2 ** d.get("struct_round", 0)       # re-test at 120, 240, 480, 960 rows
            if len(self.X) - since < due or due > STRUCT_MIN * 8:
                continue
            d["struct_round"] = d.get("struct_round", 0) + 1
            res = self._local_structure(name, since)
            if not (res["removed"] or res["added"]):
                if d["struct_round"] == 1:
                    self._log("structure", f"{BY_NAME[name].tag}: causal parents re-tested on {res['n']} post-change rows; "
                                           "structure unchanged so far, only the mechanism's strength moved. "
                                           "Re-tested as data accumulates.")
                continue
            d["structure"] = res
            changed = True
            for p, r, pv, power in res["removed"]:
                self._log("edge-", f"Link {BY_NAME[p].tag} {ARROW} {BY_NAME[name].tag} removed: on {res['n']} rows since "
                                   f"{d['since'][11:16]} it explains nothing (p = {pv:.2f}); even at half its old strength the "
                                   f"test would have found it with {power:.1%} certainty.")
            for p, r, q, lag in res["added"]:
                self._log("edge+", f"New causal link {BY_NAME[p].tag} {ARROW} {BY_NAME[name].tag} since {d['since'][11:16]} "
                                   f"(partial r {r:+.2f}, q = {q:.1e}).")
        if changed:
            self._restructure(self.graph)
            for name, d in self.drift.items():
                self._refit_node(self.ens, self.X, self.df.index, name, d)
            self._cache = {}

    def _local_structure(self, name, since):
        from scipy.stats import f as f_dist, ncf
        X, L = self.X, self.ens.main.L
        idx = np.arange(max(since, L), len(X))
        n, y = len(idx), X[idx, NAMES.index(name)]
        cur = self.graph.parents(name)
        prior = getattr(self.ens, "prior", {}).get(name, [self.ens.main.mech[name]])[0]
        coefs = prior.lag_coefs(L)
        block = lambda vs: _features(X, [NAMES.index(v) for v in vs], L, idx)
        removed = []
        for p in cur:
            if p == name or p not in coefs:
                continue
            Z = block([q for q in cur if q != p])
            xb = block([p])
            r, pv, _ = block_test(xb, y, Z, False)
            # Power of this exact test if the old link still held: the old coefficients applied to
            # the post-change values of p, after removing what the other parents already explain.
            # A lever that barely moved since the change gives no power, so it is never dropped.
            A0 = np.column_stack([np.ones(n), Z]) if Z.size else np.ones((n, 1))
            sig = xb @ coefs[p]
            res = sig - A0 @ np.linalg.lstsq(A0, sig, rcond=None)[0]
            lam = STRUCT_FRACTION ** 2 * float(res @ res) / max(prior.sigma, 1e-9) ** 2
            dof = max(n - A0.shape[1] - L, 1)
            power = float(ncf.sf(f_dist.ppf(0.99, L, dof), L, dof, lam))
            if pv > STRUCT_KEEP_P and power >= STRUCT_POWER:
                removed.append((p, float(r), float(pv), power))
        keep = [q for q in cur if q not in {x[0] for x in removed}]
        added = []
        if name not in ROOTS:
            cands = [v for v in NAMES if v not in keep and v != TARGET]
            Z = block(keep)
            tests = [(v, *block_test(block([v]), y, Z, False)) for v in cands]
            if tests:
                q = _bh(np.array([t[2] for t in tests]))
                added = [(v, float(r), float(qq), lag) for (v, r, _, lag), qq in zip(tests, q)
                         if qq < STRUCT_ALPHA and abs(r) >= 0.2]
        return {"removed": removed, "added": added, "n": n}

    def _restructure(self, graph):
        """Apply structure learned after a change to a graph (also to one freshly rebuilt)."""
        for name, d in self.drift.items():
            st = d.get("structure")
            if not st:
                continue
            gone = {x[0] for x in st["removed"]}
            graph.links = [l for l in graph.links if not (l.target == name and l.source in gone)]
            have = {l.source for l in graph.links if l.target == name}
            for v, r, q, lag in st["added"]:
                if v not in have:
                    graph.links.append(Link(v, name, int(lag), r, q, 1.0))

    def _monitor(self, df, X, minutes):
        tw, fresh = self.ens.main, []
        span = min(len(X), minutes + DRIFT_SPAN + tw.L)
        Xr, idx = X[-span:], df.index[-span:]
        for name in tw.mech:
            if name == TARGET or name in self.drift:
                continue
            z = tw.residuals(Xr, name)
            if len(z) < DRIFT_SPAN:
                continue
            m = pd.Series(z).rolling(DRIFT_SPAN).mean().to_numpy()
            hit = np.flatnonzero(np.abs(m) > DRIFT_Z)
            if not hit.size:
                continue
            # onset = maximum-likelihood step change (pre-change mean 0, unknown post mean),
            # searched around the window that tripped the alarm, using the data after it too
            a, b = max(hit[0] - 2 * DRIFT_SPAN, 0), min(hit[0] + 2 * DRIFT_SPAN, len(z))
            w = np.nan_to_num(z[a:b])
            tail = np.cumsum(w[::-1])[::-1] * np.sign(m[hit[0]])        # sum of z[j:b]
            score = np.where(tail > 0, tail ** 2 / (len(w) - np.arange(len(w))), 0.0)
            k = a + int(np.argmax(score)) + tw.L
            since = idx[min(max(k, 0), len(idx) - 1)]
            bias = float(np.nanmean(z[hit[0]:]) * tw.mech[name].sigma)
            causal = bool(explain.paths_to(self.graph, name))
            alarm = idx[min(hit[0] + tw.L, len(idx) - 1)]          # when a streaming monitor fires
            self.drift[name] = {"since": since.isoformat(), "detected": alarm.isoformat(),
                                "bias": round(bias, 3), "kind": "machine" if causal else "non-causal channel",
                                "state": "collecting"}
            v = BY_NAME[name]
            lag = int((alarm - since) / pd.Timedelta(minutes=1))
            when = f"Alarm {alarm:%H:%M}, change began {since:%H:%M} ({lag} min). "
            if causal:
                msg = (when + f"{v.tag} {v.label}: mechanism shifted ({bias:+.2f} {v.unit} against the twin). "
                       f"On a causal path to fault, so the risk model is re-levelled now; "
                       f"its slopes are unverified until an experiment checks them.")
            else:
                msg = (when + f"{v.tag} {v.label}: reading shifted {bias:+.2f} {v.unit} while its causes did not. "
                       f"No causal path to fault: instrument issue suspected, fault risk unaffected.")
            self._log("drift", msg, var=name)
            fresh.append(name)
        return fresh

    # -------------------------------------------------------- interventions
    def identify(self, var: str, delta: float = 0.10, period: int = 30, periods: int = 16, settle: int = 12):
        """Planned switchback on the live line. The randomised +/- contrast measures the lever's
        true closed-loop effect on each drifted node. The twin then runs the *same* schedule on
        itself; the ratio of the two contrasts rescales the slope. Thermal lag, feedback loops and
        pinned overrides affect both contrasts identically, so they cancel."""
        with self.lock:
            held = self.plant.setpoint(var)        # read from the control system, not the noisy sensor
            home = held if held is not None else self.current()[var]
            lo_b, hi_b = BY_NAME[var].bounds        # both arms must stay inside the lever's limits
            base = float(np.clip(home, lo_b / (1 - delta), hi_b / (1 + delta)))
            n = period * periods
            sign = lambda k: 1 if (k // period) % 2 == 0 else -1
            schedule = lambda k: {var: base * (1 + sign(k) * delta)}
            k = np.arange(n)
            settled = (k % period) >= settle

            def contrast(y):
                hi = [y[(k // period == p) & settled].mean() for p in range(0, periods, 2)]
                lo = [y[(k // period == p) & settled].mean() for p in range(1, periods, 2)]
                return float(np.mean(hi) - np.mean(lo))

            hist = self.X[-self.ens.main.L:].copy()
            held_now = {k: v for k, v in self.held.items() if k != var}
            self.plant.hold_setpoints = True      # planned window: nobody else touches the line
            try:
                out = self.plant.run(n, self.t0, do_fn=schedule)
                back = self.plant.run(settle, self.t0, do_fn=lambda k: {var: home})   # hand the line back where it was
            finally:
                self.plant.hold_setpoints = False
            self._ingest(*out)
            run = self.df.tail(n)
            self._ingest(*back)
            notes = []
            for name, d in self.drift.items():
                prior = getattr(self.ens, "prior", {}).get(name, [self.ens.main.mech[name]])[0]
                if var not in prior.parents:
                    continue
                j = self.ens.main.names.index(name)
                g_now = mech_gain(self.ens.main.mech[name], var, self.ens.main.L)
                _, traj = self.ens.main.simulate(hist, [held_now], n, paths=24, seed=3, schedule=schedule)
                c_plant, c_twin = contrast(run[name].to_numpy()), contrast(traj[0, :, j])
                if abs(c_twin) < 1e-9:
                    continue
                g_obs = g_now * c_plant / c_twin
                measured = c_plant / (2 * delta * base)
                d["measured"] = {**d.get("measured", {}), var: round(float(g_obs), 4)}
                self._refit_node(self.ens, self.X, self.df.index, name, d)
                g = d["gains"][var]
                u = f"{BY_NAME[name].unit}/{BY_NAME[var].unit}"
                notes.append(f"{BY_NAME[var].tag}{ARROW}{BY_NAME[name].tag}: measured effect {measured:+.2f} {u}, "
                             f"twin expected {c_twin / (2 * delta * base):+.2f}; mechanism gain {g[0]:+.2f} {ARROW} {g[1]:+.2f} (verified)")
            self._cache = {}
            self._log("identify", f"Planned switchback on {BY_NAME[var].tag} (±{delta:.0%} around {base:.3g}, within its "
                                  f"limits {lo_b:g}-{hi_b:g} {BY_NAME[var].unit}; "
                                  f"{n // 60} h, other settings held). " +
                      ("; ".join(notes) or "No drifted mechanism reads this lever, nothing to re-identify."))
            return {"var": var, "minutes": n + settle, "updates": notes}

    def apply(self, moves: dict):
        with self.lock:
            self.plant.apply(moves)
            self.held.update({k: float(v) for k, v in moves.items()})
            self._cache = {}
            self._log("apply", "Plan applied on the line: " + ", ".join(
                f"{BY_NAME[k].tag} {ARROW} {v:g} {BY_NAME[k].unit}" for k, v in moves.items()))

    def release_overrides(self):
        with self.lock:
            self.plant.overrides.clear()
            self.plant.committed.clear()
            self.held.clear()
            self._cache = {}
            self._log("apply", "All operator overrides and committed setpoints released.")

    def inject(self, mode: str):
        with self.lock:
            self.plant.inject(mode)
            self._log("inject", f"[demo control] Fault injected into the simulated line: {FAULT_MODES[mode]}. "
                                "The engine is not told; it has to notice from data.")

    def reset_faults(self):
        with self.lock:
            self.plant.clear_faults()
            self._log("inject", "[demo control] Simulated faults cleared.")

    # -------------------------------------------------------------- queries
    def history(self):
        return self.X[-self.ens.main.L:]

    def current(self) -> dict:
        return {n: float(self.X[-1, i]) for i, n in enumerate(NAMES)}

    def risk_now(self):
        if "risk" not in self._cache:
            m, lo, hi = self.ens.risk_ci(self.history(), [self.held], HORIZON)
            self._cache["risk"] = {
                "twin": float(m[0]), "lo": float(lo[0]), "hi": float(hi[0]),
                "predictor": self.pred.risk(self.current()),
                "oracle": self.plant.true_risk(None, HORIZON, paths=300),
            }
        return self._cache["risk"]

    def verdicts(self):
        if "verdicts" not in self._cache:
            y = time_to_event_label(self.df[TARGET], HORIZON)
            corr = {n: float(np.corrcoef(self.df[n], y)[0, 1]) for n in FEATURES if self.df[n].std() > 0}
            cur = self.current()
            names = list(corr)
            hd = self.held
            r = self.ens.main.risk(self.history(), [hd] + [{**hd, n: cur[n] * 1.10} for n in names], HORIZON, 200)
            effect = {n: float((r[k + 1] - r[0]) / max(r[0], 1e-6)) for k, n in enumerate(names)}
            v = explain.verdicts(self.graph, corr, effect)
            for n in v:
                v[n]["importance"] = float(self.pred.importance.get(n, 0.0))
            self._cache["verdicts"] = v
        return self._cache["verdicts"]

    def _why(self, var, k=3):
        return [{"path": [BY_NAME[n].tag for n in a["path"]], "share": round(a["share"], 3)}
                for a in explain.attribute(self.ens.main, var)[:k]]

    def whatif(self, moves: dict, verify: bool = True):
        h, cur = self.history(), self.current()
        hd = self.held
        mean, lo, hi = self.ens.risk_ci(h, [hd, {**hd, **moves}], HORIZON)
        _, traj = self.ens.main.simulate(h, [hd, {**hd, **moves}], HORIZON, 300)
        out = {
            "moves": moves,
            "baseline": float(mean[0]), "risk": float(mean[1]), "lo": float(lo[1]), "hi": float(hi[1]),
            "predictor_before": self.pred.risk(cur), "predictor_after": self.pred.naive_whatif(cur, moves),
            "traj": {n: {"base": traj[0, :, i].round(3).tolist(), "do": traj[1, :, i].round(3).tolist()}
                     for i, n in enumerate(NAMES) if n in ("bearing_temp", "vibration", "motor_current", "fan_speed")},
            "paths": {k: self._why(k, 4) for k in moves},
            "unverified": self._unverified(moves),
        }
        out["downstream"] = self._downstream(h, moves, traj, verify)
        if verify:
            out["oracle_before"] = self.plant.true_risk(None, HORIZON, paths=400)
            out["oracle_after"] = self.plant.true_risk(moves, HORIZON, paths=400)
        return out

    def _downstream(self, h, moves, traj, verify, tail=5):
        """Predicted change of every sensor after the horizon, with an ensemble band, against
        the plant's true change. Nodes the graph says are not downstream should stay flat."""
        reach = set().union(*(explain.descendants(self.graph, v) for v in moves)) - set(moves)
        delta = lambda tr: tr[1, -tail:].mean(0) - tr[0, -tail:].mean(0)
        main = delta(traj)
        band = np.stack([delta(tw.simulate(h, [self.held, {**self.held, **moves}], HORIZON, 120)[1])
                         for tw in self.ens.members])
        truth = self.plant.true_effect(moves, HORIZON, paths=300) if verify else {}
        rows = []
        for i, n in enumerate(NAMES):
            if n in moves or n in (TARGET, "service_age") or BY_NAME[n].role in ("setpoint", "exogenous"):
                continue
            lo, hi = np.percentile(band[:, i], [5, 95])
            rows.append({"var": n, "downstream": n in reach, "twin": round(float(main[i]), 3),
                         "lo": round(float(min(lo, main[i])), 3), "hi": round(float(max(hi, main[i])), 3),
                         "true": round(float(truth[n]), 3) if n in truth else None})
        rows.sort(key=lambda r: (not r["downstream"], -abs(r["twin"])))
        return rows

    def _unverified(self, moves):
        """Drifted mechanisms a plan reaches through a slope no experiment has checked yet."""
        out = []
        for name, d in self.drift.items():
            if d.get("kind") != "machine" or name not in self.ens.main.mech:
                continue
            parents = [p for p in self.ens.main.mech[name].parents if p != name]
            used = []
            for v in moves:
                reach = explain.descendants(self.graph, v) | {v}
                used += [p for p in parents if p in reach and p not in d.get("verified", []) and p not in used]
            if used:
                out.append({"node": name, "via": used, "since": d["since"],
                            "suggest": [p for p in used if p in LEVERS][:2]})
        return out

    def recommend(self, target: float):
        t = time.perf_counter()
        base, plans, singles, no_effect, response = recommend(
            self.ens.main, self.history(), self.current(), target, HORIZON, fixed=self.held)
        if plans:
            mean, lo, hi = self.ens.risk_ci(self.history(), [{**self.held, **p.moves} for p in plans], HORIZON)
            for p, m, a, b in zip(plans, mean, lo, hi):
                p.risk, p.ci = float(m), (float(a), float(b))
                p.verified = self.plant.true_risk(p.moves, HORIZON, paths=400)
        cur = {**self.current(), **self.held}
        main = lambda p: max(p.moves, key=lambda v: abs(p.moves[v] - cur[v]) / max(abs(cur[v]), 1e-9))
        summary = self._summary(base, plans, no_effect, response, cur) if plans else []
        return {
            "summary": summary,
            "baseline": base, "target": target, "elapsed_s": round(time.perf_counter() - t, 2),
            "plans": [{"detail": p.detail, "risk": p.risk, "ci": p.ci, "effort": round(p.effort, 1),
                       "meets_target": p.meets_target, "verified": p.verified, "why": self._why(main(p)),
                       "unverified": self._unverified(p.moves)} for p in plans],
            "levers": [{"var": list(p.moves)[0], "to": list(p.moves.values())[0],
                        "best_risk": p.risk, "effort": round(p.effort, 1)} for p in singles],
            "no_effect": [list(p.moves)[0] for p in no_effect],
            "response": response,
        }

    def _summary(self, base, plans, no_effect, response, cur):
        """The answer in the problem statement's own form: 'Reducing X by 7 % is predicted to
        reduce failure probability by Y %, while changing Z produces negligible improvement.'"""
        num = lambda x: f"{x:.3g}" if abs(x) < 100 else f"{x:.0f}"
        pc = lambda x, d=0: f"{x * 100:.{d}f} %"
        p = next((q for q in plans if q.meets_target), plans[0])
        moves = " and ".join(
            f"{'raising' if d['to'] > d['from'] else 'lowering'} {BY_NAME[d['var']].tag} "
            f"{BY_NAME[d['var']].label.lower()} by {abs(d['pct']):.1f} % "
            f"({num(d['from'])} {ARROW} {num(d['to'])} {BY_NAME[d['var']].unit})" for d in p.detail)
        out = [f"{moves[0].upper() + moves[1:]} is predicted to cut the probability of a trip in the next "
               f"hour from {pc(base)} to {pc(p.risk, 1)} (90 % band {pc(p.ci[0])} to {pc(p.ci[1])})."]
        names = [n for n in response if np.ptp(response[n]["risk"]) < 0.01]   # flat at every setting
        if names:
            gain = max(base - min(response[n]["risk"]) for n in names)
            out.append("Changing " + " or ".join(f"{BY_NAME[n].tag} {BY_NAME[n].label.lower()}" for n in names) +
                       (f" produces negligible improvement: at most {gain * 100:.1f} points at any setting." if gain >= 0.001 else
                        " produces negligible improvement: under 0.1 points at any setting."))
        v = self.verdicts()
        for n in response:
            c = v.get(n, {}).get("corr", 0.0)
            if abs(c) < 0.2 or n in p.moves:
                continue
            want = cur[n] * (1 - 0.2 * np.sign(c))            # where a correlational reading would push it
            xs, rs = np.array(response[n]["x"]), np.array(response[n]["risk"])
            r = float(rs[np.argmin(np.abs(xs - want))])
            if r > base + 0.02:
                out.append(f"{'Turning' if c > 0 else 'Raising'} {BY_NAME[n].tag} {'down' if c > 0 else 'up'}, as its "
                           f"{c:+.2f} correlation with trips suggests, would raise the risk to {pc(r)}.")
        return out

    def experiment(self, var: str):
        """Sandbox switchback on a fork of the line: which sensors does this lever really move?"""
        res = switchback(self.plant, var, periods=32)     # a sandbox fork: 16 h cost no line time
        predicted = explain.descendants(self.graph, var)
        # the twin runs the same randomised schedule on itself: its contrast is its prediction
        base, delta, period, settle = res["base"], res["delta"], res["period"], res["settle"]
        n_min = res["minutes"]
        k = np.arange(n_min)
        sign = lambda t: 1 if (t // period) % 2 == 0 else -1
        _, traj = self.ens.main.simulate(self.history(), [{k: v for k, v in self.held.items() if k != var}], n_min, paths=24, seed=3,
                                         schedule=lambda t: {var: base * (1 + sign(t) * delta)})
        settled, block = (k % period) >= settle, k // period
        for n, e in res["effects"].items():
            y = traj[0, :, NAMES.index(n)]
            hi = np.mean([y[(block == b) & settled].mean() for b in range(0, n_min // period, 2)])
            lo = np.mean([y[(block == b) & settled].mean() for b in range(1, n_min // period, 2)])
            e["twin"] = round(float(hi - lo), 4)
            e["predicted"] = n in predicted
            e["agree"] = e["predicted"] == e["moved"]
            # a predicted effect too small to resolve in this window is not evidence against the graph;
            # a sensor that moves although the graph has no path to it is
            e["graph"] = ("confirmed" if e["agree"] else "contradicted" if e["moved"] else "unresolved")
            e["consistent"] = abs(e["effect"] - e["twin"]) <= 1.96 * e["se"]
        E = res["effects"].values()
        agree, cons = sum(e["agree"] for e in E), sum(e["consistent"] for e in E)
        res["agree"], res["consistent"] = agree, cons
        res["contradicted"] = sum(e["graph"] == "contradicted" for e in E)
        res["unresolved"] = sum(e["graph"] == "unresolved" for e in E)
        self._log("experiment", f"Sandbox switchback on {BY_NAME[var].tag} (±{res['delta']:.0%}, "
                                f"{res['minutes'] // 60} h on a copy of the line): graph confirmed on {agree}/{len(E)} "
                                f"sensors, contradicted on {res['contradicted']}"
                                + (f", {res['unresolved']} predicted effects too small to resolve" if res["unresolved"] else "")
                                + f"; the twin's predicted effect is inside the measured 95 % interval for {cons}/{len(E)}.")
        return res

    # ------------------------------------------------------------ snapshot
    def snapshot(self):
        with self.lock:
            df, cur = self.df, self.current()
            tail = df.tail(360)
            tags = []
            for v in SCHEMA:
                if v.name == TARGET:
                    continue
                tags.append({"name": v.name, "tag": v.tag, "label": v.label, "unit": v.unit, "role": v.role,
                             "value": cur[v.name], "trend": tail[v.name].to_numpy()[::3].round(3).tolist(),
                             "lo": float(df[v.name].quantile(0.01)), "hi": float(df[v.name].quantile(0.99)),
                             "drift": self.drift.get(v.name),
                             "override": self.plant.overrides.get(v.name)})
            tw = self.ens.main
            edges = [{"source": l.source, "target": l.target, "lag": l.lag, "r": l.r, "p": l.p,
                      "stability": l.stability, "gain": tw.long_run_gain(l.source, l.target),
                      "unit": f"{BY_NAME[l.target].unit}/{BY_NAME[l.source].unit}"}
                     for l in self.graph.edges()]
            faults = df.index[df[TARGET] > 0]
            recent = faults[faults >= self.now - pd.Timedelta(hours=24)]
            risk = self.risk_now()
            return {
                "now": self.now.isoformat(), "version": self.version,
                "window": {"from": df.index[0].isoformat(), "to": df.index[-1].isoformat(), "rows": len(df)},
                "tags": tags,
                "nodes": [{"name": v.name, "tag": v.tag, "label": v.label, "unit": v.unit, "role": v.role,
                           "actionable": bool(v.lever), "drift": self.drift.get(v.name)} for v in SCHEMA],
                "edges": edges,
                "stability_ready": "n_boot" in self.graph.meta,
                "mechanisms": {n: {"parents": m.parents, "score": None if np.isnan(m.r2) else round(m.r2, 3),
                                   "sigma": round(m.sigma, 3)} for n, m in tw.mech.items()},
                "risk": risk,
                "predictor": {"auc": round(self.pred.auc, 3)},
                "verdicts": self.verdicts(),
                "faults_24h": [t.isoformat() for t in recent],
                "faults_window": int(len(faults)),
                "changelog": self.changelog[:30],
                "faults_active": sorted(self.plant.faults),
                "fault_modes": FAULT_MODES,
                "overrides": dict(self.plant.overrides),
                "actionable": [{"name": v.name, "tag": v.tag, "label": v.label, "unit": v.unit,
                                "lever": v.lever, "bounds": v.bounds, "cost": v.cost,
                                "value": cur[v.name]} for v in ACTIONABLE],
                "timings": self.timings,
                "graph_meta": self.graph.meta,
                "horizon": HORIZON,
            }
