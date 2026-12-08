# CausalTwin

**AI that finds out *why* a machine is failing, and the smallest change that stops it.**
SpectoV National Hackathon 2026 · AI track · problem statement SNH-AI-01.

A predictive model tells an operator *"a spindle trip is coming, and the fan is running
fast"*. CausalTwin tells them *"the front bearing's cooling mechanism changed at 00:01.
Raising coolant flow from 15.8 to 26 L/min and lowering the load setpoint from 59.5 to 52 %
is predicted to cut the trip risk from 89 % to 8.5 %. The dehumidifier and the damping panel
produce negligible improvement. Turning the fan down, as its correlation suggests, would raise
the risk to 98 %. And the coolant estimate rests on a slope nobody has measured since the
change, so here is the 8-hour experiment that checks it."*

It learns a causal graph from raw historian data, fits a structural causal model on top of
it (the twin), answers `do(X = x)` questions with uncertainty bands, searches for the cheapest
intervention, and keeps itself honest when the machine changes. When it is unsure, it designs
the experiment that settles the question.

![operator screen, six hours after a coolant pump started wearing](docs/img/operate-drift.png)

---

## Results on 10 plants never seen during development

Thresholds were tuned on plants 1-4; everything below is on plants 101-110. Ground truth comes
from the plant simulator, which the engine never reads (see *Why a simulator*).

| CausalTwin | Measure | Baseline |
|---|---|---|
| **0.98** | causal-graph F1 on unseen plants | pairwise Granger 0.42 |
| **1.3 pt** | error on effect of an intervention | GBM what-if 8.2 pt |
| **83 %** | plans that really bring risk under 10 % on the plant | GBM-guided 47 % |
| **9 min** | median time to detect a mechanism change | 2 false alarms in 240 clean hours |

Beyond the risk number: every downstream sensor's response to a move is predicted within 0.02 σ of the plant's true change, with the sign right in 100 % of cases that changed. When a fault breaks a causal link, the right link is removed on 10/10 plants (median 3 h), and after the 30 other faults no true link is lost and none invented (30/30).

Full tables: [`results/benchmark.md`](results/benchmark.md), or the **Evidence** tab in the app.

## What it does

| Hackathon output | Where |
|---|---|
| Causal AI engine | `causaltwin/discovery.py`: block-PCMCI with FDR control, process tiers, bootstrap stability |
| Dynamic causal graph | rebuilt every 12 h and on drift. When a mechanism changes, its causal parents are re-tested on post-change rows only: a link that broke is removed, a new one is added, and the mechanism is re-learned on the new structure. Edge changes go to the engine journal; **Operate** tab |
| What-if simulator | `causaltwin/twin.py`: SCM with `do()` rollouts, Monte-Carlo with common random numbers, 8-member ensemble gives the 90 % band. Predicts the fault risk **and every downstream sensor**, each with a band, next to the plant's true change |
| Intervention recommendations | `causaltwin/recommend.py`: smallest-effort plan over actionable levers, every plan replayed against the plant. The answer is written in the problem statement's own form: *"Raising X by n % is predicted to cut the risk from a to b; changing Z produces negligible improvement"* |
| Confidence and explanations | path attribution, correlation-vs-intervention verdicts, unverified-slope warnings (`causaltwin/explain.py`); an **interventional check** on the Model tab tests the graph and the twin against a randomised experiment |
| Demo on simulated data | `causaltwin/plant.py`: CNC spindle line with three planted traps; 14-day historian export |

### The three traps

| Variable | Correlation with trips | Truth | CausalTwin verdict |
|---|---|---|---|
| SC-206 enclosure fan | +0.58 | raising it *lowers* risk (fan reacts to heat) | sign flip |
| NI-208 acoustic level | +0.54 | no effect (it only hears vibration) | symptom |
| MT-102 humidity | -0.24 | no effect (shares a cause: hot afternoons) | confounded |

A correlational model, or SHAP on one, recommends acting on all three.

### When the machine changes

1. The residual monitor sees one mechanism drift (|mean z| > 1.5 over 30 min) and estimates
   the change point by maximum likelihood.
2. If the node has a causal path to the fault, it is a **machine** change. The mechanism is
   re-levelled at once, and its slopes are marked *unverified*, which widens the ensemble.
   If it has no such path, it is an **instrument** issue and the risk does not move.
3. Every plan that depends on an unverified slope says so and offers **Identify**: an 8-hour
   switchback experiment (lever ±10 % in 30-min blocks, other settings held) that measures the
   real closed-loop effect and recalibrates the slope.
4. Once enough post-change data exists, the changed node's causal parents are re-tested on that
   data alone. A link is removed only if the data show no trace of it *and* the test would have
   caught it with 99 % certainty at half its old strength, so a link that merely weakened (pump
   wear) is kept, and one that broke (a fan controller stuck in auto) is removed.

## Run it

Python 3.11+ on any laptop. No GPU, no API keys, no internet at runtime.

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn server.app:app --port 8765
```

Open <http://localhost:8765>. The first start simulates 14 days of history and builds the
model (about 10 s).

**Demo path:** Sim → *coolant pump wear* → Inject → **+6 h** (drift on TI-205 is detected) →
**Search** (plans carry an unverified-slope warning: twin 8.5 %, plant truth 19 %) → **Apply** the
plan to make the line safer → **Identify FC-203** → **Search** again (twin and plant truth now
agree within about 1.5 points). For a structural change: *fan controller fault* → **+6 h**, and the
link TI-205 → SC-206 disappears from the graph. A timed narration is in
[`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md).

```powershell
python -m pytest -q                 # 13 behavioural tests
python -m benchmarks.run --quick    # 3 plants, ~2 min
python -m benchmarks.run            # 10 plants, ~30 min -> results/benchmark.{json,md}
```

## Layout

```
causaltwin/
  plant.py       ground-truth simulator (only the benchmark and the demo harness read it)
  ingest.py      historian export -> 1-min table; events -> fault flag, hours since service
  schema.py      tags, process tiers, actionable limits and costs  (what an engineer fills in)
  discovery.py   block-PCMCI: PC1 + MCI, F-test / logistic LR test, BH-FDR, bootstrap stability
  twin.py        SCM mechanisms, do() rollouts, risk, ensemble
  explain.py     path attribution, feedback-loop factor, verdicts
  recommend.py   smallest intervention search
  experiment.py  switchback experiment design and analysis
  engine.py      streaming, rebuilds, drift detection, re-identification
  baselines.py   GBM predictor + naive what-if, pairwise Granger, correlation graph
server/app.py    FastAPI, JSON API
web/             operator HMI: vanilla JS + SVG, no framework, no CDN
benchmarks/      held-out evaluation
docs/HOW_IT_WORKS.md   walkthrough and jury Q&A
demo/            scripted recording + narration that produce the demo video
```

## Why a simulator

Causal claims cannot be scored on real data, because nobody knows the true causes. The plant
gives a known graph and an oracle for `P(fault | do(X))`. The engine consumes only what a
historian exports (sensor CSV with mixed rates and gaps, plus an alarm and work-order log),
so a real line plugs in by mapping its tags in `schema.py`.

## Disclosure

* Third-party libraries: NumPy, pandas, SciPy, scikit-learn (the GBM baseline only), FastAPI,
  Uvicorn, pydantic, pytest. Fonts are system fonts (Bahnschrift, Cascadia Mono / Consolas).
* PCMCI follows Runge et al., *Detecting and quantifying causal associations in large nonlinear
  time series datasets*, Science Advances 2019. It is re-implemented here with block tests; the
  `tigramite` package is not used.
* No LLM, no pretrained model, no external dataset. AI coding assistance was used during
  development, as the rules allow.
* Demo video: a real recording of this app, driven by `demo/record.js` (Playwright) so the clicks
  are reproducible. The narration is a synthetic voice made offline with Kokoro (`demo/narrate.py`);
  every number it quotes is read off the screen in the same run.
