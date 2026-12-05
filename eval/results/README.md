# Evaluation snapshots — read before quoting a number

`current_*` files are the latest snapshot written by `python -m eval.run`.
A snapshot is a **baseline** only if the provenance gate passes:

```bash
python -m eval.simple_runtime.provenance eval/results
```

The gate (roadmap P0, 05/12/2026) requires: a status the runner actually
writes (`COMPLETED`), the git commit, the dataset path and SHA-256, the number
of cases, the corpus release id + checksum served by the backend's
`/health/ready`, and non-zero denominators. Every percentage in a report must
be quoted with its denominator, its dataset and its corpus release.

## Status of the snapshot committed on 2026-09-01

**Not publishable — legacy, unverified.** Its metadata says `"status":
"COMPLETE"`, a value `eval/run.py` never writes (it writes `COMPLETED`); its
`current_report.md` does not match the format `report.py` produces; and it
records no dataset checksum, case count or corpus release. Its numbers cannot
be reproduced from this repository and must not be cited as the baseline.

The files are kept unchanged as a historical record. The next run of
`python -m eval.run` against a backend with `/health/ready` replaces them with
a snapshot that carries full provenance.

Also note: since the corpus release gate, the runtime excludes the 57
`MOCK_SIMULATION_ONLY` criteria. No case in `eval/cases/` references any of
their atom ids (checked 05/12/2026), so the golden sets stay valid; a new
dataset built from those criteria would have to be relabelled first.
