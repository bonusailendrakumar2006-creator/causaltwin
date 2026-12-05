"""Ground-truth plant: a CNC spindle line with known causal mechanics.

The causal engine never reads this module's equations. It only sees what a real
plant historian would export: an irregular sensor log and an event log. Keeping
the true mechanics here lets us score discovery and verify interventions against
reality, which is impossible with a field dataset.

All mechanisms act with a one-minute lag. The plant is vectorised over `paths`
so the same code serves as the live line (paths=1) and as a Monte-Carlo oracle
for "what would really have happened" under an intervention.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

# Tag naming follows ISA-5.1: first letter = measured variable, I = indicator, C = controller.
TAGS = {
    "ambient_temp":   ("TT-101", "Hall ambient temperature", "degC"),
    "humidity":       ("MT-102", "Hall relative humidity", "%RH"),
    "load":           ("JC-201", "Spindle load setpoint", "%"),
    "feed_rate":      ("SC-202", "Axis feed rate", "mm/min"),
    "coolant_flow":   ("FC-203", "Coolant flow", "L/min"),
    "motor_current":  ("II-204", "Spindle motor current", "A"),
    "bearing_temp":   ("TI-205", "Front bearing temperature", "degC"),
    "fan_speed":      ("SC-206", "Enclosure fan speed", "%"),
    "vibration":      ("VI-207", "Spindle vibration RMS", "mm/s"),
    "acoustic_level": ("NI-208", "Acoustic emission level", "dB"),
}
SLOW_TAGS = ("ambient_temp", "humidity")  # building BMS, 5-minute logging

# Faults the operator can inject in the demo. None of them is announced to the engine.
FAULT_MODES = {
    "coolant_pump_wear": "Coolant pump impeller wear: each L/min removes less heat",
    "bearing_wear": "Accelerated bearing wear: vibration grows faster with service age",
    "acoustic_sensor_drift": "NI-208 microphone drifts +6 dB (sensor fault, not a machine fault)",
    "fan_controller_fault": "Fan controller fault: in auto mode the enclosure fan sticks near minimum speed and "
                            "no longer follows bearing temperature (a manual override still works)",
}

TRUE_EDGES = {
    ("ambient_temp", "humidity"), ("ambient_temp", "bearing_temp"),
    ("load", "motor_current"), ("feed_rate", "motor_current"), ("feed_rate", "vibration"),
    ("motor_current", "bearing_temp"), ("coolant_flow", "bearing_temp"),
    ("fan_speed", "bearing_temp"), ("bearing_temp", "fan_speed"),
    ("bearing_temp", "vibration"), ("service_age", "vibration"),
    ("vibration", "acoustic_level"),
    ("bearing_temp", "fault"), ("vibration", "fault"),
}


@dataclass
class Mechanics:
    coolant_gain: float = 1.2       # degC removed per L/min (at equilibrium, before fan loop)
    wear_rate: float = 0.004        # mm/s of vibration per service hour
    acoustic_offset: float = 0.0    # sensor bias, dB
    fault_bias: float = -5.6        # logit of per-minute fault hazard at nominal state


def _sigmoid(x):
    return 1.0 / (1.0 + np.exp(-x))


@dataclass
class Plant:
    seed: int = 7
    paths: int = 1
    mech: Mechanics = field(default_factory=Mechanics)
    t: int = 0
    faults: set = field(default_factory=set)
    hold_setpoints: bool = False    # oracle runs: the operator commits to current settings
    overrides: dict = field(default_factory=dict)   # standing operator overrides (fan, damping...)
    committed: set = field(default_factory=set)     # setpoints the operator has been told to hold

    def __post_init__(self):
        self.rng = np.random.default_rng(self.seed)
        n = self.paths
        self.s = {
            "ambient_temp": np.full(n, 24.0), "amb_dev": np.zeros(n),
            "humidity": np.full(n, 70.0),
            "load_sp": np.full(n, 70.0), "feed_sp": np.full(n, 1200.0), "coolant_sp": np.full(n, 18.0),
            "load": np.full(n, 70.0), "feed_rate": np.full(n, 1200.0), "coolant_flow": np.full(n, 18.0),
            "motor_current": np.full(n, 18.5), "bearing_temp": np.full(n, 64.0),
            "fan_speed": np.full(n, 42.0), "vibration": np.full(n, 2.7),
            "acoustic_level": np.full(n, 72.0), "service_age": np.full(n, 30.0),
        }
        self.next_service = np.full(n, 96.0)

    # ------------------------------------------------------------------ faults
    def inject(self, mode: str):
        if mode not in FAULT_MODES:
            raise ValueError(mode)
        self.faults.add(mode)
        if mode == "coolant_pump_wear":
            self.mech.coolant_gain = 0.7
        elif mode == "bearing_wear":
            self.mech.wear_rate = 0.016
        elif mode == "acoustic_sensor_drift":
            self.mech.acoustic_offset = 6.0

    def apply(self, moves: dict):
        """Operator implements a plan: setpoints move, anything else becomes a standing override."""
        for var, value in moves.items():
            sp = {"load": "load_sp", "feed_rate": "feed_sp", "coolant_flow": "coolant_sp"}.get(var)
            if sp:
                self.s[sp][:] = value
                self.committed.add(sp)
                self.overrides.pop(var, None)
            else:
                self.overrides[var] = float(value)

    def setpoint(self, var: str):
        """What the control system is holding a lever at (setpoint or standing override), if anything."""
        sp = {"load": "load_sp", "feed_rate": "feed_sp", "coolant_flow": "coolant_sp"}.get(var)
        if sp:
            return float(self.s[sp][0])
        return self.overrides.get(var)

    def clear_faults(self):
        self.faults.clear()
        self.mech = Mechanics(fault_bias=self.mech.fault_bias)

    # ------------------------------------------------------------- dynamics
    def _tick(self, do: dict | None = None):
        """Advance one minute. `do` pins variables (the do-operator), e.g. {'load': 60}."""
        s, m, r, n = self.s, self.mech, self.rng, self.paths
        do = {**self.overrides, **(do or {})}
        g = lambda sd: r.normal(0.0, sd, n)
        p = {k: v.copy() for k, v in s.items()}  # previous minute, all reads lag by one

        def pin(name, value):
            s[name] = np.broadcast_to(np.asarray(do.get(name, value), float), (n,)).copy()

        s["amb_dev"] = 0.985 * p["amb_dev"] + g(0.12)
        pin("ambient_temp", 24 + 6 * np.sin(2 * np.pi * (self.t - 480) / 1440) + p["amb_dev"])
        pin("humidity", 0.9 * p["humidity"] + 0.1 * (70 - 1.8 * (p["ambient_temp"] - 24)) + g(0.4))

        # Operators move setpoints a few times per shift; actuals scatter around them.
        for sp, lo, hi in (("load_sp", 50, 95), ("feed_sp", 900, 1500), ("coolant_sp", 12, 24)):
            jump = (r.random(n) < 1 / 140) & (not self.hold_setpoints) & (sp not in self.committed)
            s[sp] = np.where(jump, r.uniform(lo, hi, n), p[sp])
        pin("load", s["load_sp"] + g(1.2))
        pin("feed_rate", s["feed_sp"] + g(15))
        pin("coolant_flow", s["coolant_sp"] + g(0.3))

        pin("motor_current", 0.5 * p["motor_current"]
            + 0.5 * (2 + 0.15 * p["load"] + 0.005 * p["feed_rate"]) + g(0.3))
        eq_bt = (50 + 1.6 * p["motor_current"] + 0.5 * p["ambient_temp"]
                 - m.coolant_gain * p["coolant_flow"] - 0.12 * p["fan_speed"])
        pin("bearing_temp", 0.85 * p["bearing_temp"] + 0.15 * eq_bt + g(0.35))
        # Fan is a P-controller on bearing temperature: the classic reverse-causation trap.
        # With the controller fault the link bearing_temp -> fan_speed is physically gone.
        fan_cmd = 12.0 if "fan_controller_fault" in self.faults else np.clip(20 + 2.5 * (p["bearing_temp"] - 55), 10, 100)
        pin("fan_speed", 0.6 * p["fan_speed"] + 0.4 * fan_cmd + g(1.5))
        pin("vibration", 0.6 * p["vibration"] + 0.4 * (
            0.8 + 0.0012 * p["feed_rate"] + 0.05 * (p["bearing_temp"] - 60)
            + m.wear_rate * p["service_age"]) + g(0.06))
        # Pure symptom: nothing downstream reads it.
        pin("acoustic_level", 0.3 * p["acoustic_level"] + 0.7 * (56 + 6 * p["vibration"])
            + m.acoustic_offset + g(0.8))

        hazard = _sigmoid(m.fault_bias + 0.30 * (p["bearing_temp"] - 65) + 3.0 * (p["vibration"] - 2.7))
        fault = r.random(n) < hazard

        s["service_age"] = p["service_age"] + 1 / 60
        service = s["service_age"] >= self.next_service
        s["service_age"] = np.where(service, 0.0, s["service_age"])
        self.next_service = np.where(service, r.uniform(72, 120, n), self.next_service)
        self.t += 1
        return hazard, fault, service

    # ------------------------------------------------------------ historian
    def run(self, minutes: int, start: pd.Timestamp, dropout: float = 0.004, do_fn=None):
        """Run the live line and export it the way a historian would (paths must be 1).
        `do_fn(k) -> dict` drives setpoints during a planned experiment."""
        assert self.paths == 1
        rows, events = [], []
        for k in range(minutes):
            _, fault, service = self._tick(do_fn(k) if do_fn else None)
            ts = start + pd.Timedelta(minutes=self.t)
            row = {"timestamp": ts}
            for name in TAGS:
                if name in SLOW_TAGS and self.t % 5:
                    continue
                if self.rng.random() < dropout:
                    continue
                row[TAGS[name][0]] = round(float(self.s[name][0]), 3)
            rows.append(row)
            if fault[0]:
                events.append({"timestamp": ts, "event": "SPINDLE_FAULT", "source": "XA-300"})
            if service[0]:
                events.append({"timestamp": ts, "event": "MAINTENANCE", "source": "CMMS"})
        ev = pd.DataFrame(events, columns=["timestamp", "event", "source"])
        ev["timestamp"] = pd.to_datetime(ev["timestamp"])
        return pd.DataFrame(rows), ev

    # --------------------------------------------------------------- oracle
    def true_risk(self, do: dict | None, horizon: int = 60, paths: int = 400, seed: int = 0):
        """P(fault within horizon) under do(), estimated on clones of the live state with the
        operator's other settings held, i.e. the same question the twin answers."""
        twin = self.fork(paths, seed)
        twin.hold_setpoints = True
        surv = np.ones(paths)
        for _ in range(horizon):
            h, _, _ = twin._tick(do)
            surv *= 1 - h
        return float(1 - surv.mean())

    def true_effect(self, do: dict, horizon: int = 60, paths: int = 300, seed: int = 0, tail: int = 5):
        """Ground truth for downstream effects: mean of every sensor over the last `tail` minutes
        of the horizon, without and with do(), on clones sharing their random numbers."""
        out = {}
        for key, d in (("base", None), ("do", do)):
            twin = self.fork(paths, seed)
            twin.hold_setpoints = True
            acc = {n: 0.0 for n in TAGS}
            for k in range(horizon):
                twin._tick(d)
                if k >= horizon - tail:
                    for n in TAGS:
                        acc[n] += float(twin.s[n].mean()) / tail
            out[key] = acc
        return {n: out["do"][n] - out["base"][n] for n in TAGS}

    def fork(self, paths: int, seed: int) -> "Plant":
        c = copy.copy(self)
        c.paths, c.mech, c.faults = paths, copy.copy(self.mech), set(self.faults)
        c.overrides = dict(self.overrides)
        c.rng = np.random.default_rng(seed)
        c.s = {k: np.repeat(v[:1], paths) for k, v in self.s.items()}
        c.next_service = np.repeat(self.next_service[:1], paths)
        return c
