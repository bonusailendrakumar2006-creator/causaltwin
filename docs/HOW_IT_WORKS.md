# How CausalTwin works

A walk through the system in the order data flows, then the questions a jury is
likely to ask. Read this once with the code open beside it.

---

## 0. The problem in one picture

A spindle trips (fault alarm XA-300). Ten sensors move around it. A normal ML
model learns *"when the fan runs fast and the microphone is loud, a trip is
coming"*. That is true, and useless: turning the fan down makes things worse
(the fan is fast **because** the bearing is hot), and a quieter microphone
changes nothing (it only *hears* the vibration).

The operator needs the opposite kind of answer: **which knob, moved by how much,
actually prevents the trip.** That is an interventional question,
P(fault | do(X = x)), not a correlational one, P(fault | X = x). CausalTwin
answers it.

---

## 1. The plant (`causaltwin/plant.py`)

We cannot score causal discovery on a real dataset because nobody knows the true
causes. So the repo contains a **simulated CNC spindle line** whose equations we
wrote, and the engine never reads them. It only sees what a plant historian
exports:

* a sensor log with mixed sample rates (building sensors every 5 min, machine
  sensors every minute) and random gaps;
* an event log: `SPINDLE_FAULT` alarms and `MAINTENANCE` work orders.

The plant hides three traps on purpose:

| Trap | Why it fools correlation |
|---|---|
| **Fan speed (SC-206)** | A controller raises the fan when the bearing is hot. Fan and trips rise together (corr +0.58), but raising the fan *lowers* risk. **Reverse causation.** |
| **Acoustic level (NI-208)** | The microphone hears vibration. Corr +0.54 with trips, zero causal effect. **Symptom.** |
| **Humidity (MT-102)** | Hot afternoons lower humidity and raise bearing temperature. Humidity correlates with trips through that shared cause. **Confounding.** |

Because we own the plant, we can also ask it *"what would really happen if the
operator did X?"* (`Plant.true_risk`). That is the oracle every number in the
benchmark is checked against. On a real line this oracle does not exist; that is
exactly why a twin is needed.

## 2. Ingestion (`causaltwin/ingest.py`)

`align()` puts everything on a 1-minute grid. Short gaps are interpolated, slow
sensors are carried forward, and events become variables:

* `MAINTENANCE` → `service_age` (hours since last service, resets to 0);
* `SPINDLE_FAULT` → `fault` (0/1 per minute).

So "heterogeneous time-series and event data" becomes one table the causal search
can use. Bearing wear really does depend on hours since service, and the search
finds that link.

## 3. Causal discovery (`causaltwin/discovery.py`)

We use **PCMCI** (Runge et al., *Science Advances*, 2019), the standard
method for causal discovery in time series, written from scratch with one
important change.

**The idea.** X causes Y if X's past still helps predict Y's present after you
account for everything else that could explain Y. "Everything else" is the key
difference from Granger causality, which tests each pair alone and therefore
calls every correlated pair causal.

**Two stages per target variable Y:**

1. **PC1.** Start with every variable's past as a candidate parent. Remove a
   candidate if it becomes independent of Y once you condition on the strongest
   other candidates (0, then 1, 2, 3, 4 conditions). This leaves a small superset
   of the true parents.
2. **MCI** (momentary conditional independence). Test each link X → Y again,
   conditioning on Y's parents **and X's own parents**. Conditioning on the
   driver's own causes removes the false links that autocorrelation creates.

**Our change: block tests.** Plant signals are slow (a bearing takes minutes to
heat up), so X(t-1) and X(t-2) are almost the same number. Testing them one lag
at a time makes each lag "explain away" the other and the true link disappears.
We first saw exactly that: the fault links vanished. So we test **all lags of a
variable together**:

* continuous target → partial **F-test** (does adding X's lag block reduce the residual error?);
* binary fault target → **logistic likelihood-ratio test**. A linear test on a
  1 %-rate event has almost no power. Effect size is **Nagelkerke R²**, because
  plain Cox-Snell R² cannot exceed ~0.1 for a rare event and would hide every
  fault link behind a threshold.

**Multiple testing.** 89 tests run at once, so p-values are corrected with
Benjamini-Hochberg (false discovery rate). A link must also clear a minimum effect
size (partial r ≥ 0.05). With 20,000 samples even a meaningless wiggle is
"significant", so significance alone is not enough.

**Process tiers (background knowledge).** The engineer states that setpoints,
weather and the service clock have no causes inside the machine. This is standard
practice (tiered background knowledge). The benchmark reports results with and
without it.

**Confidence per link.** The whole search is re-run on block-bootstrap resamples
(blocks of 4 hours, which keeps time order inside each block). Stability is the
fraction of resamples where the link survives. Links below 60 % are drawn dashed.

## 4. The digital twin (`causaltwin/twin.py`)

On top of the discovered graph we fit a **structural causal model**:

    x_j(t) = f_j( parents_j(t-1), parents_j(t-2) ) + noise_j

* continuous nodes: ridge regression on the parents' lags;
* the fault node: logistic regression giving a **per-minute hazard** h(t).

Because every mechanism reads only the past, simulating forward is a loop over
minutes. An intervention **do(X = x)** means: overwrite X with x at every step,
and keep every other mechanism as it is. This is the formal difference from a
classifier, where "changing an input" also silently keeps all the correlations
that input had.

**Risk** = P(at least one trip in the next 60 min)
= 1 - Π(1 - h(t)), averaged over 200-300 Monte-Carlo noise paths.

Two details that make it reliable:

* **Common random numbers.** Every scenario uses the same noise draws, so the
  difference between "do nothing" and "raise coolant 10 %" is not drowned in
  Monte-Carlo noise.
* **Ensemble.** 8 twins fitted on bootstrap resamples. Their spread is the 90 %
  band shown next to every number.

Check: the twin learns the coolant gain as **-1.22 °C per L/min** (true value in
the plant: -1.2) and motor current as **+1.62 °C/A** (true: +1.6), with no access
to the equations.

## 5. Explanations (`causaltwin/explain.py`)

* **Path attribution.** In a linear SCM an effect travels along directed paths and
  multiplies the steady-state gain of each link. We list every path from the lever
  to the fault and its share, e.g. *feed rate → vibration → fault 58 %, feed
  rate → motor current → bearing temp → fault 42 %*. Feedback loops (bearing ↔ fan)
  shrink the effect by 1 / (1 - loop gain), unless the lever itself breaks the loop.
* **Verdicts.** For each variable we put two numbers side by side: correlation with
  an upcoming trip, and the change in risk if the twin raises it 10 %. When they
  disagree we label it *symptom*, *confounded*, or *sign flip*. This is the table in
  the middle of the screen.

## 6. Smallest intervention (`causaltwin/recommend.py`)

Only **actionable** variables can move (coolant, load, feed, fan override,
dehumidifier, damping panel), within limits. Effort = Σ cost × |% change|.

1. Every lever alone across a 33-point grid, refined by bisection to the smallest
   move that meets the target.
2. Pairs of the most efficient levers (then triples if nothing has worked yet),
   swept toward their helpful limit.
3. The cheapest working combination is shrunk proportionally by bisection.

Every stage is one batched rollout, so a full search takes about 2 s on a laptop.
Levers that cannot change the risk at any setting are listed separately. These are
exactly the ones a correlational model would have recommended.

## 7. Living with change (`causaltwin/engine.py`)

The engine streams data in, re-runs discovery every 12 h, and watches every
mechanism's one-step-ahead residual. A sustained bias (mean |z| > 1.5 over 30 min)
means **that one mechanism changed** while the rest of the graph is still fine.

* **Machine fault** (e.g. coolant pump wear: each L/min removes less heat).
  The node is re-levelled on post-change data at once (its intercept is
  re-estimated), so risk is right again within minutes. Its *slopes* cannot be
  re-learned yet, because nobody has moved the coolant since the change. The twin
  says so: ensemble members widen those slopes ±50 %, and any plan that relies on
  them carries a warning.
* **Active identification.** One click runs a planned **switchback experiment** on
  the line: coolant ±10 % in 30-minute blocks for 8 h, other settings held. The
  randomised contrast measures the real closed-loop effect, and the twin rescales
  the slope to match and marks it *verified*. The twin knows what it does not know,
  and designs the experiment to find out.
* **Sensor fault** (e.g. the microphone drifts +6 dB). The node has no causal path
  to the fault, so the engine reports an instrument issue and the risk does not
  move. A correlational model raises a false alarm here.

## 8. Numbers (`results/benchmark.md`)

Thresholds were set on plants 1-4. All results are on plants 101-110, never seen
during development. See the Evidence tab or `results/benchmark.md`.

---

## Questions a jury will ask

**"Isn't this just a simulation? Would it work on real data?"**
The simulation is the only way to *prove* causal claims, because real data has no
ground truth. Nothing in the engine reads the simulator. It consumes CSV-like
historian exports (`ingest.align`), so a real line plugs in by mapping its tags in
`schema.py`. The process tiers and actionable limits are what an engineer fills
in on day one.

**"Why not just use SHAP or feature importance?"**
SHAP explains the *model*, not the *machine*. In our table the GBM ranks the
microphone and fan among its top features. SHAP would faithfully report that, and
an operator who acted on it would change nothing (microphone) or make it worse
(fan down). The benchmark shows GBM what-ifs get the *sign* of an intervention right
only about half the time.

**"Why PCMCI and not NOTEARS / a neural causal model?"**
NOTEARS assumes i.i.d. samples and gives no error control. PCMCI is built for
autocorrelated time series, gives p-values with FDR control, and is fast: 1.6 s
for 20k rows × 12 variables on a CPU. We need speed because the graph is rebuilt
in the loop.

**"Linear mechanisms? Real machines are nonlinear."**
The fault hazard is nonlinear (logistic), and the risk over 60 minutes is strongly
nonlinear in the levers. Within the operating range, the thermal and mechanical
links are close to linear, and the holdout R² of 0.97-0.99 confirms it. The
mechanism class is one function (`Twin.fit`) and can be swapped for gradient
boosting if a plant needs it. The rollout code does not change.

**"How do you know the recommendation is right?"**
In the benchmark every plan is replayed on the true plant. 100 % of plans really
bring risk under target, against 67 % for a GBM-guided search that also used more
effort.

**"What if the machine changes?"**
Section 7. Detection takes 15 minutes with zero false alarms in the benchmark. The
twin re-levels immediately, flags what is unverified, and can run the experiment
that verifies it.

**"Hidden confounders?"**
PCMCI assumes all common causes are measured (causal sufficiency). Humidity is
exactly such a case, and because ambient temperature is measured, it is handled.
An unmeasured common cause would show up as a link that the switchback experiment
fails to confirm. The Sandbox switchback (`/api/experiment`) checks every
predicted descendant of a lever against an actual randomised test.

**"GPU? Token usage?"**
None. No LLM is in the loop, so there are zero tokens. Everything runs on a laptop
CPU: discovery 1.6 s, one what-if 8 ms, a full plan search ~2 s.
