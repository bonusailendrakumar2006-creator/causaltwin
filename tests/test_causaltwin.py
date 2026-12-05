"""Behavioural tests: each one pins a claim the project makes."""
import numpy as np
import pandas as pd
import pytest

from causaltwin.discovery import PCMCI, _bh, block_test
from causaltwin.explain import attribute, verdicts
from causaltwin.ingest import align, time_to_event_label
from causaltwin.plant import TRUE_EDGES, Plant
from causaltwin.recommend import recommend
from causaltwin.schema import NAMES, ROOTS, TARGET
from causaltwin.twin import Twin

T0 = pd.Timestamp("2026-11-20")


@pytest.fixture(scope="module")
def world():
    plant = Plant(seed=4)
    s, e = plant.run(14 * 1440, T0)
    df = align(s, e, service_age0=30.0)[NAMES]
    X = df.to_numpy()
    g = PCMCI().fit(X, NAMES, binary=(TARGET,), exogenous=ROOTS)
    return plant, df, X, g, Twin(g).fit(X)


def test_ingest_turns_events_into_variables():
    s = pd.DataFrame({"timestamp": pd.date_range(T0, periods=10, freq="1min"), "TI-205": np.arange(10.0)})
    s.loc[3, "TI-205"] = np.nan
    e = pd.DataFrame({"timestamp": [T0 + pd.Timedelta(minutes=4), T0 + pd.Timedelta(minutes=6)],
                      "event": ["MAINTENANCE", "SPINDLE_FAULT"], "source": ["CMMS", "XA-300"]})
    df = align(s, e, service_age0=5.0)
    assert df.loc[T0 + pd.Timedelta(minutes=3), "bearing_temp"] == 3.0          # gap interpolated
    assert df["fault"].sum() == 1
    assert df.loc[T0 + pd.Timedelta(minutes=4), "service_age"] == 0.0           # clock reset
    assert df.loc[T0, "service_age"] == 5.0


def test_time_to_event_label():
    f = pd.Series([0, 0, 0, 1, 0, 0])
    assert time_to_event_label(f, 2).tolist() == [0, 1, 1, 0, 0, 0]


def test_bh_is_monotone_and_bounded():
    p = np.array([0.001, 0.04, 0.03, 0.5])
    q = _bh(p)
    assert np.all(q >= p) and np.all(q <= 1)
    assert np.all(np.diff(q[np.argsort(p)]) >= 0)


def test_block_test_separates_cause_from_noise():
    rng = np.random.default_rng(0)
    x = rng.normal(size=(4000, 2))
    y = 0.3 * x[:, 0] + rng.normal(size=4000)
    assert block_test(x, y, None, False)[1] < 1e-10
    assert block_test(rng.normal(size=(4000, 2)), y, None, False)[1] > 1e-3


def test_discovery_recovers_true_graph(world):
    _, _, _, g, _ = world
    est = g.edge_set()
    tp = len(est & TRUE_EDGES)
    assert tp / len(TRUE_EDGES) >= 0.95
    assert tp / len(est) >= 0.85


def test_traps_are_not_causes(world):
    _, _, _, g, _ = world
    parents = set(g.parents(TARGET))
    assert {"bearing_temp", "vibration"} <= parents
    assert not parents & {"acoustic_level", "fan_speed", "humidity"}


def test_twin_learns_physical_gains(world):
    *_, tw = world
    assert tw.long_run_gain("coolant_flow", "bearing_temp") == pytest.approx(-1.2, abs=0.2)
    assert tw.long_run_gain("motor_current", "bearing_temp") == pytest.approx(1.6, abs=0.25)


def test_interventions_match_the_plant(world):
    plant, df, X, g, tw = world
    cur = dict(zip(NAMES, X[-1]))
    scen = [{}, {"coolant_flow": cur["coolant_flow"] * 1.2}, {"acoustic_level": cur["acoustic_level"] - 10}]
    r = tw.risk(X, scen, paths=400)
    truth = [plant.true_risk(s, paths=600) for s in scen]
    assert abs(r[0] - truth[0]) < 0.05
    assert abs((r[1] - r[0]) - (truth[1] - truth[0])) < 0.05
    assert r[2] == pytest.approx(r[0], abs=1e-9)          # inert lever: exactly no effect


def test_fan_is_a_sign_flip(world):
    _, df, X, g, tw = world
    y = time_to_event_label(df[TARGET], 60)
    corr = {"fan_speed": float(np.corrcoef(df.fan_speed, y)[0, 1])}
    cur = dict(zip(NAMES, X[-1]))
    r = tw.risk(X, [{}, {"fan_speed": cur["fan_speed"] * 1.1}], paths=400)
    v = verdicts(g, corr, {"fan_speed": (r[1] - r[0]) / r[0]})
    assert corr["fan_speed"] > 0.3 and v["fan_speed"]["verdict"] == "cause-sign-flip"


def test_attribution_shares_sum_to_one(world):
    *_, tw = world
    shares = [a["share"] for a in attribute(tw, "feed_rate")]
    assert len(shares) >= 2 and sum(shares) == pytest.approx(1.0)


def test_recommendation_meets_target_on_the_plant(world):
    plant, _, X, _, tw = world
    plant.s["load_sp"][:] = 88
    plant.s["coolant_sp"][:] = 14
    plant.run(75, T0)
    snap = lambda: [float(plant.s[n][0]) if n != TARGET else 0.0 for n in NAMES]
    a = snap(); plant.run(1, T0); hist = np.array([a, snap()])
    cur = dict(zip(NAMES, hist[-1]))
    base, plans, *_ = recommend(tw, hist, cur, 0.15)
    assert base > 0.15 and plans and plans[0].meets_target
    assert plant.true_risk(plans[0].moves, paths=600) < 0.2


def test_drift_is_caught_and_experiment_recalibrates_the_slope():
    from causaltwin.engine import Engine
    from causaltwin.twin import mech_gain
    e = Engine(seed=21, boot=0)
    t_inject = e.now
    e.inject("coolant_pump_wear")              # true coolant gain 1.2 -> 0.84 degC per L/min
    e.advance(360)
    d = e.drift["bearing_temp"]
    assert d["kind"] == "machine"
    assert 0 <= (pd.Timestamp(d["since"]) - t_inject).total_seconds() / 60 <= 5      # onset found
    assert (pd.Timestamp(d["detected"]) - t_inject).total_seconds() / 60 <= 30      # alarm fast
    assert d["gains"]["coolant_flow"][0] == pytest.approx(-1.2, abs=0.1)           # prior from clean rows
    e.apply({"coolant_flow": 24.0, "fan_speed": 70.0})
    e.identify("coolant_flow")
    g = mech_gain(e.ens.main.mech["bearing_temp"], "coolant_flow", e.ens.main.L)
    assert g == pytest.approx(-0.84, abs=0.15)
    assert "coolant_flow" in e.drift["bearing_temp"]["verified"]


def test_broken_link_is_removed_and_weakened_link_is_kept():
    """The graph itself updates: a controller fault cuts TI-205 -> SC-206 and only that link goes;
    pump wear only weakens FC-203 -> TI-205, and the link must stay."""
    from causaltwin.engine import Engine
    e = Engine(seed=7, boot=0)
    e.inject("fan_controller_fault")
    e.advance(360)
    assert e.drift["fan_speed"]["state"] == "re-learned"
    assert ("bearing_temp", "fan_speed") not in e.graph.edge_set()
    assert "bearing_temp" not in e.ens.main.mech["fan_speed"].parents
    changes = [j for j in e.changelog if j["kind"] in ("edge-", "edge+")]
    assert len(changes) == 1 and "TI-205 → SC-206" in changes[0]["text"]

    e = Engine(seed=102, boot=0)
    e.inject("coolant_pump_wear")
    e.advance(360)
    assert ("coolant_flow", "bearing_temp") in e.graph.edge_set()
    assert not [j for j in e.changelog if j["kind"] in ("edge-", "edge+")]
