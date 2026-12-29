# MAINTENANCE_LOG — Phase 9 Change Request Index

> ASPICE SUP.9 (problem resolution) / SUP.10 (change request management).
> Machine state: `.methodology/change_requests/CR-NN.json` — this file is the human-readable index.
> Rows are appended automatically by `harness_cli.py cr-close`; do not hand-edit closed rows.

| CR | Type | Title | Status | FRs | Fix commit | Closed |
|----|------|-------|--------|-----|------------|--------|
| CR-01 | CR-BUG | NFR-01 GET /v1/tasks/{id} p95 intermittently exceeds 30ms in CI | CLOSED | FR-03, FR-04, FR-05, FR-06 | 55873def63520b3625b306547db32b547a50af37 | 2026-12-28T10:55:16.289784+00:00 |
| CR-02 | CR-BUG | PostgreSQL driver pg8000 missing from runtime requirements | CLOSED | FR-06, FR-07 | a376f995169a367d4b20900112d8ce65c2a12aae | 2026-12-28T12:39:18.578289+00:00 |
| CR-04 | CR-BUG | PostgreSQL connection refusals give 500 instead of 503 | CLOSED | FR-06 | 26e3ad31f8b2e37a1e55a9daf78fda0c87922cc9 | 2026-12-28T12:54:24.620406+00:00 |
| CR-03 | CR-BUG | NUL character in task name or command gives 500 on PostgreSQL | CLOSED | FR-01, FR-02, FR-06 | 3effb45bc7b690e016a869fe9a9a6e3c21277d6c | 2026-12-28T13:03:46.892824+00:00 |
| CR-06 | CR-BUG | Task stays running for ever when the database is away as it ends | CLOSED | FR-02, FR-06, FR-08 | d7a10ab65b0dc5827a4c267fcc816bad2847433f | 2026-12-28T13:27:31.069516+00:00 |
| CR-07 | CR-BUG | Task stays reserved when the acknowledgement of its reservation is lost | CLOSED | FR-02, FR-06, FR-08 | 3220f8cad0ac351173f0e06d0dcb544b2f3bda06 | 2026-12-28T13:58:28.482607+00:00 |
| CR-05 | CR-BUG | Valid long task name gives 500 on PostgreSQL | CLOSED | FR-01, FR-07 | 3a6dd7a933727f280493bd73f0abdca4f605ef1f | 2026-12-28T15:57:14.346209+00:00 |
| CR-08 | CR-FEAT | Run the PostgreSQL behaviour tests in CI | CLOSED | FR-07 | 01e4a0177655a2f99b9a3914f97037ddffd0004c | 2026-12-28T17:39:50.916424+00:00 |
| CR-09 | CR-FEAT | Reservations expire with their owner; commands end with their server (OI-10, R18) | CLOSED | FR-02, FR-07, FR-08 | 59afb57 | 2026-12-29T14:56:34.119526+00:00 |
