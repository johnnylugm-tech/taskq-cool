# Risk Mitigation Plans: taskq-cool

Date: 2026-12-27. Commit: 8262fd0.

Owner is the role "Project owner"; no individual has been assigned in the repository. Target dates for open risks are proposals and are not yet approved.

## Formal plans (HIGH: inherent L x I >= 9)

### R1: v3 data migration loses data

- Score: 3 x 4 = 12 (HIGH); residual 2 x 4 = 8; status Closed
- Strategy: Mitigate: column-by-column round-trip test on SQLite and PostgreSQL
- Action: Run the upgrade/downgrade round trip against PostgreSQL; back up the database before any v3 upgrade or downgrade; before a downgrade, check stored output tails for NUL in rows written before 2d29001
- Verification: Column-by-column comparison passes on PostgreSQL
- Contingency: Restore the backup
- Owner: Project owner
- Deadline: Done 2026-12-29 (closed by the project owner)
- Citations: SPEC.md#L391; 03-development/src/migrations/versions/v3_split_results.py#L75-L106; 03-development/tests/test_fr07.py#L331. The tests in test_fr07.py use a SQLite file (test_fr07.py#L101). Since CR-08 the PostgreSQL statements (v3_split_results.py#L32-L43, #L60-L71) are exercised too: 03-development/tests_postgres/test_postgres_migrations.py#L53 compares every column after a round trip and passed on PostgreSQL 16 in CI run 52349152549 (2026-12-28, commit 171e647)

### R3: API key disclosure

- Score: 3 x 4 = 12 (HIGH); residual 1 x 4 = 4; status Closed
- Strategy: Mitigate: SHA-256 storage, constant-time compare, plaintext printed once
- Action: Keep hash-only storage; rotate any key suspected of disclosure
- Verification: test_fr03.py and gitleaks pass each release
- Contingency: Revoke the key and issue a new one
- Owner: Project owner
- Deadline: Implemented 2026-12-27; re-verify at each release
- Citations: SPEC.md#L393; 03-development/src/taskq_api/service/auth.py#L55; 03-development/tests/test_fr03.py#L163, #L188, #L269

### R4: 403 reveals whether a resource exists

- Score: 3 x 3 = 9 (HIGH); residual 1 x 3 = 3; status Closed
- Strategy: Avoid: authorize before any resource lookup
- Action: Keep the single authorization gate; every new /v1 route declares a scope
- Verification: test_fr04.py#L218 passes
- Contingency: Patch the route and review access logs
- Owner: Project owner
- Deadline: Implemented 2026-12-27; re-verify at each release
- Citations: SPEC.md#L394; 03-development/src/taskq_api/api/deps.py#L60-L78; 03-development/tests/test_fr04.py#L218

### R5: N+1 queries collapse on large tables

- Score: 4 x 4 = 16 (HIGH); residual 2 x 4 = 8; status Closed
- Strategy: Mitigate: SQL statement-count assertions. The list query reads no relationship, so no selectinload/joinedload is present (SPEC.md#L127)
- Action: Keep statement-count tests; add selectinload/joinedload with any new relationship read
- Verification: test_fr06.py#L310 and test_nfr_performance.py#L84 pass
- Contingency: Revert the change that added per-row queries
- Owner: Project owner
- Deadline: Implemented 2026-12-27; re-verify at each release
- Citations: SPEC.md#L395; 03-development/src/taskq_api/repository/task_repo.py#L70-L87; 03-development/tests/test_fr06.py#L310; 03-development/tests/integration/test_nfr_performance.py#L84

### R6: Error body leaks internals

- Score: 4 x 3 = 12 (HIGH); residual 1 x 3 = 3; status Closed
- Strategy: Avoid: fixed RFC 7807 fields; exception text goes only to the redacting log
- Action: Keep fixed problem fields; review any new detail string
- Verification: FR-10 tests pass
- Contingency: Replace the detail with a fixed text
- Owner: Project owner
- Deadline: Implemented 2026-12-27; re-verify at each release
- Citations: SPEC.md#L396; 03-development/src/taskq_api/api/problems.py#L32-L39, #L63-L71

### R7: Swallowed CancelledError hangs shutdown

- Score: 3 x 3 = 9 (HIGH); residual 1 x 3 = 3; status Closed
- Strategy: Mitigate: re-raise, with test assertions. Code-reading note, not reproduced: runner.py#L103-L104 suppresses CancelledError after completion.cancel() and could absorb an outer cancel arriving at that await
- Action: Keep re-raise tests; write a test for an outer cancel during the reap at runner.py#L103-L104
- Verification: New test shows CancelledError propagates
- Contingency: Change the reap to re-raise a pending cancel
- Owner: Project owner
- Deadline: Implemented 2026-12-27; re-verify at each release
- Citations: SPEC.md#L397; 03-development/src/taskq_api/service/runner.py#L100-L104; 03-development/tests/test_fr08.py#L291; 03-development/tests/test_nfr.py#L209

### R8: Task timeout leaves an orphan process

- Score: 3 x 3 = 9 (HIGH); residual 1 x 3 = 3; status Closed
- Strategy: Mitigate: kill the process group and reap with a bound. The reader-error path is tracked as R14
- Action: Keep process-group kill and timeout tests
- Verification: test_fr08.py#L277 and #L315 pass
- Contingency: Restart the service and remove orphans by hand
- Owner: Project owner
- Deadline: Implemented 2026-12-27; re-verify at each release
- Citations: SPEC.md#L398; 03-development/src/taskq_api/service/runner.py#L52-L68, #L94-L104; 03-development/tests/test_fr08.py#L277, #L315

### R9: Migration forgotten after deployment

- Score: 3 x 4 = 12 (HIGH); residual 2 x 3 = 6; status Closed
- Strategy: Detect: /readyz fails closed when the revision is not head
- Action: Run migrate before traffic; gate the deployment on /readyz
- Verification: test_fr09.py#L174 passes
- Contingency: Run the migration; the instance stays out of rotation until ready
- Owner: Project owner
- Deadline: Implemented 2026-12-27; re-verify at each release
- Citations: SPEC.md#L399; 03-development/src/taskq_api/service/health.py#L20; 03-development/tests/test_fr09.py#L174

### R10: Connection pool exhaustion

- Score: 3 x 3 = 9 (HIGH); residual 2 x 3 = 6; status Closed
- Strategy: Mitigate: pool_pre_ping and a fixed worker count. Behaviour under load was measured with R21
- Action: Pool use was measured with R21 on 2026-12-29: at most 15 connections per process, no checkout timeout up to 100 concurrent requests
- Verification: No pool timeout in the load run
- Contingency: Raise TASKQ_DB_POOL_SIZE or lower TASKQ_MAX_CONCURRENT
- Owner: Project owner
- Deadline: Implemented 2026-12-27; re-verify at each release
- Citations: SPEC.md#L400; 03-development/src/taskq_api/repository/session.py#L47; 03-development/tests/test_fr06.py#L325; 03-development/tests/test_fr08.py#L241

### R11: Incompatible licence from a transitive dependency

- Score: 3 x 3 = 9 (HIGH); residual 1 x 3 = 3; status Closed
- Strategy: Detect: lock file and full-tree licence test
- Action: Re-run the licence test whenever requirements.lock changes
- Verification: test_nfr.py#L354 and #L375 pass
- Contingency: Pin back or replace the dependency
- Owner: Project owner
- Deadline: Implemented 2026-12-27; re-verify at each release
- Citations: SPEC.md#L401; 03-development/tests/test_nfr.py#L354, #L375

### R18: Task stays reserved (409) after a process kill, a shutdown while the database is away, or terminal writes that keep failing; queued work is lost on restart

- Score: 3 x 3 = 9 (HIGH); residual 3 x 2 = 6; status Open
- Strategy: Mitigate (owner decision on OI-10, 2026-12-29): reservations expire unless renewed, and a watchdog stops commands their server no longer covers (CR-09, ADR-014). Stays Open until the owner decides to close
- Action: Stop every server before upgrading to v4. What remains: queued work is still lost on restart; an abandoned task keeps its status until it is run again; a database outage longer than 25 s stops running commands; commands run unguarded while no watchdog can be started
- Verification: CR-09, 2026-12-29: kill -9, Ctrl-C, a frozen server and database outages were run against real servers on SQLite, PostgreSQL 16 and Linux with no overlapping execution (before the review fixes); the tests in test_fr02.py, test_fr08.py and tests_postgres cover the final code and passed in CI on 9cceecf
- Contingency: Run the task again once its lease (30 s) has run out
- Owner: Project owner
- Deadline: 2027-01-15 (proposed)
- Citations: 02-architecture/SAD.md#L244, #L320; 02-architecture/adr/ADR.md#L155; RELEASE_NOTES.md#L49, #L53

### R21: No concurrency or PostgreSQL performance measurement

- Score: 3 x 3 = 9 (HIGH); residual 2 x 3 = 6; status Closed
- Strategy: Mitigate: measured on PostgreSQL; deploy within the conditions below
- Action: Deploy with a round trip from the application to PostgreSQL of at most 0.25 ms, or confirm a longer one (up to 0.5 ms) by measuring on the production host; add server processes when one averages more than about 5 concurrent requests, keeping processes x 16 (CR-09 adds one renewal connection per process) within the connections the database can give (with the PostgreSQL default max_connections of 100, at most 6 processes; calculated, not run since CR-09); measure again on the production host
- Verification: Results recorded against the NFR-01 limits
- Contingency: Reduce the database round trips of a read request (22 client messages counted per GET)
- Owner: Project owner
- Deadline: Done 2026-12-29 (closed by the project owner)
- Interpretation (project owner, 2026-12-29): NFR-01 states no concurrency, so its limits apply to sequential requests
- Citations: SPEC.md#L177-L181; 03-development/tests/integration/test_nfr_performance.py

Measured on 2026-12-29: 10,000 tasks, PostgreSQL 16, pg8000 1.31.8, one server process, p95 in ms. Limits: get one task 30, list 50 tasks 80. The host was a developer Mac (M3 Ultra) with a 2 CPU Docker virtual machine; each cell was run once or twice. The scripts were not committed.

| Concurrent requests | PostgreSQL get / list | SQLite get / list |
|---|---|---|
| 1 | 2-3 / about 3 (application and database both in containers) | 1.3 / 1.8 |
| 5 | 11-13 / 14-16 | 7-9 / 10-13 |
| 10 | 28-31 / 33-37 | 19-22 / 35-46 |
| 20 | 48-52 / 61-67 | 54-57 / 90-93 |
| 50 | 127-137 / 169-178 | 111-115 / 299-322 |

- Left out of the table: runs over HTTP whose load generator was a single Python process gave 330-580 (get or list) at 50 concurrent; they were taken as limited by the generator.
- With one process no request failed, up to 100 concurrent requests. One process served about 400-570 requests per second on PostgreSQL, limited by application CPU. Four processes at 20 concurrent: 30 / 29. Application and database in a 2 CPU Linux container, 10 concurrent: get 43.
- With background runs and 5 concurrent requests: 17 / 21.
- 20 concurrent requests sharing one API key: p95 105-141, because the rate bucket row is locked in turn.
- Added network delay (Linux netem), sequential get p95. Virtual machine otherwise idle: 0.25 ms gives 27-29, 0.5 ms gives 37-39 (over the limit), 1 ms gives 55. CPU kept awake by low priority busy loops: 11, 17 and 28. The difference is taken to be a wake-up effect; its size on a production host is unknown. At 2 ms it was not measured reliably; from 22 messages per request it would be about 47 with the CPU awake.
- Connection pool: 5 plus 10 overflow per process. Peak in use was 15 from about 20 concurrent requests; up to 100 concurrent no checkout timed out (limit 30 s).
- Several processes (uvicorn --workers 4; the run queue and TASKQ_MAX_CONCURRENT are per process): 10 concurrent run requests for each of 30 tasks gave no overlapping runs (one run under heavier load accepted 3 tasks a second time, after their first run had ended); a burst of 20 admitted exactly 20 of 300 requests; 40 running tasks were deleted with no result left behind; on SIGTERM or SIGINT all 80 accepted runs finished, and with TASKQ_DRAIN_TIMEOUT=2 and 5 s commands all became interrupted; no task stayed reserved.
- max_connections 100 with 200 concurrent requests: 4 processes had no error; 8 processes answered many requests with 503, and every refused run left its task pending.
- These several-process checks were run once by script and are not in the test suite.
- Not measured: a real network between hosts, more than 10,000 rows, 6 processes at the connection limit, one of several processes being killed, several application hosts, a slow database with a full pool.

### R22: Verification gaps: two test cases without functions, 8 deferred criteria, pragma exemptions, migrations outside import contracts, no branch coverage

- Score: 3 x 3 = 9 (HIGH); residual 3 x 3 = 9; status Open
- Strategy: Mitigate: add the tests and record results for the deferred criteria
- Action: Write test functions for TC-FR03-12 and TC-FR10-17; run and record the 8 deferred criteria; review pragma exemptions; add migrations to an import contract; measure branch coverage
- Verification: Each item has a recorded result
- Contingency: Carry the remaining items as accepted gaps in the release notes
- Owner: Project owner
- Deadline: 2027-01-15 (proposed)
- Citations: RELEASE_NOTES.md#L33, #L60-L62; .methodology/degradations.jsonl (gate:ac-deferred)

## Response plans (MEDIUM and LOW)

| ID | Level | Action | Verification | Owner | Deadline |
|---|---|---|---|---|---|
| R2 | MEDIUM | Keep the SQL concatenation scan and injection test in each release | Scan has 0 hits | Project owner | Ongoing |
| R12 | MEDIUM | Keep the concurrency tests; the exact limit is also tested on PostgreSQL since CR-08 | test_fr05.py#L260 and tests_postgres pass | Project owner | Ongoing |
| R13 | MEDIUM | Raise at startup when TASKQ_RATE_PER_SEC <= 0 | Test: load_settings rejects 0 and negative values | Project owner | 2027-01-15 (proposed) |
| R14 | MEDIUM | In the finally block, kill when process.returncode is None | Test: a raising reader leaves no live child | Project owner | 2027-01-15 (proposed) |
| R15 | MEDIUM | Set correlation_id_var in _handle_unexpected | Test: the 500 log record field equals the response id | Project owner | 2027-02-15 (proposed) |
| R16 | LOW | Redact and clear record.stack_info | Test: stack_info=True output holds no secret | Project owner | 2027-02-15 (proposed) |
| R17 | MEDIUM | Query percentiles by rank with ORDER BY, OFFSET and LIMIT | FR-09 percentile tests pass with bounded rows loaded | Project owner | 2027-02-15 (proposed) |
| R19 | MEDIUM | Raise at startup when TASKQ_MAX_CONCURRENT < 1 | Test: load_settings rejects 0 | Project owner | 2027-01-15 (proposed) |
| R20 | MEDIUM | Decide on pagination for runs, then implement it | Test: response size is bounded | Project owner | 2027-02-15 (proposed) |
