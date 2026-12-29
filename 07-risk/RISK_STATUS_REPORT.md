# Risk Status Report: taskq-cool

Date: 2026-12-27. Commit: 8262fd0.

## Summary

- Total risks: 22. Open: 10. Closed: 12.
- HIGH (inherent): 13, of which open: 3 (R18, R21, R22).
- Confirmed open bug-hunt findings: 8 (R13-R17).
- "Closed" means the mitigation is implemented and its tests are in the suite (224 passed on 2026-12-27). It does not mean the risk is zero; see the residual rating.
- R1 was closed on 2026-12-29 by the project owner: the v3 round trip now also passes column by column on PostgreSQL 16 in CI (CR-08). Backing up before a v3 upgrade or downgrade is still required, because a NUL stored in SQLite before 2d29001 can be cut on downgrade (not reproduced).
- The risk documents change no source code. Commit 2d29001 (NUL replacement in captured output) landed after the previous revision; it does not close any risk.

## Status

| ID | Risk | Level | Status | Mitigation owner | Target date |
|---|---|---|---|---|---|
| R1 | v3 data migration loses data | HIGH | Closed | Project owner | Done 2026-12-29 |
| R2 | SQL injection | MEDIUM | Closed | Project owner | Done 2026-12-27 |
| R3 | API key disclosure | HIGH | Closed | Project owner | Done 2026-12-27 |
| R4 | 403 reveals whether a resource exists | HIGH | Closed | Project owner | Done 2026-12-27 |
| R5 | N+1 queries collapse on large tables | HIGH | Closed | Project owner | Done 2026-12-27 |
| R6 | Error body leaks internals | HIGH | Closed | Project owner | Done 2026-12-27 |
| R7 | Swallowed CancelledError hangs shutdown | HIGH | Closed | Project owner | Done 2026-12-27 |
| R8 | Task timeout leaves an orphan process | HIGH | Closed | Project owner | Done 2026-12-27 |
| R9 | Migration forgotten after deployment | HIGH | Closed | Project owner | Done 2026-12-27 |
| R10 | Connection pool exhaustion | HIGH | Closed | Project owner | Done 2026-12-27 |
| R11 | Incompatible licence from a transitive dependency | HIGH | Closed | Project owner | Done 2026-12-27 |
| R12 | Rate-bucket race over-admits | MEDIUM | Closed | Project owner | Done 2026-12-27 |
| R13 | TASKQ_RATE_PER_SEC <= 0 is not validated: 0 turns 429 into 500 | MEDIUM | Open | Project owner | 2027-01-15 (proposed) |
| R14 | Stream reader error skips the kill and leaks a child process | MEDIUM | Open | Project owner | 2027-01-15 (proposed) |
| R15 | 500 logs carry correlation_id "-" | MEDIUM | Open | Project owner | 2027-02-15 (proposed) |
| R16 | Log redaction leaves record.stack_info | LOW | Open | Project owner | 2027-02-15 (proposed) |
| R17 | Metrics loads every result duration into memory | MEDIUM | Open | Project owner | 2027-02-15 (proposed) |
| R18 | Task stays reserved (409) after a process kill, a shutdown while the database is away, or terminal writes that keep failing; queued work is lost on restart | HIGH | Open | Project owner | 2027-01-15 (proposed) |
| R19 | TASKQ_MAX_CONCURRENT=0 is accepted and starts no workers | MEDIUM | Open | Project owner | 2027-01-15 (proposed) |
| R20 | GET /v1/tasks/{id}/runs is not paginated | MEDIUM | Open | Project owner | 2027-02-15 (proposed) |
| R21 | No concurrency or PostgreSQL performance measurement | HIGH | Open | Project owner | 2027-01-15 (proposed) |
| R22 | Verification gaps: two test cases without functions, 8 deferred criteria, pragma exemptions, migrations outside import contracts, no branch coverage | HIGH | Open | Project owner | 2027-01-15 (proposed) |

## Decisions needed

- Approve or change the proposed target dates and name an individual owner.
- R18: decide OI-10 (02-architecture/SAD.md#L304).
- R20: decide whether run history is paginated (RELEASE_NOTES.md#L55).
- Whether deployment on PostgreSQL may proceed before R21 is closed. Recommendation: no.

## Next review

2027-01-15 (proposed).
