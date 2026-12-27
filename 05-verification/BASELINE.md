# BASELINE.md - taskq-cool

## Baseline Overview
- Author: P5 verification author (agent)
- Reviewer: not yet assigned
- session_id: not recorded (workflow run `p3-resume2`)
- Date: 2026-12-27
- Version: commit `551b8de` on `main`, Phase 5
- Working tree: `.methodology/degradations.jsonl` modified; `05-verification/` not yet committed

Delivered modules under `03-development/src/`:

| Package | Modules |
|---|---|
| `taskq_api` | `__init__`, `__main__`, `app`, `config`, `errors`, `logging_setup` |
| `taskq_api.api` | `deps`, `health`, `metrics`, `middleware`, `problems`, `runs`, `schemas`, `tasks` |
| `taskq_api.service` | `auth`, `executor`, `health`, `metrics`, `ratelimit`, `runner`, `runs`, `tasks` |
| `taskq_api.repository` | `key_repo`, `orm`, `rate_repo`, `result_repo`, `schema_state`, `session`, `task_repo` |
| `taskq_api.models` | `domain`, `redaction`, `validation` |
| `migrations` | `env`, `versions/v1_initial`, `versions/v2_tags`, `versions/v3_split_results` |

## Functional Baseline

Status and score are the Gate 1 results in `.methodology/quality_manifest.json`.

| FR ID | Feature Description | Baseline Status | Notes |
|-------|---------------------|-----------------|-------|
| FR-01 | Task CRUD, validation, cursor pagination | PASS | Gate 1 99.7 |
| FR-02 | Task execution and run history | PASS | Gate 1 99.03 |
| FR-03 | API key authentication | PASS | Gate 1 98.16; TC-FR03-12 has no test function |
| FR-04 | Scope authorization | PASS | Gate 1 100.0 |
| FR-05 | Per-key rate limiting | PASS | Gate 1 99.22; see Known Issues (rate 0) |
| FR-06 | Repository layer and transactions | PASS | Gate 1 99.69 |
| FR-07 | Three-revision migrations | PASS | Gate 1 100.0 |
| FR-08 | Background executor, drain, timeout | PASS | Gate 1 99.12; see Known Issues (reader error) |
| FR-09 | Health, readiness, metrics | PASS | Gate 1 100.0 |
| FR-10 | Problem+json errors and correlation id | PASS | Gate 1 99.35; TC-FR10-17 has no test function |

## Quality Baseline

Re-run on 2026-12-27 at `551b8de`: 223 tests passed, 2 warnings; line coverage 100% (986 statements, 0 missed). Branch coverage was not measured.

| Metric | Threshold | Actual | Status |
|--------|-----------|--------|--------|
| Gate 3 composite score | gate verdict | 98.625 (verdict PASS) | PASS |
| Constitution (P5+) | >= 80% | 25% on `check-constitution --phase 5` (tool threshold 65%) | FAIL (keyword scoring of `05-verification/`; on-demand check, not a gate) |
| Line coverage (re-run) | 100% (Gate 3 effective) | 100% | PASS |
| Integration coverage (Gate 3) | >= 80% | 90% | PASS |
| Mutation score (Gate 3 artifact, not re-run) | >= 70 | 98.2 (216 killed, 4 survived) | PASS |
| Logic correctness | >= 90 | not measured as a separate metric | N/A |
| Type safety (Gate 3) | >= 85 | 100 | PASS |
| Linting (Gate 3) | >= 90 | 100 | PASS |
| Architecture (Gate 3) | >= 80 | 91.7 | PASS |
| Readability (Gate 3) | >= 80 | 97.2 | PASS |
| Bandit `-ll` (re-run) | 0 medium/high | 0 issues | PASS |
| Gitleaks (re-run) | 0 leaks | 0 leaks, 108 commits | PASS |

## Performance Baseline

NFR-01 benchmarks, full-suite re-run on 2026-12-27, 10,000 rows, 100 rounds each, local machine with SQLite. The benchmark table prints no p95; the maximum is an upper bound for it.

| Metric | Baseline Value |
|--------|----------------|
| Get task: median / mean / max | 2.31 / 2.37 / 6.58 ms (p95 limit 30 ms) |
| List tasks: median / mean / max | 2.78 / 3.03 / 11.40 ms (p95 limit 80 ms) |
| Memory | not measured |
| Error rate | not measured |

## Known Issues

Source: `.methodology/bug_hunt_report.json` (findings with status `open`; several entries describe the same defect) and `04-testing/TEST_RESULTS.md`.

| Severity | Count | Description |
|----------|-------|-------------|
| HIGH / CRITICAL | 0 | The high and critical bug-hunt findings are recorded `resolved` (commits `ab118d2`, `b793555`) |
| MEDIUM | 2 defects | (1) `service/ratelimit.py` divides by `rate_per_sec` with no guard; `TASKQ_RATE_PER_SEC=0` turns an over-limit request into a 500 instead of 429. (2) `service/runner.py` uses `gather()` without `return_exceptions`; a reader error can skip the kill and leave a subprocess |
| LOW | 3 | `correlation_id` is `-` in 500 logs; redaction filter leaves `record.stack_info`; latency percentiles load the whole results table into memory |
| Test gap | 2 | TC-FR03-12 (P0, empty `X-API-Key`), TC-FR10-17 (P1, bodyless 2xx) have no test function |

## Change Log

`git log --oneline -10`:

| Date | Change | Commit / Ref |
|------|--------|--------------|
| 2026-12-27 | feat(FR-10): Gate1 PASS — score=99.3 [phase=5] | `551b8de` |
| 2026-12-27 | feat(FR-09): Gate1 PASS — score=100.0 [phase=5] | `294e07e` |
| 2026-12-27 | feat(FR-08): Gate1 PASS — score=99.1 [phase=5] | `91a3554` |
| 2026-12-27 | feat(FR-07): Gate1 PASS — score=100.0 [phase=5] | `bb02f29` |
| 2026-12-27 | feat(FR-06): Gate1 PASS — score=99.7 [phase=5] | `bfce780` |
| 2026-12-27 | feat(FR-05): Gate1 PASS — score=99.2 [phase=5] | `fc322bc` |
| 2026-12-27 | feat(FR-04): Gate1 PASS — score=100.0 [phase=5] | `69a822b` |
| 2026-12-27 | feat(FR-03): Gate1 PASS — score=98.2 [phase=5] | `3393a68` |
| 2026-12-27 | feat(FR-02): Gate1 PASS — score=99.0 [phase=5] | `ee31630` |
| 2026-12-27 | feat(FR-01): Gate1 PASS — score=99.7 [phase=5] | `ebe465c` |

## Acceptance Sign-off
- Agent A: P5 verification author (agent), session not recorded - 2026-12-27
- Approver: pending; no approval has been given
