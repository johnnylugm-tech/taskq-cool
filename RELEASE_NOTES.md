# Release Notes: taskq-cool

- **Version**: no semantic version is declared; this release is identified by the tag `gate4-20261227-score98`
- **Date**: 2026-12-27
- **Release commit**: `6b51f10` (`release(P6): Gate4 PASS score=98.3 — pipeline complete`)
- **Gate 4 composite score**: 98.3 / 100 (`.methodology/quality_manifest.json`, `gate_results.gate4.score`)
- **Prior release**: none tagged; these notes describe the first release
- **Quality detail**: `06-quality/QUALITY_REPORT.md`

## Functional requirements

| FR | Feature | Gate 1 score |
|----|---------|--------------|
| FR-01 | Task CRUD, validation, cursor pagination | 99.7 |
| FR-02 | Task execution and run history | 99.03 |
| FR-03 | API key authentication | 98.16 |
| FR-04 | Scope authorization | 100.0 |
| FR-05 | Per-key rate limiting | 99.22 |
| FR-06 | Repository layer and transactions | 99.69 |
| FR-07 | Three-revision database migrations | 100.0 |
| FR-08 | Background executor, graceful drain, timeout | 99.12 |
| FR-09 | Health, readiness, metrics | 100.0 |
| FR-10 | Problem+json errors and correlation id | 99.35 |

## Fixes made before release

- `b793555` fix(executor): keep a finished run's result through drain and a transient lock
- `ab118d2` fix(runner): bound terminal reap so an escaped descendant cannot hang a worker
- `74a741c` fix(FR-01,FR-06): duplicate name is 409; one Session per API request

## Quality evidence

- Line coverage: 100% of 986 statements, 223 tests passed (`.methodology/gate4_result.json`, `test_coverage`). Branch coverage was not measured.
- Integration-suite line coverage: 90%, 29 passed (`gate4_result.json`, `integration_coverage`).
- Mutation score: 98.2 (216 killed, 4 survived) over 17 files in `repository/` and `service/`, excluding `__init__.py` and `orm.py` (`.methodology/mutation_score.json`).

## Known limitations

### Open bug-hunt findings (`.methodology/bug_hunt_report.json`)

- Medium (FR-05): `TASKQ_RATE_PER_SEC=0` causes a division by zero in `service/ratelimit.py`; an over-limit request returns 500 instead of 429.
- Medium (FR-08): a stream reader error in `service/runner.py` can skip the process kill and leave a subprocess.
- Low: 500-error logs carry `correlation_id` `-`.
- Low: the log redaction filter leaves `record.stack_info`.
- Low: latency percentiles load the whole results table into memory.

### Design limitations

- The run queue is in memory and per process. Queued work is not resumed after a restart, and a killed process can leave a task reserved (ADR, OI-10).

### Raised by the Gate 4 challenge review (from code reading, not reproduced)

- A task can also stay reserved if both terminal result writes fail.
- `TASKQ_MAX_CONCURRENT=0` is accepted and starts no workers.
- `GET /v1/tasks/{id}/runs` is not paginated.
- Performance was measured with sequential requests on SQLite only; there is no concurrency or PostgreSQL measurement.

### Test and verification gaps

- TC-FR03-12 (P0) and TC-FR10-17 (P1) have no test function.
- The Error Handling score judged 8 files; 27 carry `pragma: no error-handling` and are not scored.
- `migrations/` is outside every import-linter contract.
