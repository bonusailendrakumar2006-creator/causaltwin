"""Process schema: what an engineer knows before any data arrives.

Roles drive both discovery (background-knowledge tiers) and the recommender
(only actionable variables can be moved, within bounds, at a cost).

role      inbound links            in a forward rollout
--------  -----------------------  ----------------------------------
setpoint  none (operator decides)   held at last value unless intervened
exogenous own past only             evolves by its own mechanism
clock     none                      advances deterministically
state     anything                  evolves by its fitted mechanism
target    anything                  produces the fault hazard
"""
from __future__ import annotations

from dataclasses import dataclass

from .plant import TAGS


@dataclass(frozen=True)
class Var:
    name: str
    role: str
    tag: str
    label: str
    unit: str
    lever: str | None = None        # how an operator would move it, if actionable
    bounds: tuple[float, float] | None = None
    cost: float = 1.0               # effort per 1 % change (production, energy, wear)


def _v(name, role, lever=None, bounds=None, cost=1.0):
    tag, label, unit = TAGS.get(name, ("", name, ""))
    return Var(name, role, tag, label, unit, lever, bounds, cost)


SCHEMA = [
    _v("ambient_temp", "exogenous"),
    _v("humidity", "state", "Run hall dehumidifier", (40, 85), 0.8),
    _v("load", "setpoint", "Lower spindle load setpoint", (45, 100), 1.0),
    _v("feed_rate", "setpoint", "Reduce axis feed rate", (800, 1600), 1.0),
    _v("coolant_flow", "setpoint", "Raise coolant flow", (10, 26), 0.5),
    _v("motor_current", "state"),
    _v("bearing_temp", "state"),
    _v("fan_speed", "state", "Override enclosure fan", (10, 100), 0.3),
    _v("vibration", "state"),
    _v("acoustic_level", "state", "Fit acoustic damping panel", (50, 90), 0.6),
    Var("service_age", "clock", "KI-209", "Hours since service (CMMS)", "h"),
    Var("fault", "target", "XA-300", "Spindle fault trip", "event"),
]
BY_NAME = {v.name: v for v in SCHEMA}
NAMES = [v.name for v in SCHEMA]
ROOTS = tuple(v.name for v in SCHEMA if v.role in ("setpoint", "exogenous", "clock"))
ACTIONABLE = [v for v in SCHEMA if v.lever]
TARGET = "fault"
