# TEST_RESULTS.md — taskq-cool (Phase 4)

Measured at commit `f811c3a`. Scope: `03-development/tests`. Raw output: `04-testing/coverage_raw.txt`.

```
.venv/bin/python -m pytest 03-development/tests --cov=03-development/src --cov-report=term-missing -q
```

## Summary

```
219 passed, 2 warnings in 17.24s
```

Exit code 0. No failures, errors or skips. Line coverage 100% (see `COVERAGE_REPORT.md`).

`setup.cfg` sets `addopts = -x`; with no failures the run covered all 219 collected cases.

## Cases run

| Test file (under `03-development/tests/`) | Cases |
|---|---|
| `test_fr01.py` | 28 |
| `test_fr02.py` | 24 |
| `test_fr03.py` | 11 |
| `test_fr04.py` | 16 |
| `test_fr05.py` | 10 |
| `test_fr06.py` | 15 |
| `test_fr07.py` | 14 |
| `test_fr08.py` | 14 |
| `test_fr09.py` | 9 |
| `test_fr10.py` | 16 |
| `test_nfr.py` | 33 |
| `integration/test_deployment_smoke.py` | 1 |
| `integration/test_nfr_flows.py` | 12 |
| `integration/test_nfr_performance.py` | 3 |
| `integration/test_nfr_reliability.py` | 5 |
| `integration/test_nfr_security.py` | 8 |
| **Total** | **219** |

## Warnings

- `StarletteDeprecationWarning`: `httpx` with `starlette.testclient` is deprecated.
- `RuntimeWarning` from `test_app_entrypoint_wires_middleware_auth_executor_and_database`: `taskq_api.app` already in `sys.modules` before execution.

## Deferred issues

Planned cases in `TEST_PLAN.md` with no test function yet:

| TC ID | Description |
|---|---|
| TC-FR03-12 | empty `X-API-Key` value is treated as invalid (P0) |
| TC-FR10-17 | 2xx response without a body is not turned into a problem document (P1) |

Not executed in this run, so no result is claimed here:

- Mutation score (TC-N08-03).
- Integration-only coverage (TC-N10-13).
- `make verify-system` (TC-N12-06).
- Assertion scan (TC-N09-04) and traceability cross-check (TC-N09-05) as standalone commands.
