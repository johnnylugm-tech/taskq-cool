# Specification Tracking Matrix — `taskq-api`

## Project Info
- Project Name: taskq-api
- Version: v1.0.0
- Created: 2026-12-25
- Canonical spec: `SPEC.md`
- Requirements source: `01-requirements/SRS.md`

## Specification Status

> **The Status column is machine-refreshed** — `advance-phase` overwrites each
> FR's Status from `build_traceability`'s live code/test scan. The authoritative
> status is that scan / `quality_manifest.json`, not this table.
>
> Intent Class and Decision Framework are descriptive labels for readers. Owner (in Notes)
> is the provisional responsible layer from the NFR-06 layering; `SAD.md` settles module ownership.

| FR ID | Spec Description | Intent Class | Decision Framework | Status | Notes |
|-------|-----------------|--------------|-------------------|--------|-------|
| FR-01 | 任務資源 CRUD API (AC-1.1 ~ AC-1.10; `SPEC.md:79-91`) | API contract | REST resource + pydantic v2 validation, cursor pagination | VERIFIED | Owner: api / service / repository. Open: OI-01, OI-03, OI-08 |
| FR-02 | 任務執行端點 (AC-2.1 ~ AC-2.7; `SPEC.md:93-99`) | Execution behaviour | State machine + subprocess without shell | VERIFIED | Owner: api / service. High-risk: `taskq_api.service.runner`. Open: OI-04, OI-07, OI-08 |
| FR-03 | API Key 認證 (AC-3.1 ~ AC-3.6; `SPEC.md:101-107`) | Security control | SHA-256 hash storage + constant-time compare | VERIFIED | Owner: api / service / repository. High-risk: `taskq_api.service.auth` |
| FR-04 | Scope 授權 (AC-4.1 ~ AC-4.4; `SPEC.md:109-113`) | Security control | Hierarchical scope, single FastAPI dependency | VERIFIED | Owner: api / service. High-risk: `taskq_api.service.auth` |
| FR-05 | 流量控制 (AC-5.1 ~ AC-5.4; `SPEC.md:115-120`) | Traffic control | Per-token token bucket, row-level lock | VERIFIED | Owner: api / service / repository. Open: OI-02 |
| FR-06 | 持久化層與交易邊界 (AC-6.1 ~ AC-6.5; `SPEC.md:122-128`) | Data integrity | Repository layer + per-request Session transaction | VERIFIED | Owner: repository. High-risk: `taskq_api.repository.session`. Open: OI-06 |
| FR-07 | Schema Migration,Alembic 四步演進 (AC-7.1 ~ AC-7.10; `SPEC.md:130-143`) | Data migration | Reversible revisions, real-DB round-trip verification | VERIFIED | Owner: migrations. High-risk: `migrations/versions/v3_split_results.py`. Open: OI-02 |
| FR-08 | 非同步執行器 (AC-8.1 ~ AC-8.5; `SPEC.md:145-150`) | Concurrency / lifecycle | `asyncio.TaskGroup`, bounded concurrency, graceful drain | VERIFIED | Owner: service. High-risk: `taskq_api.service.runner`. Open: OI-07 |
| FR-09 | 健康檢查與可觀測性 (AC-9.1 ~ AC-9.5; `SPEC.md:152-160`) | Observability | Liveness / readiness (fail closed) + metrics | VERIFIED | Owner: api / service / repository. Open: OI-05 |
| FR-10 | 錯誤契約 RFC 7807 (AC-10.1 ~ AC-10.5; `SPEC.md:162-168`) | Error contract | `application/problem+json`, no internal detail | VERIFIED | Owner: api / errors. Open: OI-03 |

Open issue (OI-xx) definitions: `01-requirements/SRS.md` §7. NFR-01 ~ NFR-12 are specified in `01-requirements/SRS.md` §4.

## Update log

| Date | Change | By |
|------|--------|----|
| 2026-12-25 | Initial creation: FR-01 ~ FR-10 from SRS.md | Agent A |
