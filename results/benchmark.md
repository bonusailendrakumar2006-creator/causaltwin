# Benchmark (2026-12-04T23:42:17)

- **1.00** causal-graph F1 on unseen plants (pairwise Granger 0.43)
- **0.7 pt** error on effect of an intervention (GBM what-if 5.8 pt)
- **100 %** plans that really bring risk under 10 % on the plant (GBM-guided 67 %)
- **11 min** median time to detect a mechanism change (0 false alarms in 48 clean hours)

## 1  Causal discovery
_directed lagged links vs the plant's true 14 edges_

| Method | Precision | Recall | F1 | SHD |
|---|---|---|---|---|
| Block-PCMCI + process tiers (ours) | 1.00 ± 0.00 | 1.00 ± 0.00 | 1.00 ± 0.00 | 0.0 |
| Block-PCMCI, data only | 0.96 ± 0.03 | 1.00 ± 0.00 | 0.98 ± 0.02 | 0.7 |
| Pairwise Granger (BH, same alpha) | 0.28 ± 0.01 | 0.93 ± 0.06 | 0.43 ± 0.02 | 35.0 |
| Lagged correlation |r| >= 0.3 | 0.20 ± 0.02 | 0.79 ± 0.00 | 0.31 ± 0.03 | 48.7 |

Process tiers = the engineer's statement that setpoints, weather and the service clock have no inbound causes. Without them the search still finds every true edge but also explains setpoints from their own effects.

## 2  Intervention effects
_108 random do(X = x) moves of 10-25 %, truth = Monte-Carlo on the plant_

| Method | MAE of risk change (pt) | Corr. with true change | Sign right (|true| > 1 pt) | Invented effect of inert levers (pt) |
|---|---|---|---|---|
| CausalTwin, do(X = x) on the SCM | 0.7 | 0.99 | 100 % | 0.0 |
| GBM predictor, input edited | 5.8 | 0.24 | 53 % | 1.1 |

Inert levers are the acoustic damping panel and the dehumidifier: they correlate with trips but cannot change them. Any non-zero effect there is pure confusion of correlation with causation.

## 2b  Mean risk change by lever
_percentage points, same moves_

| Lever | True | CausalTwin | GBM, input edited |
|---|---|---|---|
| MT-102 Hall relative humidity | +0.0 | +0.0 | +0.3 |
| JC-201 Spindle load setpoint | -6.0 | -5.5 | +0.1 |
| SC-202 Axis feed rate | -1.9 | -1.1 | -2.6 |
| FC-203 Coolant flow | +0.8 | +1.0 | -2.0 |
| SC-206 Enclosure fan speed | +1.0 | +0.8 | +0.0 |
| NI-208 Acoustic emission level | +0.0 | +0.0 | +0.0 |

## 3  Recommendations at stressed operating points
_9 high-risk states, target 10 %_

| Planner | True risk ≤ 10 % | ≤ 12 % (MC slack) | True risk before → after (%) | Median effort | Twin error on plan (pt) |
|---|---|---|---|---|---|
| CausalTwin smallest intervention | 100 % | 100 % | 48.2 → 8.3 | 22.6 | 0.8 |
| GBM-guided search (same effort metric) | 67 % | 67 % | 48.2 → 11.5 | 31.8 | n/a |

Levers chosen. CausalTwin: {'coolant_flow': 9, 'feed_rate': 2, 'fan_speed': 2}. GBM-guided: {'coolant_flow': 5, 'load': 2, 'feed_rate': 2}.

## 4  Drift
_24 clean hours first to count false alarms; latency = when a minute-by-minute monitor raises the alarm_

| Injected change | Detected | Median latency | Worst latency | Classified correctly |
|---|---|---|---|---|
| acoustic sensor drift | 2/2 | 7 min | 8 min | 2/2 as non-causal channel |
| bearing wear | 2/2 | 10 min | 14 min | 2/2 as machine |
| coolant pump wear | 2/2 | 11 min | 13 min | 2/2 as machine |

0 false alarms in 48 clean hours before injection, across all plants. Pump wear is a step change and is caught in minutes. Bearing wear only steepens a slow trend, so on a quiet plant it can take hours to separate from noise. A sensor drift on a node with no causal path to the fault is reported as an instrument issue and does not move the risk; it is misread as a machine change only when discovery adds a false link out of that sensor.

## 5  Cost
_laptop CPU, no GPU_

| Step | Time |
|---|---|
| Causal discovery, 14 days x 12 variables (20k rows) | 1.64 s |
| Twin fit (all mechanisms) | 34 ms |
| One what-if (300 Monte-Carlo paths x 60 min) | 8 ms |
| Smallest-intervention search | 3.3 s |
| Twin fault-model holdout AUC (1-min hazard) | 0.903 |
| GBM holdout AUC (trip within 60 min) | 0.880 |
