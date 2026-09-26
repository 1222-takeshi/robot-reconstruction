# Common candidate evaluation metrics

The M7 evaluator consumes one JSON manifest per candidate and emits normalized
JSON and Markdown summaries. It is intended to compare internal, scale-free
diagnostics across Scaniverse, COLMAP sparse/dense, GLUEMAP/Pi3, and MapAnything
when their artifacts or source reports become available. Missing method-specific
metrics remain `null`; the evaluator does not invent or backfill them.

Run from the repository root:

```bash
PYTHONPATH=. .venv-m3-02/bin/python -m scripts.evaluate_candidate_metrics \
  configs/evaluation/colmap-r116-report.json \
  --json-output results/evaluation/candidate-metrics-v1/summary.json \
  --markdown-output results/evaluation/candidate-metrics-v1/summary.md
```

Candidate metrics distinguish input, used, and registered image counts;
reprojection summary; sparse/dense point counts; mesh vertices/faces and
connected components; runtime; peak VRAM; artifact size; and method-specific
limitations. Connected-component counts are accepted from a method-specific
analyzer; this small evaluator does not infer mesh topology. ASCII PLY and OBJ
artifacts can optionally be inspected for vertex/face counts and a 1–99
percentile bounding box. Up to 100,000 vertices are evaluated exactly; larger
files use deterministic reservoir sampling, labeled with the sample limit and
seed. Full bounds still include every vertex. The robust box is reported in
unspecified reconstruction units, plus a robust/full extent ratio; it is not a
physical scale measurement. Binary PLY and other formats require method-
provided metrics and are not parsed by this small tool.

The evaluator only hashes artifacts explicitly listed in a manifest. It
resolves symlinks and rejects files under the protected raw Capture A/B evidence
directories. It does not open SQLite databases. Generated summaries belong in
Git-ignored `results/`.

Candidate state and dense eligibility are supplied by the experiment record,
not inferred from low reprojection error, appearance, or a successful export.
Physical/metric accuracy remains `blocked_on_user_measurement` until actual
physical dimensions and their measurement provenance are provided. M7 scale-
free metrics may be reported before then.

## Current recorded candidate

`configs/evaluation/colmap-r116-report.json` normalizes the existing #73/#75
record. R116 remains rejected and not dense-eligible; the reported metrics were
transcribed from the existing reports, and this run does not reopen or alter
the ignored sparse model files. Scaniverse Candidate 0 is currently blocked on
the missing external mesh export and source metadata tracked in #90.
