# Benchmark (2026-12-05T08:18:26)

- **0.98** causal-graph F1 on unseen plants (pairwise Granger 0.42)
- **1.3 pt** error on effect of an intervention (GBM what-if 8.2 pt)
- **83 %** plans that really bring risk under 10 % on the plant (GBM-guided 47 %)
- **9 min** median time to detect a mechanism change (2 false alarms in 240 clean hours)

## 1  Causal discovery
_directed lagged links vs the plant's true 14 edges_

| Method | Precision | Recall | F1 | SHD |
|---|---|---|---|---|
| Block-PCMCI + process tiers (ours) | 0.96 ± 0.05 | 1.00 ± 0.00 | 0.98 ± 0.03 | 0.6 |
| Block-PCMCI, data only | 0.95 ± 0.05 | 1.00 ± 0.00 | 0.97 ± 0.03 | 0.8 |
| Pairwise Granger (BH, same alpha) | 0.27 ± 0.02 | 0.96 ± 0.06 | 0.42 ± 0.03 | 36.7 |
| Lagged correlation |r| >= 0.3 | 0.20 ± 0.02 | 0.81 ± 0.05 | 0.32 ± 0.03 | 49.3 |

Process tiers = the engineer's statement that setpoints, weather and the service clock have no inbound causes. Without them the search still finds every true edge but also explains setpoints from their own effects.

## 2  Intervention effects
_360 random do(X = x) moves of 10-25 %, truth = Monte-Carlo on the plant_

| Method | MAE of risk change (pt) | Corr. with true change | Sign right (|true| > 1 pt) | Invented effect of inert levers (pt) |
|---|---|---|---|---|
| CausalTwin, do(X = x) on the SCM | 1.3 | 0.99 | 100 % | 0.1 |
| GBM predictor, input edited | 8.2 | 0.28 | 50 % | 1.1 |

Inert levers are the acoustic damping panel and the dehumidifier: they correlate with trips but cannot change them. Any non-zero effect there is pure confusion of correlation with causation.

## 2b  Mean risk change by lever
_percentage points, same moves_

| Lever | True | CausalTwin | GBM, input edited |
|---|---|---|---|
| MT-102 Hall relative humidity | +0.0 | +0.0 | +0.4 |
| JC-201 Spindle load setpoint | -3.1 | -3.1 | +0.0 |
| SC-202 Axis feed rate | +1.4 | +1.3 | -0.8 |
| FC-203 Coolant flow | +2.1 | +2.0 | +0.5 |
| SC-206 Enclosure fan speed | +0.6 | +0.8 | -0.0 |
| NI-208 Acoustic emission level | +0.0 | -0.1 | +0.1 |

## 2c  Downstream effects of the same moves
_every sensor, 60 min after the move; error in units of that sensor's standard deviation_

| Sensor | Moves that really changed it | Twin error (σ) | Twin sign right (when it changed) | Graph calls it downstream (when it changed) | Graph calls it unaffected (when it stayed put) |
|---|---|---|---|---|---|
| NI-208 Acoustic emission level | 231/300 | 0.025 | 100 % | 100 % | 87 % |
| TI-205 Front bearing temperature | 238/360 | 0.023 | 100 % | 100 % | 98 % |
| SC-206 Enclosure fan speed | 180/300 | 0.021 | 100 % | 100 % | 100 % |
| MT-102 Hall relative humidity | 0/300 | 0.000 | -- | -- | 100 % |
| II-204 Spindle motor current | 120/360 | 0.017 | 100 % | 100 % | 100 % |
| VI-207 Spindle vibration RMS | 232/360 | 0.023 | 100 % | 100 % | 84 % |
| All sensors | 1001/1980 | 0.019 | 100 % | 100 % | 97 % |

Truth is the plant run twice from the same state with shared random numbers, with and without the move. 'Changed' means a true shift above 0.05 σ. A predictive model has no answer to this question at all: it outputs one risk number, not the state of the line.

## 3  Recommendations at stressed operating points
_30 high-risk states, target 10 %_

| Planner | True risk ≤ 10 % | ≤ 12 % (MC slack) | True risk before → after (%) | Median effort | Twin error on plan (pt) |
|---|---|---|---|---|---|
| CausalTwin smallest intervention | 83 % | 93 % | 58.5 → 8.9 | 29.3 | 1.1 |
| GBM-guided search (same effort metric) | 47 % | 53 % | 58.5 → 12.8 | 31.8 | n/a |

Levers chosen. CausalTwin: {'coolant_flow': 29, 'fan_speed': 16, 'feed_rate': 9}. GBM-guided: {'coolant_flow': 17, 'feed_rate': 7, 'load': 6}.

## 4  Drift
_24 clean hours first to count false alarms; latency = when a minute-by-minute monitor raises the alarm_

| Injected change | Detected | Median latency | Worst latency | Classified correctly | Graph after 12 h |
|---|---|---|---|---|---|
| acoustic sensor drift | 10/10 | 7 min | 8 min | 8/10 as non-causal channel | 10/10 no true link lost, none invented |
| bearing wear | 10/10 | 12 min | 391 min | 10/10 as machine | 10/10 no true link lost, none invented |
| coolant pump wear | 10/10 | 10 min | 13 min | 10/10 as machine | 10/10 no true link lost, none invented |
| fan controller fault | 10/10 | 6 min | 17 min | 10/10 as machine | 10/10: TI-205 → SC-206 removed, median 3.0 h |

2 false alarms in 240 clean hours before injection, across all plants. Pump wear is a step change and is caught in minutes. Bearing wear only steepens a slow trend, so on a quiet plant it can take hours to separate from noise. A sensor drift on a node with no causal path to the fault is reported as an instrument issue and does not move the risk; it is misread as a machine change only when discovery adds a false link out of that sensor. Graph column: the fan-controller fault breaks TI-205 → SC-206, which must be removed; after every fault, no true link may be lost and no false link added. A rebuild that drops a false link from an earlier build (plant 104 drops SC-206 → VI-207, which is not in the true graph) moves the graph toward the truth and counts as right.

## 5  Cost
_laptop CPU, no GPU_

| Step | Time |
|---|---|
| Causal discovery, 14 days x 12 variables (20k rows) | 2.58 s |
| Twin fit (all mechanisms) | 48 ms |
| One what-if (300 Monte-Carlo paths x 60 min) | 13 ms |
| Smallest-intervention search | 5.9 s |
| Twin fault-model holdout AUC (1-min hazard) | 0.902 |
| GBM holdout AUC (trip within 60 min) | 0.839 |
