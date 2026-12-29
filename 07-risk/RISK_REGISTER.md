# Risk Register: taskq-cool

Date: 2026-12-27. Commit: 8262fd0.

## Scoring

Likelihood (L) and impact (I) are 1-5; score = L x I. HIGH >= 9, MEDIUM 5-8, LOW <= 4. For R1-R12 the inherent values convert the SPEC.md#L391-L402 ratings (high = 4, medium = 3, low = 2). Residual values and all R13-R22 ratings are the author's judgement, not measurements.

## Sources

- SPEC.md#L387-L402 (all 12 risks carried).
- .methodology/bug_hunt_report.json: 8 confirmed open findings, mapped to R13-R17.
- .methodology/deferred_fixes.md does not exist, so it contributes nothing.
- RELEASE_NOTES.md#L47-L62 and 02-architecture/SAD.md#L320 (R18-R22).
- Full test suite re-run on 2026-12-27 at 8262fd0: 224 passed.
- Commit 2d29001 (NUL bytes in captured output replaced with U+FFFD) is reflected in R1.

## Register

| ID | Risk | Category | Likelihood | Impact | Score | Level | Residual (L x I) | Status | Mitigation approach |
|---|---|---|---|---|---|---|---|---|---|
| R1 | v3 data migration loses data | Data integrity | 3 | 4 | 12 | HIGH | 2 x 4 = 8 | Closed | Mitigate: column-by-column round-trip test on SQLite and PostgreSQL. Still back up before any v3 upgrade or downgrade |
| R2 | SQL injection | Security | 2 | 4 | 8 | MEDIUM | 1 x 4 = 4 | Closed | Avoid: ORM and bound parameters only; literal migration SQL |
| R3 | API key disclosure | Security | 3 | 4 | 12 | HIGH | 1 x 4 = 4 | Closed | Mitigate: SHA-256 storage, constant-time compare, plaintext printed once |
| R4 | 403 reveals whether a resource exists | Security | 3 | 3 | 9 | HIGH | 1 x 3 = 3 | Closed | Avoid: authorize before any resource lookup |
| R5 | N+1 queries collapse on large tables | Performance | 4 | 4 | 16 | HIGH | 2 x 4 = 8 | Closed | Mitigate: SQL statement-count assertions. The list query reads no relationship, so no selectinload/joinedload is present (SPEC.md#L127) |
| R6 | Error body leaks internals | Security | 4 | 3 | 12 | HIGH | 1 x 3 = 3 | Closed | Avoid: fixed RFC 7807 fields; exception text goes only to the redacting log |
| R7 | Swallowed CancelledError hangs shutdown | Reliability | 3 | 3 | 9 | HIGH | 1 x 3 = 3 | Closed | Mitigate: re-raise, with test assertions. Code-reading note, not reproduced: runner.py#L103-L104 suppresses CancelledError after completion.cancel() and could absorb an outer cancel arriving at that await |
| R8 | Task timeout leaves an orphan process | Reliability | 3 | 3 | 9 | HIGH | 1 x 3 = 3 | Closed | Mitigate: kill the process group and reap with a bound. The reader-error path is tracked as R14 |
| R9 | Migration forgotten after deployment | Operational | 3 | 4 | 12 | HIGH | 2 x 3 = 6 | Closed | Detect: /readyz fails closed when the revision is not head |
| R10 | Connection pool exhaustion | Capacity | 3 | 3 | 9 | HIGH | 2 x 3 = 6 | Closed | Mitigate: pool_pre_ping and a fixed worker count. Behaviour under load was measured with R21 |
| R11 | Incompatible licence from a transitive dependency | Compliance | 3 | 3 | 9 | HIGH | 1 x 3 = 3 | Closed | Detect: lock file and full-tree licence test |
| R12 | Rate-bucket race over-admits | Concurrency | 3 | 2 | 6 | MEDIUM | 1 x 2 = 2 | Closed | Avoid: one transaction with a write-locking upsert |
| R13 | TASKQ_RATE_PER_SEC <= 0 is not validated: 0 turns 429 into 500 | Availability | 2 | 3 | 6 | MEDIUM | 2 x 3 = 6 | Open | Mitigate: reject values <= 0 in load_settings. Findings: service/ratelimit.py#1, service/ratelimit.py#2, service/ratelimit.py#3 |
| R14 | Stream reader error skips the kill and leaks a child process | Reliability | 2 | 3 | 6 | MEDIUM | 2 x 3 = 6 | Open | Mitigate: kill whenever the child has not exited. Findings: service/runner#2, service/runner.py#2 |
| R15 | 500 logs carry correlation_id "-" | Observability | 3 | 2 | 6 | MEDIUM | 3 x 2 = 6 | Open | Mitigate: set the context variable in the 500 handler. Finding: api/middleware.py#1. The id is still in the message text |
| R16 | Log redaction leaves record.stack_info | Security | 1 | 3 | 3 | LOW | 1 x 3 = 3 | Open | Mitigate: fold stack_info into the redacted message and clear it. Finding: logging_setup#1. No caller passes stack_info today |
| R17 | Metrics loads every result duration into memory | Performance | 3 | 2 | 6 | MEDIUM | 3 x 2 = 6 | Open | Mitigate: compute percentiles in SQL. Finding: service/metrics.py#1. Endpoint needs admin scope |
| R18 | Task stays reserved (409) after a process kill, a shutdown while the database is away, or terminal writes that keep failing; queued work is lost on restart | Reliability | 3 | 3 | 9 | HIGH | 3 x 3 = 9 | Open | Mitigated by CR-09 (leases and command watchdog, ADR-014); residual 3 x 2 = 6; queued work is still lost on restart; awaiting the owner's decision to close |
| R19 | TASKQ_MAX_CONCURRENT=0 is accepted and starts no workers | Availability | 2 | 3 | 6 | MEDIUM | 2 x 3 = 6 | Open | Mitigate: reject values < 1 at startup |
| R20 | GET /v1/tasks/{id}/runs is not paginated | Capacity | 3 | 2 | 6 | MEDIUM | 3 x 2 = 6 | Open | Mitigate: add a limit or cursor after a specification decision |
| R21 | No concurrency or PostgreSQL performance measurement | Performance | 3 | 3 | 9 | HIGH | 2 x 3 = 6 | Closed | Mitigate: measured on PostgreSQL; deploy within the conditions in the R21 plan |
| R22 | Verification gaps: two test cases without functions, 8 deferred criteria, pragma exemptions, migrations outside import contracts, no branch coverage | Quality | 3 | 3 | 9 | HIGH | 3 x 3 = 9 | Open | Mitigate: add the tests and record results for the deferred criteria |

## Evidence

| ID | Citations |
|---|---|
| R1 | SPEC.md#L391; 03-development/src/migrations/versions/v3_split_results.py#L75-L106; 03-development/tests/test_fr07.py#L331. The tests in test_fr07.py use a SQLite file (test_fr07.py#L101). Since CR-08 the PostgreSQL statements (v3_split_results.py#L32-L43, #L60-L71) are exercised too: 03-development/tests_postgres/test_postgres_migrations.py#L53 compares every column after a round trip and passed on PostgreSQL 16 in CI run 52349152549 (2026-12-28, commit 171e647). New output replaces NUL (03-development/src/taskq_api/service/runner.py#L44; 03-development/tests/test_fr02.py#L610); per that test, a NUL already stored in SQLite can be cut on downgrade (not reproduced) |
| R2 | SPEC.md#L392; 03-development/tests/test_fr01.py#L402; bug hunt repository/task_repo.py#1 (refuted) |
| R3 | SPEC.md#L393; 03-development/src/taskq_api/service/auth.py#L55; 03-development/tests/test_fr03.py#L163, #L188, #L269 |
| R4 | SPEC.md#L394; 03-development/src/taskq_api/api/deps.py#L60-L78; 03-development/tests/test_fr04.py#L218 |
| R5 | SPEC.md#L395; 03-development/src/taskq_api/repository/task_repo.py#L70-L87; 03-development/tests/test_fr06.py#L310; 03-development/tests/integration/test_nfr_performance.py#L84 |
| R6 | SPEC.md#L396; 03-development/src/taskq_api/api/problems.py#L32-L39, #L63-L71 |
| R7 | SPEC.md#L397; 03-development/src/taskq_api/service/runner.py#L100-L104; 03-development/tests/test_fr08.py#L291; 03-development/tests/test_nfr.py#L209 |
| R8 | SPEC.md#L398; 03-development/src/taskq_api/service/runner.py#L52-L68, #L94-L104; 03-development/tests/test_fr08.py#L277, #L315 |
| R9 | SPEC.md#L399; 03-development/src/taskq_api/service/health.py#L20; 03-development/tests/test_fr09.py#L174 |
| R10 | SPEC.md#L400; 03-development/src/taskq_api/repository/session.py#L47; 03-development/tests/test_fr06.py#L325; 03-development/tests/test_fr08.py#L241 |
| R11 | SPEC.md#L401; 03-development/tests/test_nfr.py#L354, #L375 |
| R12 | SPEC.md#L402; 03-development/src/taskq_api/service/ratelimit.py#L25-L32; 03-development/tests/test_fr05.py#L260, #L300. SQLite only |
| R13 | 03-development/src/taskq_api/service/ratelimit.py#L33; 03-development/src/taskq_api/config.py#L49 |
| R14 | 03-development/src/taskq_api/service/runner.py#L83-L104 (the finding cites the pre-ab118d2 line numbers; the skip condition is now #L95) |
| R15 | 03-development/src/taskq_api/api/middleware.py#L64-L68; 03-development/src/taskq_api/api/problems.py#L63-L70 |
| R16 | 03-development/src/taskq_api/logging_setup.py#L22-L28 |
| R17 | 03-development/src/taskq_api/service/metrics.py#L29-L32 |
| R18 | 02-architecture/SAD.md#L244, #L320; 02-architecture/adr/ADR.md#L155; RELEASE_NOTES.md#L49, #L53 |
| R19 | 03-development/src/taskq_api/config.py#L51; 03-development/src/taskq_api/service/executor.py#L158; RELEASE_NOTES.md#L54 |
| R20 | RELEASE_NOTES.md#L55 |
| R21 | RELEASE_NOTES.md#L56 (the gap as released); 07-risk/RISK_MITIGATION_PLANS.md, R21 (measurement of 2026-12-29 and deployment conditions) |
| R22 | RELEASE_NOTES.md#L33, #L60-L62; .methodology/degradations.jsonl (gate:ac-deferred) |

## Open bug-hunt finding traceability

| Finding id | Severity | Risk |
|---|---|---|
| service/ratelimit.py#1 | medium | R13 |
| service/ratelimit.py#2 | medium | R13 |
| service/ratelimit.py#3 | medium | R13 |
| service/runner#2 | medium | R14 |
| service/runner.py#2 | medium | R14 |
| api/middleware.py#1 | low | R15 |
| logging_setup#1 | low | R16 |
| service/metrics.py#1 | low | R17 |
