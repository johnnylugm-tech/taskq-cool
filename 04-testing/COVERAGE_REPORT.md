# COVERAGE_REPORT.md — taskq-cool (Phase 4)

Source: `04-testing/coverage_raw.txt`, measured at commit `f811c3a`.

Command:

```
.venv/bin/python -m pytest 03-development/tests --cov=03-development/src --cov-report=term-missing -q
```

## Overall

**Line coverage: 100%** (969 statements, 0 missed). `coverage report --format=total` prints `100`.

Gate 3 minimum is 80%. TEST_PLAN exit criterion is 100%. Both are met.

Branch coverage was not measured.

## Per module

| Module | Statements | Missed | Cover | Uncovered lines |
|---|---|---|---|---|
| `03-development/src/migrations/__init__.py` | 0 | 0 | 100% | none |
| `03-development/src/migrations/env.py` | 22 | 0 | 100% | none |
| `03-development/src/migrations/versions/__init__.py` | 0 | 0 | 100% | none |
| `03-development/src/migrations/versions/v1_initial.py` | 17 | 0 | 100% | none |
| `03-development/src/migrations/versions/v2_tags.py` | 14 | 0 | 100% | none |
| `03-development/src/migrations/versions/v3_split_results.py` | 17 | 0 | 100% | none |
| `03-development/src/taskq_api/__init__.py` | 0 | 0 | 100% | none |
| `03-development/src/taskq_api/__main__.py` | 45 | 0 | 100% | none |
| `03-development/src/taskq_api/api/__init__.py` | 0 | 0 | 100% | none |
| `03-development/src/taskq_api/api/deps.py` | 33 | 0 | 100% | none |
| `03-development/src/taskq_api/api/health.py` | 11 | 0 | 100% | none |
| `03-development/src/taskq_api/api/metrics.py` | 12 | 0 | 100% | none |
| `03-development/src/taskq_api/api/middleware.py` | 28 | 0 | 100% | none |
| `03-development/src/taskq_api/api/problems.py` | 28 | 0 | 100% | none |
| `03-development/src/taskq_api/api/runs.py` | 15 | 0 | 100% | none |
| `03-development/src/taskq_api/api/schemas.py` | 40 | 0 | 100% | none |
| `03-development/src/taskq_api/api/tasks.py` | 25 | 0 | 100% | none |
| `03-development/src/taskq_api/app.py` | 31 | 0 | 100% | none |
| `03-development/src/taskq_api/config.py` | 20 | 0 | 100% | none |
| `03-development/src/taskq_api/errors.py` | 59 | 0 | 100% | none |
| `03-development/src/taskq_api/logging_setup.py` | 27 | 0 | 100% | none |
| `03-development/src/taskq_api/models/__init__.py` | 0 | 0 | 100% | none |
| `03-development/src/taskq_api/models/domain.py` | 48 | 0 | 100% | none |
| `03-development/src/taskq_api/models/redaction.py` | 5 | 0 | 100% | none |
| `03-development/src/taskq_api/models/validation.py` | 13 | 0 | 100% | none |
| `03-development/src/taskq_api/repository/__init__.py` | 0 | 0 | 100% | none |
| `03-development/src/taskq_api/repository/key_repo.py` | 16 | 0 | 100% | none |
| `03-development/src/taskq_api/repository/orm.py` | 43 | 0 | 100% | none |
| `03-development/src/taskq_api/repository/rate_repo.py` | 20 | 0 | 100% | none |
| `03-development/src/taskq_api/repository/result_repo.py` | 18 | 0 | 100% | none |
| `03-development/src/taskq_api/repository/schema_state.py` | 23 | 0 | 100% | none |
| `03-development/src/taskq_api/repository/session.py` | 39 | 0 | 100% | none |
| `03-development/src/taskq_api/repository/task_repo.py` | 54 | 0 | 100% | none |
| `03-development/src/taskq_api/service/__init__.py` | 0 | 0 | 100% | none |
| `03-development/src/taskq_api/service/auth.py` | 28 | 0 | 100% | none |
| `03-development/src/taskq_api/service/executor.py` | 77 | 0 | 100% | none |
| `03-development/src/taskq_api/service/health.py` | 6 | 0 | 100% | none |
| `03-development/src/taskq_api/service/metrics.py` | 13 | 0 | 100% | none |
| `03-development/src/taskq_api/service/ratelimit.py` | 11 | 0 | 100% | none |
| `03-development/src/taskq_api/service/runner.py` | 45 | 0 | 100% | none |
| `03-development/src/taskq_api/service/runs.py` | 31 | 0 | 100% | none |
| `03-development/src/taskq_api/service/tasks.py` | 35 | 0 | 100% | none |
| **TOTAL** | 969 | 0 | 100% | none |

## Uncovered lines

None.
