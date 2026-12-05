"""Benchmark on plants the system has never seen.

Thresholds (alpha, min effect, drift z) were set on seeds 1-4. Everything reported
here uses seeds 101+ and nothing is re-tuned on them.

    python -m benchmarks.run            # full run, ~10 min on a laptop CPU
    python -m benchmarks.run --quick    # 3 plants, for CI
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from causaltwin.baselines import Predictor, corr_graph, granger
from causaltwin.discovery import PCMCI
from causaltwin.explain import descendants
from causaltwin.engine import Engine
from causaltwin.ingest import align
from causaltwin.plant import TRUE_EDGES, Plant
from causaltwin.recommend import _effort, _grid, recommend
from causaltwin.schema import ACTIONABLE, BY_NAME, NAMES, ROOTS, TARGET
from causaltwin.twin import Twin

OUT = Path(__file__).resolve().parent.parent / "results"
H = 60
FEATURES = [n for n in NAMES if n != TARGET]
LEVERS = [v.name for v in ACTIONABLE]


def prf(est, true=TRUE_EDGES):
    tp = len(est & true)
    p = tp / max(len(est), 1)
    r = tp / len(true)
    return {"precision": p, "recall": r, "f1": 2 * p * r / max(p + r, 1e-9), "shd": len(est ^ true)}


def snap(plant):
    return [float(plant.s[n][0]) if n != TARGET else 0.0 for n in NAMES]


def visible_state(plant):
    """Two consecutive minutes of the live line, as the twin would see them."""
    a = snap(plant)
    plant.run(1, pd.Timestamp("2026-01-01"))
    return np.array([a, snap(plant)])


def gbm_plan(pred, cur, target):
    """What a team with only a predictive model would do: search inputs that lower the score."""
    best = None
    for v in LEVERS:
        for x in _grid(v, cur):
            r = pred.naive_whatif(cur, {v: float(x)})
            if r <= target:
                e = _effort({v: float(x)}, cur)
                if best is None or e < best[1]:
                    best = ({v: float(x)}, e)
    if best is None:   # nothing reaches the target: take the lowest score
        cands = [({v: float(x)}, pred.naive_whatif(cur, {v: float(x)})) for v in LEVERS for x in _grid(v, cur)]
        return min(cands, key=lambda c: c[1])[0]
    return best[0]


def stressed(plant, rng):
    """Drive the line into a high-risk operating point the way a busy shift would."""
    plant.s["load_sp"][:] = rng.uniform(74, 92)
    plant.s["coolant_sp"][:] = rng.uniform(12, 17)
    plant.s["feed_sp"][:] = rng.uniform(1150, 1450)
    plant.run(75, pd.Timestamp("2026-01-01"))


def run_seed(seed, n_states=6, n_rec=3):
    rng = np.random.default_rng(seed)
    plant = Plant(seed=seed)
    sensors, events = plant.run(14 * 1440, pd.Timestamp("2026-11-20"))
    df = align(sensors, events, service_age0=30.0)[NAMES]
    X = df.to_numpy()
    res = {"seed": seed, "faults": int(df[TARGET].sum())}
    sd = df.std()

    t = time.perf_counter()
    g = PCMCI().fit(X, NAMES, binary=(TARGET,), exogenous=ROOTS)
    res["t_discovery"] = time.perf_counter() - t
    res["disc"] = {
        "Block-PCMCI + process tiers (ours)": prf(g.edge_set()),
        "Block-PCMCI, data only": prf(PCMCI().fit(X, NAMES, binary=(TARGET,), exogenous=("service_age",)).edge_set()),
        "Pairwise Granger (BH, same alpha)": prf(granger(X, NAMES, binary=(TARGET,))),
        "Lagged correlation |r| >= 0.3": prf(corr_graph(X, NAMES, 0.3)),
    }

    t = time.perf_counter()
    twin = Twin(g).fit(X)
    res["t_twin_fit"] = time.perf_counter() - t
    pred = Predictor(FEATURES, H).fit(df)
    res["gbm_auc"] = pred.auc
    res["twin_fault_auc"] = twin.mech[TARGET].r2

    # --- interventional accuracy at ordinary operating points
    rows = []
    for _ in range(n_states):
        plant.run(int(rng.integers(90, 300)), pd.Timestamp("2026-01-01"))
        hist = visible_state(plant)
        cur = dict(zip(NAMES, hist[-1]))
        moves = []
        for v in LEVERS:
            lo, hi = BY_NAME[v].bounds
            moves.append({v: float(np.clip(cur[v] * (1 + rng.choice([-1, 1]) * rng.uniform(0.1, 0.25)), lo, hi))})
        t = time.perf_counter()
        tw = twin.risk(hist, [{}] + moves, H, 300)
        res.setdefault("t_whatif", []).append((time.perf_counter() - t) / (len(moves) + 1))
        tr0 = plant.true_risk(None, H, 500)
        g0 = pred.risk(cur)
        # downstream: every sensor's change after the horizon, twin vs plant
        _, traj = twin.simulate(hist, [{}] + moves, H, 300)
        for k, m in enumerate(moves):
            truth = plant.true_effect(m, H, 300)
            reach = descendants(g, next(iter(m)))
            for n, dv in truth.items():
                if n in m or BY_NAME[n].role in ("setpoint", "exogenous"):
                    continue
                j = NAMES.index(n)
                res.setdefault("downstream", []).append({
                    "var": next(iter(m)), "node": n, "true": dv, "sd": float(sd[n]), "graph": n in reach,
                    "twin": float(traj[k + 1, -5:, j].mean() - traj[0, -5:, j].mean())})
        for k, m in enumerate(moves):
            (v, x), = m.items()
            rows.append({"var": v, "true": plant.true_risk(m, H, 500) - tr0,
                         "twin": tw[k + 1] - tw[0], "gbm": pred.naive_whatif(cur, m) - g0,
                         "risk0": tr0, "twin0": tw[0], "gbm0": g0})
    res["whatif"] = rows

    # --- recommendations at stressed operating points
    recs = []
    for _ in range(n_rec):
        for _try in range(12):      # high risk, but not already locked in by thermal inertia
            stressed(plant, rng)
            if 0.3 < plant.true_risk(None, H, 300) < 0.85:
                break
        hist = visible_state(plant)
        cur = dict(zip(NAMES, hist[-1]))
        target = 0.10
        t = time.perf_counter()
        base, plans, *_ = recommend(twin, hist, cur, target, H)
        dt = time.perf_counter() - t
        before = plant.true_risk(None, H, 500)
        ours = plans[0].moves if plans else {}
        theirs = gbm_plan(pred, cur, target)
        recs.append({"true_before": before, "twin_before": base,
                     "ours": ours, "ours_true": plant.true_risk(ours, H, 500), "ours_effort": _effort(ours, cur),
                     "ours_pred": plans[0].risk if plans else base,
                     "gbm": theirs, "gbm_true": plant.true_risk(theirs, H, 500), "gbm_effort": _effort(theirs, cur),
                     "t": dt})
        plant.s["load_sp"][:] = 70
        plant.s["coolant_sp"][:] = 18
        plant.s["feed_sp"][:] = 1200
    res["rec"] = recs
    return res


TARGET_NODE = {"coolant_pump_wear": "bearing_temp", "bearing_wear": "vibration",
               "acoustic_sensor_drift": "acoustic_level", "fan_controller_fault": "fan_speed"}
# What a correct graph update looks like after each fault. Only the fan fault breaks a link.
TRUE_EDGE_CHANGES = {"fan_controller_fault": {("edge-", "TI-205", "SC-206")}}
FAULTS = list(TARGET_NODE)
BY_TAG = {v.tag: v.name for v in BY_NAME.values()}


def structure_correct(mode, changes):
    """The graph is right after a fault if the fault's own change happened and every other edge
    change moved the graph toward the plant's true graph (a rebuild may drop a false link that
    the first build had; that is a correction, not an error)."""
    gone = {(BY_TAG[s], BY_TAG[t]) for k, s, t in TRUE_EDGE_CHANGES.get(mode, ()) if k == "edge-"}
    truth_after = set(TRUE_EDGES) - gone
    for kind, s, t in changes:
        if (kind == "edge-") == ((BY_TAG.get(s), BY_TAG.get(t)) in truth_after):
            return False
    return set(TRUE_EDGE_CHANGES.get(mode, ())) <= {tuple(c) for c in changes}


def drift_trial(seed, mode, clean_hours=24, watch_hours=12):
    e = Engine(seed=seed, boot=0)
    for _ in range(clean_hours * 4):
        e.advance(15)
    false_alarms = len(e.drift)
    e.drift.clear()
    e.inject(mode)
    t0 = e.now
    target = TARGET_NODE[mode]
    latency = None
    struct_h = None
    truth = TRUE_EDGE_CHANGES.get(mode, set())
    for _ in range(watch_hours * 4):
        e.advance(15)
        if latency is None and target in e.drift:    # alarm time as a minute-by-minute monitor would raise it
            latency = int((pd.Timestamp(e.drift[target]["detected"]) - t0) / pd.Timedelta(minutes=1))
        edges = {(j["kind"], *_edge_tags(j["text"])) for j in e.changelog if j["kind"] in ("edge-", "edge+")
                 and pd.Timestamp(j["t"]) > t0}
        if truth and struct_h is None and truth <= edges:
            struct_h = round((e.now - t0) / pd.Timedelta(hours=1), 2)
    d = e.drift.get(target, {})
    return {"seed": seed, "mode": mode, "false_alarms_24h": false_alarms, "latency_min": latency,
            "kind": d.get("kind"), "other_flags": sorted(set(e.drift) - {target}),
            "edge_changes": sorted(edges), "structure_ok": structure_correct(mode, edges), "structure_hours": struct_h}


def _edge_tags(text):
    import re
    m = re.search(r"([A-Z]{2}-\d{3}) → ([A-Z]{2}-\d{3})", text)
    return m.groups() if m else ("?", "?")


def drift_note(fa_txt):
    return (f"{fa_txt} before injection, across all plants. Pump wear is a step change and is caught in minutes. Bearing "
            "wear only steepens a slow trend, so on a quiet plant it can take hours to separate from noise. A sensor "
            "drift on a node with no causal path to the fault is reported as an instrument issue and does not move "
            "the risk; it is misread as a machine change only when discovery adds a false link out of that sensor. "
            "Graph column: the fan-controller fault breaks TI-205 → SC-206, which must be removed; after every fault, "
            "no true link may be lost and no false link added. A rebuild that drops a false link from an earlier "
            "build (plant 104 drops SC-206 → VI-207, which is not in the true graph) moves the graph toward the "
            "truth and counts as right.")


def drift_summary(drift):
    """Drift table rows, false-alarm text and graph-update facts from the raw drift trials."""
    D = pd.DataFrame(drift)
    truth_kind = {"coolant_pump_wear": "machine", "bearing_wear": "machine", "acoustic_sensor_drift": "non-causal channel",
                  "fan_controller_fault": "machine"}
    drift_rows = []
    for mode, s in D.groupby("mode"):
        lat = s.latency_min.dropna()
        right = int((s.kind == truth_kind[mode]).sum())
        ok = int(s.structure_ok.sum())
        truth = TRUE_EDGE_CHANGES.get(mode)
        sh = s.structure_hours.dropna()
        graph_txt = (f"{ok}/{len(s)}: TI-205 → SC-206 removed" + (f", median {sh.median():.1f} h" if len(sh) else "")
                     if truth else f"{ok}/{len(s)} no true link lost, none invented")
        drift_rows.append([mode.replace("_", " "), f"{len(lat)}/{len(s)}", f"{lat.median():.0f} min" if len(lat) else "--",
                           f"{lat.max():.0f} min" if len(lat) else "--", f"{right}/{len(s)} as {truth_kind[mode]}", graph_txt])
    # the clean 24 h before each injection is the same run for every mode of a seed: count it once
    fa = D.drop_duplicates("seed").false_alarms_24h
    fa_txt = f"{int(fa.sum())} false alarms in {len(fa) * 24} clean hours"
    fan, other = D[D["mode"] == "fan_controller_fault"], D[D["mode"] != "fan_controller_fault"]
    facts = {"structure_fan_ok": int(fan.structure_ok.sum()), "structure_fan_n": len(fan),
             "structure_other_ok": int(other.structure_ok.sum()), "structure_other_n": len(other),
             "structure_fan_hours": float(fan.structure_hours.median()) if fan.structure_hours.notna().any() else None}
    return drift_rows, fa_txt, D, facts


def summarise(results, drift, quick):
    M = lambda xs: float(np.mean(xs))
    seeds = [r["seed"] for r in results]
    # discovery
    methods = list(results[0]["disc"])
    disc_rows = []
    for m in methods:
        vals = [r["disc"][m] for r in results]
        disc_rows.append([m] + [f"{M([v[k] for v in vals]):.2f} ± {np.std([v[k] for v in vals]):.2f}"
                                for k in ("precision", "recall", "f1")] + [f"{M([v['shd'] for v in vals]):.1f}"])
    # what-if
    W = pd.DataFrame([w for r in results for w in r["whatif"]])
    big = W[W.true.abs() > 0.01]
    trap = W[W["var"].isin(["acoustic_level", "humidity"])]
    def wrow(col, name):
        return [name, f"{(W[col] - W.true).abs().mean() * 100:.1f}",
                f"{np.corrcoef(W[col], W.true)[0, 1]:.2f}",
                f"{(np.sign(big[col]) == np.sign(big.true)).mean() * 100:.0f} %",
                f"{trap[col].abs().mean() * 100:.1f}"]
    wif_rows = [wrow("twin", "CausalTwin, do(X = x) on the SCM"), wrow("gbm", "GBM predictor, input edited")]
    per_var = []
    for v in LEVERS:
        s = W[W["var"] == v]
        per_var.append([BY_NAME[v].tag + " " + BY_NAME[v].label, f"{s.true.mean() * 100:+.1f}",
                        f"{s.twin.mean() * 100:+.1f}", f"{s.gbm.mean() * 100:+.1f}"])
    # downstream effects on every sensor
    DS = pd.DataFrame([x for r in results for x in r.get("downstream", [])])
    DS["err"] = (DS.twin - DS.true).abs() / DS.sd
    DS["moved"] = DS.true.abs() > 0.05 * DS.sd
    ds_rows = []
    for name, s_ in list(DS.groupby("node")) + [("all", DS)]:
        mv = s_[s_.moved]
        flat = s_[~s_.moved]
        ds_rows.append([("All sensors" if name == "all" else BY_NAME[name].tag + " " + BY_NAME[name].label),
                        f"{len(mv)}/{len(s_)}", f"{s_.err.mean():.3f}",
                        f"{(np.sign(mv.twin) == np.sign(mv.true)).mean() * 100:.0f} %" if len(mv) else "--",
                        f"{mv.graph.mean() * 100:.0f} %" if len(mv) else "--",
                        f"{(~flat.graph).mean() * 100:.0f} %" if len(flat) else "--"])
    ds_err = DS.err.mean()
    ds_sign = (np.sign(DS[DS.moved].twin) == np.sign(DS[DS.moved].true)).mean()

    # recommendations
    R = pd.DataFrame([x for r in results for x in r["rec"]])
    tol = 0.12   # target 10 % plus Monte-Carlo slack of the 500-path truth (SE ~1.3 pt)
    hit = lambda col, lim: f"{(R[col] <= lim).mean() * 100:.0f} %"
    rec_rows = [
        ["CausalTwin smallest intervention", hit("ours_true", 0.10), hit("ours_true", tol),
         f"{R.true_before.mean() * 100:.1f} → {R.ours_true.mean() * 100:.1f}", f"{R.ours_effort.median():.1f}",
         f"{(R.ours_true - R.ours_pred).abs().mean() * 100:.1f}"],
        ["GBM-guided search (same effort metric)", hit("gbm_true", 0.10), hit("gbm_true", tol),
         f"{R.true_before.mean() * 100:.1f} → {R.gbm_true.mean() * 100:.1f}", f"{R.gbm_effort.median():.1f}", "n/a"],
    ]
    gbm_levers = pd.Series([list(m)[0] for m in R.gbm if m]).value_counts().to_dict()
    ours_levers = pd.Series([k for m in R.ours for k in m]).value_counts().to_dict()
    drift_rows, fa_txt, D, sfacts = drift_summary(drift)
    twin_mae = (W.twin - W.true).abs().mean() * 100
    gbm_mae = (W.gbm - W.true).abs().mean() * 100
    ours_f1 = M([r["disc"][methods[0]]["f1"] for r in results])
    gr_f1 = M([r["disc"][methods[2]]["f1"] for r in results])
    out = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "config": {"test_seeds": seeds, "dev_seeds": [1, 2, 3, 4], "history_days": 14, "horizon_min": H, "quick": quick},
        "headline": [
            {"value": f"{ours_f1:.2f}", "label": "causal-graph F1 on unseen plants", "vs": f"pairwise Granger {gr_f1:.2f}"},
            {"value": f"{twin_mae:.1f} pt", "label": "error on effect of an intervention", "vs": f"GBM what-if {gbm_mae:.1f} pt"},
            {"value": hit("ours_true", 0.10), "label": "plans that really bring risk under 10 % on the plant",
             "vs": f"GBM-guided {hit('gbm_true', 0.10)}"},
            {"value": f"{D[D['mode'] != 'acoustic_sensor_drift'].latency_min.median():.0f} min",
             "label": "median time to detect a mechanism change", "vs": fa_txt},
        ],
        "facts": {"downstream_err_sd": float(ds_err), "downstream_sign": float(ds_sign), **sfacts},
        "sections": [
            {"title": "1  Causal discovery", "meta": "directed lagged links vs the plant's true 14 edges",
             "columns": ["Method", "Precision", "Recall", "F1", "SHD"], "rows": disc_rows,
             "note": "Process tiers = the engineer's statement that setpoints, weather and the service clock have no inbound causes. "
                     "Without them the search still finds every true edge but also explains setpoints from their own effects."},
            {"title": "2  Intervention effects", "meta": f"{len(W)} random do(X = x) moves of 10-25 %, truth = Monte-Carlo on the plant",
             "columns": ["Method", "MAE of risk change (pt)", "Corr. with true change", "Sign right (|true| > 1 pt)",
                         "Invented effect of inert levers (pt)"], "rows": wif_rows,
             "note": "Inert levers are the acoustic damping panel and the dehumidifier: they correlate with trips but cannot change them. "
                     "Any non-zero effect there is pure confusion of correlation with causation."},
            {"title": "2b  Mean risk change by lever", "meta": "percentage points, same moves",
             "columns": ["Lever", "True", "CausalTwin", "GBM, input edited"], "rows": per_var},
            {"title": "2c  Downstream effects of the same moves", "meta": "every sensor, 60 min after the move; error in units of that sensor's standard deviation",
             "columns": ["Sensor", "Moves that really changed it", "Twin error (σ)", "Twin sign right (when it changed)",
                         "Graph calls it downstream (when it changed)", "Graph calls it unaffected (when it stayed put)"],
             "rows": ds_rows,
             "note": "Truth is the plant run twice from the same state with shared random numbers, with and without the move. "
                     "'Changed' means a true shift above 0.05 σ. A predictive model has no answer to this question at all: "
                     "it outputs one risk number, not the state of the line."},
            {"title": "3  Recommendations at stressed operating points", "meta": f"{len(R)} high-risk states, target 10 %",
             "columns": ["Planner", "True risk ≤ 10 %", "≤ 12 % (MC slack)", "True risk before → after (%)", "Median effort",
                         "Twin error on plan (pt)"], "rows": rec_rows,
             "note": f"Levers chosen. CausalTwin: {ours_levers}. GBM-guided: {gbm_levers}."},
            {"title": "4  Drift", "meta": "24 clean hours first to count false alarms; latency = when a minute-by-minute monitor raises the alarm",
             "columns": ["Injected change", "Detected", "Median latency", "Worst latency", "Classified correctly",
                         "Graph after 12 h"], "rows": drift_rows,
             "note": drift_note(fa_txt)},
            {"title": "5  Cost", "meta": "laptop CPU, no GPU",
             "columns": ["Step", "Time"],
             "rows": [["Causal discovery, 14 days x 12 variables (20k rows)", f"{M([r['t_discovery'] for r in results]):.2f} s"],
                      ["Twin fit (all mechanisms)", f"{M([r['t_twin_fit'] for r in results]) * 1000:.0f} ms"],
                      ["One what-if (300 Monte-Carlo paths x 60 min)", f"{M([x for r in results for x in r['t_whatif']]) * 1000:.0f} ms"],
                      ["Smallest-intervention search", f"{R.t.median():.1f} s"],
                      ["Twin fault-model holdout AUC (1-min hazard)", f"{M([r['twin_fault_auc'] for r in results]):.3f}"],
                      ["GBM holdout AUC (trip within 60 min)", f"{M([r['gbm_auc'] for r in results]):.3f}"]]},
        ],
        "raw": {"whatif": W.to_dict("records"), "rec": R.drop(columns=["ours", "gbm"]).to_dict("records"), "drift": drift,
                "discovery": [{"seed": r["seed"], **{m: r["disc"][m] for m in methods}} for r in results]},
    }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--rescore", action="store_true", help="re-score saved drift trials only")
    a = ap.parse_args()
    if a.rescore:
        return rescore()
    seeds = [101, 102, 103] if a.quick else list(range(101, 111))
    results = []
    for s in seeds:
        t = time.perf_counter()
        results.append(run_seed(s))
        print(f"seed {s}: {time.perf_counter() - t:.0f}s  "
              f"F1 {results[-1]['disc']['Block-PCMCI + process tiers (ours)']['f1']:.2f}", flush=True)
    drift = []
    for s in (seeds[:2] if a.quick else seeds):
        for mode in FAULTS:
            drift.append(drift_trial(s, mode))
            print("drift", drift[-1], flush=True)
    out = summarise(results, drift, a.quick)
    write(out)


def write(out):
    OUT.mkdir(exist_ok=True)
    (OUT / "benchmark.json").write_text(json.dumps(out, indent=1, default=float), encoding="utf-8")
    md = [f"# Benchmark ({out['generated']})", ""]
    for k in out["headline"]:
        md.append(f"- **{k['value']}** {k['label']} ({k['vs']})")
    for sec in out["sections"]:
        md += ["", f"## {sec['title']}", f"_{sec.get('meta', '')}_", "",
               "| " + " | ".join(sec["columns"]) + " |", "|" + "---|" * len(sec["columns"])]
        md += ["| " + " | ".join(map(str, r)) + " |" for r in sec["rows"]]
        if sec.get("note"):
            md += ["", sec["note"]]
    (OUT / "benchmark.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


def rescore():
    """Re-apply the structure scoring to the saved drift trials without re-running them."""
    out = json.loads((OUT / "benchmark.json").read_text(encoding="utf-8"))
    drift = out["raw"]["drift"]
    for d in drift:
        d["structure_ok"] = structure_correct(d["mode"], [tuple(c) for c in d["edge_changes"]])
    rows, fa_txt, _, facts = drift_summary(drift)
    sec = next(sec for sec in out["sections"] if "Drift" in sec["title"])
    sec["rows"], sec["note"] = rows, drift_note(fa_txt)
    out["facts"].update(facts)
    write(out)

if __name__ == "__main__":
    main()
