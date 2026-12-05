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
from .discovery import PCMCI
from .experiment import switchback
from .ingest import align, time_to_event_label
from .plant import FAULT_MODES, Plant
from .recommend import recommend
from .schema import ACTIONABLE, BY_NAME, NAMES, ROOTS, SCHEMA, TARGET

LEVERS = {v.name for v in ACTIONABLE}
from .twin import TwinEnsemble, mech_gain

WINDOW = 14 * 1440
HORIZON = 60
DRIFT_Z = 1.5          # |mean standardised residual| over DRIFT_SPAN that counts as a shift
DRIFT_SPAN = 30
MIN_REFIT = 30         # minutes of post-change data before a drifted node is re-levelled
SLOPE_DOUBT = 0.5      # relative spread on a drifted node's slopes until an experiment checks them
REBUILD_EVERY = 12 * 60
FEATURES = [n for n in NAMES if n != TARGET]
ARROW = "→"


class Engine:
    def __init__(self, seed: int = 21, warmup_days: int = 14, boot: int = 8):
        self.lock = threading.RLock()
        self.plant = Plant(seed=seed)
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
            graph = PCMCI().fit(X, NAMES, binary=(TARGET,), exogenous=ROOTS)
            self.timings["discovery_s"] = round(time.perf_counter() - t, 2)

            t = time.perf_counter()
            ens = TwinEnsemble(graph, X, k=8)
            if self.drift:
                # A drifted mechanism's prior must come from rows before the change; fitting it on a
                # window that mixes both regimes bends its slopes. Once most of the window is
                # post-change, the change is simply the new normal.
                cut = min(int(np.searchsorted(df.index.values, np.datetime64(d["since"]))) for d in self.drift.values())
                if cut >= len(X) // 2:
                    pre = TwinEnsemble(graph, X[:cut], k=8)
                    ens.prior = {n: [tw.mech[n] for tw in [pre.main] + pre.members]
                                 for n in self.drift if n in pre.main.mech}
                    for name, d in self.drift.items():
                        self._refit_node(ens, X, df.index, name, d)
                else:
                    self._log("absorb", "Changed mechanisms now fill most of the window; refitted as the new normal: "
                              + ", ".join(BY_NAME[n].tag for n in self.drift) + ".")
                    self.drift.clear()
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
        ens.main.update_node(name, Xs, prior0, scale=scale)
        for tw, pr in zip(ens.members, ens.prior[name][1:]):
            tw.update_node(name, Xs, pr, scale=scale, jitter={**unverified, **{p: 0.08 for p in scale}}, rng=rng)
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
            base = held if held is not None else self.current()[var]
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
            held_now = dict(self.plant.overrides)
            self.plant.hold_setpoints = True      # planned window: nobody else touches the line
            try:
                out = self.plant.run(n, self.t0, do_fn=schedule)
                back = self.plant.run(settle, self.t0, do_fn=lambda k: {var: base})   # hand the line back at base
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
            self._log("identify", f"Planned switchback on {BY_NAME[var].tag} (±{delta:.0%} around {base:g}, "
                                  f"{n // 60} h, other settings held). " +
                      ("; ".join(notes) or "No drifted mechanism reads this lever, nothing to re-identify."))
            return {"var": var, "minutes": n + settle, "updates": notes}

    def apply(self, moves: dict):
        with self.lock:
            self.plant.apply(moves)
            self._log("apply", "Plan applied on the line: " + ", ".join(
                f"{BY_NAME[k].tag} {ARROW} {v:g} {BY_NAME[k].unit}" for k, v in moves.items()))

    def release_overrides(self):
        with self.lock:
            self.plant.overrides.clear()
            self.plant.committed.clear()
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
            m, lo, hi = self.ens.risk_ci(self.history(), [{}], HORIZON)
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
            r = self.ens.main.risk(self.history(), [{}] + [{n: cur[n] * 1.10} for n in names], HORIZON, 200)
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
        mean, lo, hi = self.ens.risk_ci(h, [{}, moves], HORIZON)
        _, traj = self.ens.main.simulate(h, [{}, moves], HORIZON, 300)
        out = {
            "moves": moves,
            "baseline": float(mean[0]), "risk": float(mean[1]), "lo": float(lo[1]), "hi": float(hi[1]),
            "predictor_before": self.pred.risk(cur), "predictor_after": self.pred.naive_whatif(cur, moves),
            "traj": {n: {"base": traj[0, :, i].round(3).tolist(), "do": traj[1, :, i].round(3).tolist()}
                     for i, n in enumerate(NAMES) if n in ("bearing_temp", "vibration", "motor_current", "fan_speed")},
            "paths": {k: self._why(k, 4) for k in moves},
            "unverified": self._unverified(moves),
        }
        if verify:
            out["oracle_before"] = self.plant.true_risk(None, HORIZON, paths=400)
            out["oracle_after"] = self.plant.true_risk(moves, HORIZON, paths=400)
        return out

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
            self.ens.main, self.history(), self.current(), target, HORIZON)
        if plans:
            mean, lo, hi = self.ens.risk_ci(self.history(), [p.moves for p in plans], HORIZON)
            for p, m, a, b in zip(plans, mean, lo, hi):
                p.risk, p.ci = float(m), (float(a), float(b))
                p.verified = self.plant.true_risk(p.moves, HORIZON, paths=400)
        cur = self.current()
        main = lambda p: max(p.moves, key=lambda v: abs(p.moves[v] - cur[v]) / max(abs(cur[v]), 1e-9))
        return {
            "baseline": base, "target": target, "elapsed_s": round(time.perf_counter() - t, 2),
            "plans": [{"detail": p.detail, "risk": p.risk, "ci": p.ci, "effort": round(p.effort, 1),
                       "meets_target": p.meets_target, "verified": p.verified, "why": self._why(main(p)),
                       "unverified": self._unverified(p.moves)} for p in plans],
            "levers": [{"var": list(p.moves)[0], "to": list(p.moves.values())[0],
                        "best_risk": p.risk, "effort": round(p.effort, 1)} for p in singles],
            "no_effect": [list(p.moves)[0] for p in no_effect],
            "response": response,
        }

    def experiment(self, var: str):
        """Sandbox switchback on a fork of the line: which sensors does this lever really move?"""
        res = switchback(self.plant, var)
        predicted = explain.descendants(self.graph, var)
        for n, e in res["effects"].items():
            e["predicted"] = n in predicted
            e["agree"] = e["predicted"] == e["moved"]
        agree = sum(e["agree"] for e in res["effects"].values())
        self._log("experiment", f"Sandbox switchback on {BY_NAME[var].tag} (±{res['delta']:.0%}, "
                                f"{res['minutes']} min): {sum(e['moved'] for e in res['effects'].values())} "
                                f"sensors responded; causal graph predicted {agree}/{len(res['effects'])} correctly.")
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
