# Submission checklist and ready-to-paste form answers

Form: <https://snh.hiringspectov.com/submission/>. Fill in your own Registration ID, Project
ID, name, email and mobile.

## Before you submit

1. **Deck.** Open `deck/CausalTwin_SNH26.pptx`. Replace the four amber placeholders:
   *[Your full name]* and *[Project ID]* on slide 1, *[GitHub repository link]* and
   *[Demo video link]* on the last slide. Upload it to Google Drive → Share → *Anyone with
   the link: Viewer*. Paste that link in the form.
2. **GitHub.** Create an empty public repository (for example `causaltwin`) on github.com,
   then from this folder:
   ```powershell
   git remote add origin https://github.com/<your-username>/causaltwin.git
   ```
   ```powershell
   git push -u origin master
   ```
3. **Demo video.** Record with `docs/DEMO_SCRIPT.md` (5 minutes or less). Upload to YouTube
   as *Unlisted* or to Drive with *Anyone with the link*, and paste the link.
4. Read `docs/HOW_IT_WORKS.md` once end to end. The rules say you must be able to explain
   the implementation; the jury Q&A at the end covers the likely questions.

## Problem statement

Industrial plants can already predict that a machine is about to fail, but not *why*, and
not *which action* will prevent it. Predictive models learn correlations, and correlation
cannot rank actions: symptoms (a noisy bearing), reactions (a fan that speeds up because
the bearing is hot) and confounded signals (humidity on hot afternoons) all rise with the
failure, so a model trained on them points operators at the wrong knob. Root-cause analysis
stays manual, slow and expensive. SNH-AI-01 asks for a causal AI system that discovers why
a system is failing and recommends interventions that actually work.

## Proposed solution

CausalTwin is a causal digital twin built from raw historian data (sensor time series with
mixed rates and gaps, plus alarm and work-order logs).

1. **Causal discovery:** a block-PCMCI time-series causal search with FDR control and
   bootstrap stability learns the directed, lagged causal graph.
2. **Causal digital twin:** a structural causal model on that graph answers do(X = x)
   what-if questions: the probability of a fault trip in the next 60 minutes and the change
   in every downstream sensor, each with a 90 % band from an 8-twin ensemble.
3. **Smallest intervention:** searches only the levers an operator can move, within
   limits, for the lowest-effort plan that brings risk under a target, and states it the way
   the problem asks: "raising coolant flow by 65 % and lowering the load by 12.6 % is predicted
   to cut the trip risk from 89 % to 8.5 %; changing humidity or the acoustic panel produces
   negligible improvement; turning the fan down would raise it to 98 %".
4. **Correlation versus intervention:** every variable's correlation with trips sits next to
   its interventional effect, so symptoms, confounders and reverse causation are named. A
   randomised switchback experiment tests the graph and the twin against real interventions.
5. **Living twin:** monitors every mechanism. When the machine changes, it finds the change
   point, re-levels that mechanism, flags the slopes it can no longer vouch for, and runs a
   switchback experiment that measures and recalibrates them. If a causal link breaks, the
   node's causes are re-tested on post-change data and the graph itself is updated.

On 10 simulated plants never seen in development, it recovers the causal graph with
F1 0.98 (pairwise Granger 0.42), predicts the risk effect of an intervention with 1.3-point
error (gradient-boosting what-if 8.2 points) and every downstream sensor within
0.02 standard deviations. 83 % of its plans bring the true risk under the
10 % target, against 47 % for a GBM-guided search. It detects a mechanism change in a median
of 9 minutes, and after a broken causal link it removes exactly that link on 10/10
plants without corrupting the graph after any of the 30 other faults. Everything runs on a
laptop CPU (discovery about 2.5 s, a what-if about 13 ms); no LLM, no GPU.

## Technologies

Python 3.13, NumPy, SciPy, pandas, scikit-learn (gradient-boosting baseline only), FastAPI,
Uvicorn, pydantic, vanilla JavaScript and SVG (no framework), pytest. Causal discovery
(block-PCMCI), the structural causal model, the intervention search and the drift and
experiment logic are original code written during the hackathon.
