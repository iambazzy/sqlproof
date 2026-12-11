# Changelog

## 0.1.0

First release.

- Differential search: constant-seeded random databases plus guided mutation, shrunk to minimal counterexamples
- Behaviour classes over a witness bank, so candidates that always agree are never asked about
- Question planner that picks the database splitting the remaining candidates most evenly
- Plain-English questions for the usual ambiguities: join type, boundaries, duplicates, NULL handling, aggregation level and more
- `check`, `resolve` and `ask` commands; JSON output and stable exit codes
- Regression-test export: a standalone pytest file that pins the query you confirmed
- Optional candidate generation through any OpenAI-compatible endpoint
- Python API: `compare()` and `resolve()`
