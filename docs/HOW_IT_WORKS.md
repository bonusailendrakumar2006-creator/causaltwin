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

**Downstream effects.** The same rollout gives every sensor's trajectory, not only the
risk. The what-if panel lists each sensor's change 60 minutes after the move, with the
ensemble band, next to the plant's true change (the plant run twice from the same state with
shared random numbers, with and without the move). Sensors with no causal path from the
move are predicted to stay put, and they do. A predictive model cannot answer this question
at all: it outputs one risk number, not the state of the line.

**Settings held.** Once the operator applies a plan, those settings are part of every
scenario ("settings held" means the applied plan stays applied), so the risk on screen,
the what-ifs and the next search all start from the line as it is now.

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

Plans aim 1.5 points *inside* the target (about the twin's typical error on a plan), so
the twin's own error does not leave half of them just over the line. Levers moved by less
than 2 % are dropped when the plan still works without them.

Every stage is one batched rollout, so a full search takes a few seconds on a laptop (median 5.9 s in the benchmark).

The answer comes back in the form the problem statement asks for:

> Raising FC-203 coolant flow by 65.0 % (15.8 → 26 L/min) and lowering JC-201 spindle load
> setpoint by 12.6 % (59.5 → 52 %) is predicted to cut the probability of a trip in the next
> hour from 89 % to 8.5 % (90 % band 6 % to 21 %). Changing MT-102 hall relative humidity or
> NI-208 acoustic emission level produces negligible improvement: under 0.1 points at any
> setting. Turning SC-206 down, as its +0.58 correlation with trips suggests, would raise the
> risk to 98 %.

"Negligible" means the twin's risk curve for that lever is flat (under 1 point) across its
whole range. These are exactly the levers a correlational model would have recommended. The
last sentence appears for any lever whose correlation points the wrong way.

## 7. Living with change (`causaltwin/engine.py`)

The engine streams data in, re-runs discovery every 12 h, and watches every
mechanism's one-step-ahead residual. A sustained bias (mean |z| > 1.5 over 30 min)
means **that one mechanism changed** while the rest of the graph is still fine.

* **When did it change?** The alarm time is when a minute-by-minute monitor would fire.
  The *onset* is estimated separately as the maximum-likelihood step change in the
  residuals around the alarm (pre-change mean 0, unknown post-change mean). In the demo:
  pump wear starts at 00:00, onset estimated 00:01, alarm 00:13.
* **Clean prior.** When the graph is rebuilt after a drift, the changed mechanism's
  prior is fitted only on rows *before* the onset. Fitting it on a window that mixes both
  regimes bends its slopes (we saw the coolant gain drift to -1.55 that way). Once most
  of the 14-day window is post-change, the change is absorbed as the new normal.

* **Machine fault** (e.g. coolant pump wear: each L/min removes less heat).
  The node is re-levelled on post-change data at once (its intercept is
  re-estimated, weighted toward the last hour so it follows the current operating
  point), so risk is right again within minutes. Its *slopes* cannot be
  re-learned yet, because nobody has moved the coolant since the change. The twin
  says so: ensemble members widen those slopes ±50 %, and any plan that relies on
  them carries a warning.
* **Active identification.** One click runs a planned **switchback experiment** on
  the line: the lever ±10 % around its *setpoint* in 30-minute blocks for 8 h, other
  settings held, then the lever is handed back at its setpoint. If the setpoint sits near a
  limit, the experiment is centred lower so neither arm ever leaves the lever's limits. The twin then runs the
  **same schedule on itself**. The ratio of the two hi-minus-lo contrasts rescales the
  slope. Thermal lag, feedback loops and any pinned overrides affect both contrasts the
  same way, so they cancel; that is why the experiment does not need to reach steady
  state. Demo: coolant slope -1.22 → -0.76 (true after wear: -0.70). Before the
  experiment the plan said 8.5 % and the plant truth was 18.8 %; afterwards the plans agree
  with plant truth within about 1.5 points (8.5 vs 9.4, 8.4 vs 10.6).
  The twin knows what it does not know, and designs the experiment to find out.
* **Structure change** (e.g. the enclosure fan's controller sticks in auto and stops
  following bearing temperature). Re-levelling is not enough here: a causal link broke.
  Once the changed node has 120 post-change rows (then 240, 480, 960), its parents are
  re-tested on those rows only. A link is **removed** when the data show no trace of it
  (p > 0.05) *and* the exact power of that test, computed from the old coefficients at
  half their strength applied to the parent's actual post-change values, is at least 99 %.
  The power condition is what keeps a link that only weakened: pump wear cuts the coolant
  gain to 58 %, the test still sees it, and it stays. A **new** link is added at FDR
  q < 1e-4. The mechanism is then re-learned on post-change rows with its new parents, and
  graph rebuilds during the drift keep that local structure. On the demo plant the link
  TI-205 → SC-206 disappears 6 h after the fault; no other link changes.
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
autocorrelated time series, gives p-values with FDR control, and is fast: about 2.5 s
for 20k rows × 12 variables on a CPU. We need speed because the graph is rebuilt
in the loop.

**"Linear mechanisms? Real machines are nonlinear."**
The fault hazard is nonlinear (logistic), and the risk over 60 minutes is strongly
nonlinear in the levers. Within the operating range, the thermal and mechanical
links are close to linear, and the holdout R² of 0.97-0.99 confirms it. The
mechanism class is one function (`Twin.fit`) and can be swapped for gradient
boosting if a plant needs it. The rollout code does not change.

**"How do you know the recommendation is right?"**
In the benchmark every plan is replayed on the true plant (500 Monte-Carlo paths).
83 % of plans bring the true risk under 10 % (93 % within Monte-Carlo slack), against 47 % (53 %) for a GBM-guided search with the same effort metric. Mean true risk after the plan: 8.9 % against 12.8 %.

**"What if the machine changes?"**
Section 7. Median detection 9 min (2 false alarms in 240 clean hours); acoustic sensor drift: median 7 min, worst 8 min, 8/10 as non-causal channel; bearing wear: median 12 min, worst 391 min, 10/10 as machine; coolant pump wear: median 10 min, worst 13 min, 10/10 as machine; fan controller fault: median 6 min, worst 17 min, 10/10 as machine. The twin re-levels immediately, flags what is unverified, and can
run the experiment that verifies it.

**"Why does the twin's first plan after a fault miss the target on the plant?"**
Because one slope changed and nobody has moved that lever since, so no data can
re-learn it. Instead of pretending, the twin widens its band and labels the plan
*unverified*. One switchback experiment fixes it. That honesty is the point.

**"Hidden confounders?"**
PCMCI assumes all common causes are measured (causal sufficiency). Humidity is
exactly such a case, and because ambient temperature is measured, it is handled.
An unmeasured common cause would show up as a link that the switchback experiment
fails to confirm. The **Interventional check** on the Model tab runs a randomised
switchback on a sandbox copy of the line (16 h, ±10 % in 30-min blocks) and checks two
things per sensor: did the graph say it would move, and is the twin's predicted effect
inside the measured 95 % interval. On the demo plant with FC-203: 9/9 and 9/9.

**"Does the causal graph itself ever change, or only the numbers?"**
It changes. Discovery re-runs every 12 h, and when one mechanism drifts, that node's parents
are re-tested on post-change data alone (section 7). The fan-controller fault removes
TI-205 → SC-206; pump wear only weakens FC-203 → TI-205 and the link is kept. The benchmark
scores both: the right link must go, and nothing else may change.

**"GPU? Token usage?"**
None. No LLM is in the loop, so there are zero tokens. Everything runs on a laptop
CPU: discovery about 2.5 s, one what-if about 13 ms, a full plan search about 6 s, a drift
check about 3 ms per batch. The server uses about 190 MB of RAM.
