"""Write the final benchmark numbers into README.md and docs/HOW_IT_WORKS.md placeholders."""
import io, json, pathlib
root = pathlib.Path(__file__).resolve().parents[1]
B = json.loads((root / "results/benchmark.json").read_text(encoding="utf-8"))
sec = lambda t: next(s for s in B["sections"] if t in s["title"])
rec, drift = sec("Recommendations")["rows"], sec("Drift")["rows"]
head = "\n".join(f"| **{h['value']}** | {h['label']} | {h['vs']} |" for h in B["headline"])
head = "| CausalTwin | Measure | Baseline |\n|---|---|---|\n" + head
fa = next(h for h in B["headline"] if "detect" in h["label"])
REC = (f"{rec[0][1]} of plans bring the true risk under 10 % ({rec[0][2]} within Monte-Carlo slack), "
       f"against {rec[1][1]} ({rec[1][2]}) for a GBM-guided search with the same effort metric. "
       f"Mean true risk after the plan: {rec[0][3].split('→')[1].strip()} % against {rec[1][3].split('→')[1].strip()} %.")
DRIFT = (f"Median detection {fa['value']} ({fa['vs']}); " +
         "; ".join(f"{r[0]}: median {r[2]}, worst {r[3]}, {r[4]}" for r in drift) + ".")
for f, subs in (("README.md", {"{{HEADLINE}}": head}), ("docs/HOW_IT_WORKS.md", {"{{REC}}": REC, "{{DRIFT}}": DRIFT})):
    p = root / f
    s = p.read_text(encoding="utf-8")
    for k, v in subs.items():
        s = s.replace(k, v)
    p.write_text(s, encoding="utf-8", newline="\n")
print(head); print(REC); print(DRIFT)
