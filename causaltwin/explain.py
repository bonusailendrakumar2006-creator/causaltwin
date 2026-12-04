"""Why the twin believes what it believes.

* Path attribution: in a linear SCM a change propagates as the product of edge
  gains along each directed path. Gains are steady-state (an edge's lag
  coefficients divided by 1 - the target's own autoregression), and a node on a
  feedback loop is scaled by 1 / (1 - loop gain), which is why the fan's effect
  on bearing temperature is smaller than its raw coefficient suggests.
* Variable verdicts contrast what correlation says with what intervention says.
"""
from __future__ import annotations

import numpy as np

from .discovery import CausalGraph
from .schema import BY_NAME, TARGET
from .twin import Twin


def _adj(graph: CausalGraph):
    adj: dict[str, list[str]] = {}
    for l in graph.edges():
        adj.setdefault(l.source, []).append(l.target)
    return adj


def paths_to(graph: CausalGraph, src: str, dst: str = TARGET, max_len: int = 6):
    adj, out = _adj(graph), []

    def walk(node, path):
        if node == dst:
            out.append(path)
            return
        if len(path) > max_len:
            return
        for nxt in adj.get(node, []):
            if nxt not in path:
                walk(nxt, path + [nxt])

    walk(src, [src])
    return out


def descendants(graph: CausalGraph, src: str) -> set[str]:
    adj, seen, stack = _adj(graph), set(), [src]
    while stack:
        for n in adj.get(stack.pop(), []):
            if n not in seen:
                seen.add(n)
                stack.append(n)
    seen.discard(src)
    return seen


def loop_factor(twin: Twin, node: str, pinned: set[str] = frozenset()) -> float:
    """1 / (1 - sum of 2-cycle gains through node). A pinned partner breaks its loop."""
    edges, g = twin.graph.edge_set(), 0.0
    for a, b in edges:
        if a == node and b not in pinned and (b, node) in edges:
            g += twin.long_run_gain(node, b) * twin.long_run_gain(b, node)
    return 1.0 / max(1 - g, 0.05)


def attribute(twin: Twin, src: str):
    """Share of src's effect on the fault logit carried by each causal path."""
    rows = []
    for p in paths_to(twin.graph, src):
        gain = 1.0
        for a, b in zip(p, p[1:]):
            gain *= twin.long_run_gain(a, b)
            if b != TARGET:
                gain *= loop_factor(twin, b, pinned=set(p))
        rows.append({"path": p, "gain": gain})
    tot = sum(abs(r["gain"]) for r in rows) or 1.0
    for r in rows:
        r["share"] = abs(r["gain"]) / tot
    return sorted(rows, key=lambda r: -r["share"])


def describe_path(path):
    return " → ".join(BY_NAME[n].tag if n in BY_NAME else n for n in path)


def verdicts(graph: CausalGraph, corr: dict, effect_up: dict, threshold: float = 0.05):
    """Per variable: correlation with upcoming faults vs. relative change in fault risk
    when the variable is raised 10 % by intervention."""
    fault_parents = set(graph.parents(TARGET))
    causes = {n for n in graph.variables if n != TARGET and paths_to(graph, n)}
    upstream_of_cause = set()
    for c in fault_parents:
        upstream_of_cause |= {n for n in graph.variables if c in descendants(graph, n)}
    out = {}
    for n, c in corr.items():
        e = effect_up.get(n, 0.0)
        if n in causes and abs(e) >= threshold:
            kind = "cause"
            if np.sign(c) != np.sign(e) and abs(c) > 0.1:
                kind = "cause-sign-flip"
        elif abs(c) > 0.1 and any(n in descendants(graph, p) for p in fault_parents | {TARGET}):
            kind = "symptom"
        elif abs(c) > 0.1:
            kind = "confounded"
        else:
            kind = "none"
        out[n] = {"corr": round(float(c), 3), "effect_up10": round(float(e), 4), "verdict": kind}
    return out
