# Demo video script (target 4:50, limit 5:00)

Record the browser at 1600 × 1000 or larger, full screen, with your voice. Start the server
fresh before recording (`uvicorn server.app:app --port 8765`, wait about 10 s), open
<http://localhost:8765>. Speak slowly; the clicks below are the cue for each line.

| Time | Screen / click | Say |
|---|---|---|
| 0:00 | Title slide of the deck | "Hi, I'm [name]. This is CausalTwin, for problem SNH-AI-01. Factories can already *predict* a failure. What they can't do is say *why*, or which change will actually prevent it. CausalTwin does both." |
| 0:20 | App, **Operate** tab. Point at the graph | "This is a CNC spindle line. The engine read 14 days of raw historian data, sensors and alarm logs, and learned this causal graph by itself: block-PCMCI, a time-series causal discovery method with false-discovery-rate control. Thick edges are strong links; it found all fourteen true links." |
| 0:45 | Point at **Correlation versus intervention** table | "Here is why that matters. The enclosure fan correlates +0.58 with trips, so any predictive model ranks it high. But the twin shows that raising the fan *lowers* risk: the fan reacts to heat. The microphone is a pure symptom, and humidity is confounded. A correlational model would send the operator to all three wrong knobs." |
| 1:15 | Point at **Fault risk** | "Fault risk is 'probability of a trip in the next hour', from the twin, with a 90 % band. Because this is a simulation, I can also show the plant's true value; on a real line that oracle doesn't exist." |
| 1:30 | Sim: **coolant pump wear** → **Inject**. Then **+6 h** | "Now I break the machine: the coolant pump starts wearing. The engine is not told. Six hours pass..." |
| 1:45 | Journal shows **DRIFT**; TI-205 turns amber | "It caught it: alarm at 00:13, and it estimated that the change began at 00:01. Only one mechanism changed, the bearing temperature, and it's on a causal path to the fault, so this is a machine problem, not a sensor problem. Risk jumped to about 89 %." |
| 2:05 | **Search**. Point at the boxed answer above the plans | "Smallest intervention. It searches only the levers an operator can actually move, within limits, and answers in one sentence: raise coolant to 26 litres a minute and lower the load to 52 %, and the trip risk falls from 89 to 8.5 %. The dehumidifier and the damping panel produce negligible improvement. And turning the fan down, which is what its correlation suggests, would push the risk to 98 %." |
| 2:35 | Point at the amber warning on plan A, and at *plant truth* | "But look at this warning. The plan relies on the coolant slope, and that is exactly the mechanism that just changed. The twin says 8.5 %; the plant truth says about 19 %. The twin *knows* that number is unverified, and says so." |
| 2:55 | **Apply to line** on plan A, then **Identify FC-203 (8 h)** | "So the operator applies the plan to make the line safer now, and runs the experiment the twin designed: an eight-hour switchback, coolant ±10 % in 30-minute blocks, everything else held. The twin runs the same schedule on itself, and the ratio of the two effects rescales the slope." |
| 3:20 | Journal **IDENTIFY** line; then the new plans | "Coolant slope: from −1.22 to −0.76; the plant's true value is −0.70. Now twin and plant truth agree within one or two points." |
| 3:35 | What-if: move FC-203 up, **Simulate**. Point at the table under the chart | "The twin doesn't only predict the risk. It predicts every sensor downstream of the move, with a band, here next to the plant's true change. Sensors with no causal path stay flat, and they do." |
| 3:55 | **Model** tab → **Interventional check** → FC-203 → **Run** | "And the graph can be tested the way causal claims should be: by intervention. A randomised switchback on a copy of the line. Every sensor the graph said would move did move, and the twin's predicted effect is inside the measured interval. When a link actually breaks, say the fan controller sticks, the engine re-tests that node's causes and removes the link from the graph." |
| 4:20 | **Evidence** tab | "All of it is measured on ten plants it never saw during development: causal-graph F1 0.98 against 0.42 for Granger; what-if error 1.3 points against 8.2 for a gradient-boosting model; 83 % of its plans really reach the target on the plant, against 47 % for a GBM-guided search; and after a broken link, the right one is removed on 10 plants out of 10." |
| 4:40 | Back to Operate | "No LLM, no GPU: discovery in under three seconds, a what-if in about thirteen milliseconds, on a laptop. CausalTwin: not just *when* a machine will fail, but *why*, and the smallest change that stops it. Thank you." |

Before recording, check the Evidence numbers on screen match what you say (they come from
`results/benchmark.json`). If a number differs, read the screen.

**Backup plan.** If the 8-hour Identify step takes a few seconds, keep talking over it; it
usually finishes in 10-20 s. If the plans look different from this script (they depend on
the random plant), describe what is on screen; the story is the same.
