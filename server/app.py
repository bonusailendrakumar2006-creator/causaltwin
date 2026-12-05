"""HTTP layer. Thin on purpose: every decision lives in causaltwin.engine."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from causaltwin.engine import Engine
from causaltwin.plant import FAULT_MODES
from causaltwin.schema import ACTIONABLE, BY_NAME

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
RESULTS = ROOT / "results"

app = FastAPI(title="CausalTwin", docs_url="/api/docs")


@app.middleware("http")
async def revalidate(request, call_next):
    """The HMI is a handful of small files: always revalidate so a restarted server never
    runs against a stale script in the operator's browser."""
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache"
    return response
engine = Engine(seed=int(os.environ.get("CT_SEED", 21)))


def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if math.isnan(o) or math.isinf(o) else float(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def ok(payload) -> Response:
    return Response(json.dumps(_clean(payload), ensure_ascii=False), media_type="application/json")


class Advance(BaseModel):
    minutes: int = 60


class Moves(BaseModel):
    moves: dict[str, float]
    verify: bool = True


class Target(BaseModel):
    target: float = 0.10


class Lever(BaseModel):
    var: str


class Mode(BaseModel):
    mode: str


def _check_moves(moves):
    allowed = {v.name for v in ACTIONABLE}
    bad = [k for k in moves if k not in allowed]
    if bad:
        raise HTTPException(400, f"not actionable: {bad}")
    for k, v in moves.items():
        lo, hi = BY_NAME[k].bounds
        if not lo <= v <= hi:
            raise HTTPException(400, f"{k}={v} outside [{lo}, {hi}]")


@app.get("/api/state")
def state():
    return ok(engine.snapshot())


@app.post("/api/advance")
def advance(a: Advance):
    if not 1 <= a.minutes <= 7 * 1440:
        raise HTTPException(400, "minutes out of range")
    engine.advance(a.minutes)
    return ok(engine.snapshot())


@app.post("/api/whatif")
def whatif(m: Moves):
    _check_moves(m.moves)
    return ok(engine.whatif(m.moves, m.verify))


@app.post("/api/recommend")
def recommend(t: Target):
    if not 0.005 <= t.target <= 0.9:
        raise HTTPException(400, "target must be between 0.5 % and 90 %")
    return ok(engine.recommend(t.target))


@app.post("/api/apply")
def apply(m: Moves):
    _check_moves(m.moves)
    engine.apply(m.moves)
    return ok(engine.snapshot())


@app.post("/api/release")
def release():
    engine.release_overrides()
    return ok(engine.snapshot())


@app.post("/api/experiment")
def experiment(l: Lever):
    if l.var not in {v.name for v in ACTIONABLE}:
        raise HTTPException(400, "unknown lever")
    return ok(engine.experiment(l.var))


@app.post("/api/identify")
def identify(l: Lever):
    if l.var not in {v.name for v in ACTIONABLE}:
        raise HTTPException(400, "unknown lever")
    res = engine.identify(l.var)
    return ok({"result": res, "state": engine.snapshot()})


@app.post("/api/inject")
def inject(m: Mode):
    if m.mode not in FAULT_MODES:
        raise HTTPException(400, "unknown fault mode")
    engine.inject(m.mode)
    return ok(engine.snapshot())


@app.post("/api/reset")
def reset():
    engine.reset_faults()
    return ok(engine.snapshot())


@app.post("/api/rebuild")
def rebuild():
    engine.rebuild("manual rebuild")
    return ok(engine.snapshot())


@app.get("/api/benchmark")
def benchmark():
    f = RESULTS / "benchmark.json"
    if not f.exists():
        raise HTTPException(404, "run `python -m benchmarks.run` first")
    return Response(f.read_text(encoding="utf-8"), media_type="application/json")


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


app.mount("/", StaticFiles(directory=WEB), name="web")
