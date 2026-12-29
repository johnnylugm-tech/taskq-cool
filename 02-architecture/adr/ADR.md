# Architecture Decision Records (ADR) — `taskq-api`

Sources: `SPEC.md` v1.0.0 and `02-architecture/SAD.md`. Section references (§) point to the SAD unless marked SPEC.

| ADR | Title | Status |
|-----|-------|--------|
| ADR-001 | Python 3.11 with a pinned third-party stack | Accepted |
| ADR-002 | Layered architecture enforced by `import-linter` | Accepted |
| ADR-003 | Synchronous SQLAlchemy sessions behind a unit of work | Accepted |
| ADR-004 | One relational model on SQLite and PostgreSQL, `pg8000` driver | Accepted |
| ADR-005 | In-process asyncio executor with a fixed worker pool | Accepted |
| ADR-006 | Run state held in the database with conditional updates | Accepted |
| ADR-007 | Child processes started without a shell | Accepted |
| ADR-008 | Database transactions for atomicity, Alembic for schema change | Accepted |
| ADR-009 | Fail-closed readiness, no circuit breaker | Accepted |
| ADR-010 | HTTP interface: versioned REST, keyset pagination, RFC 7807 errors | Accepted |
| ADR-011 | Hashed API keys and a single authorization dependency | Accepted |
| ADR-012 | Database-backed token bucket | Accepted |
| ADR-013 | Redaction and correlation id at every output boundary | Accepted |
| ADR-014 | Expiring reservations and a command watchdog per server | Accepted |

## Traceability matrix

Maps each specification requirement in the SRS (`01-requirements/SRS.md`) to the decisions that satisfy it. NFRs without an owning ADR are cross-cutting; their design response is in SAD §4.

| Requirement | Subject | Decisions |
|-------------|---------|-----------|
| FR-01 | Task CRUD API | ADR-010 |
| FR-02 | Task execution | ADR-005, ADR-006, ADR-007, ADR-014 |
| FR-03 | API key authentication | ADR-011 |
| FR-04 | Scope authorization | ADR-011 |
| FR-05 | Rate limiting | ADR-012 |
| FR-06 | Persistence and transaction boundary | ADR-003, ADR-008 |
| FR-07 | Schema migration | ADR-004, ADR-008, ADR-014 |
| FR-08 | Asynchronous executor | ADR-005, ADR-007, ADR-014 |
| FR-09 | Health and observability | ADR-009 |
| FR-10 | RFC 7807 error contract | ADR-010, ADR-013 |
| NFR-01 | Performance and query efficiency | ADR-003, ADR-010 |
| NFR-02 | HTTP and data layer security | ADR-007, ADR-011, ADR-013 |
| NFR-03 | Error handling, transactions, async correctness | ADR-005, ADR-008, ADR-009 |
| NFR-04 | Sensitive data redaction | ADR-013 |
| NFR-05 | Documentation coverage | Cross-cutting, no single owning decision (SAD §4) |
| NFR-06 | Layering contract | ADR-002 |
| NFR-07 | Dependency and licence compliance | ADR-001, ADR-004 |
| NFR-08 | Mutation testing | Cross-cutting, no single owning decision (SAD §4) |
| NFR-09 | Verification authenticity | Cross-cutting, no single owning decision (SAD §4) |
| NFR-10 | Integration coverage | Cross-cutting, no single owning decision (SAD §4) |
| NFR-11 | Readability | Cross-cutting, no single owning decision (SAD §4) |
| NFR-12 | System verification target | Cross-cutting, no single owning decision (SAD §1.1, §4) |

## ADR-001: Python 3.11 with a pinned third-party stack

### Status
Accepted

### Context
SPEC §1 and §2 require Python 3.11, FastAPI, pydantic v2, SQLAlchemy 2.x, Alembic and an ASGI server. The project interpreter (`.venv/bin/python --version`) is Python 3.11.15. NFR-07 limits runtime dependencies, including transitive ones, to MIT, MIT-0, BSD-2-Clause, BSD-3-Clause, Apache-2.0 and PSF.

### Decision
Target Python 3.11. Use FastAPI and uvicorn, pydantic v2, SQLAlchemy 2.x and Alembic. Use the standard library for execution, hashing and comparison (`asyncio`, `shlex`, `hashlib`, `hmac`). Pin direct dependencies with `==` in `requirements.txt`, lock the full tree in `requirements.lock`, keep test and analysis tools in `requirements-dev.txt`, and write an SBOM to `08-config/SBOM.json`.

### Rationale
The frameworks are the ones SPEC §1 and §2 name. Standard-library primitives cover execution (FR-02, FR-08) and key hashing and comparison (FR-03) without adding packages to the NFR-07 licence check. `==` pins, the lock file and the SBOM make the checked dependency tree the installed one (NFR-07).

### Consequences
- Positive: `asyncio.TaskGroup` (added in 3.11) is available without a backport.
- Negative: the service is not standard-library only; every transitive dependency needs a licence check.

### Alternatives considered
- Standard library only (`http.server`, `sqlite3`, hand-written migrations): rejected, contradicts SPEC §2 and provides no PostgreSQL support.
- Flask or another WSGI framework: rejected, SPEC §2 requires ASGI and FastAPI.

## ADR-002: Layered architecture enforced by `import-linter`

### Status
Accepted

### Context
NFR-06 requires `api > service > repository > models`, independent `config` and `errors` modules, and no `sqlalchemy` import outside `repository/`.

### Decision
`app` and `__main__` are composition roots above `api`. ORM classes live in `repository/orm.py`; `models/` holds plain types and pure functions. `.importlinter` declares three contracts (layers, independence, forbidden `sqlalchemy`) with `include_external_packages = True`, `allow_indirect_imports = True` and no `ignore_imports` (§2.4). `app` holds the `Settings` it was built with and passes the values to `service.executor` and, through `api.deps`, to `service.ratelimit`; neither service module reads the environment (§2.4).

### Rationale
NFR-06 fixes the layer order and the `sqlalchemy` boundary. Declaring them as `import-linter` contracts makes a violation fail `lint-imports` instead of depending on review.

### Consequences
- Positive: ORM leakage into `service` or `api` fails `lint-imports`.
- Negative: `service` needs repository methods for every query; `allow_indirect_imports` means the forbidden contract checks direct imports only.

### Alternatives considered
- ORM classes in `models/`: rejected, it puts `sqlalchemy` outside `repository/`.
- Convention and code review only: rejected, NFR-06 requires a machine-checked contract.

## ADR-003: Synchronous SQLAlchemy sessions behind a unit of work

### Status
Accepted

### Context
FR-06 requires one session per request, commit on success, rollback on exception, and no `Session` in the business layer. Handlers are `async def`. SPEC §5.1 gives a `sqlite:///` URL, which selects a synchronous driver.

### Decision
Use the synchronous `Session` and run database work through `asyncio.to_thread`. The service layer sees a `UnitOfWork` that exposes repositories, never a `Session`. Relationships are `lazy="raise"`, so each read path declares `selectinload` or `joinedload`. The engine uses `pool_size=TASKQ_DB_POOL_SIZE` and `pool_pre_ping=True`. The auth and rate-limit step commits its own short transaction before business work.

### Rationale
A unit of work gives the commit-or-rollback boundary of FR-06 while keeping `Session` out of the service layer. The synchronous session matches the `sqlite:///` URL of SPEC §5.1, and the thread offload keeps the `async def` handlers from blocking the event loop. `lazy="raise"` enforces the explicit preloading that FR-06 and NFR-01 require.

### Consequences
- Positive: the event loop is not blocked; an undeclared lazy load fails loudly instead of causing N+1 queries.
- Negative: database concurrency is bounded by the default thread pool and the connection pool; a session must be used by one thread at a time; a request is not one atomic transaction, so a consumed token is not refunded on rollback.

### Alternatives considered
- `AsyncSession` with async drivers: rejected, it changes the URL form of SPEC §5.1 and adds driver dependencies to licence-check.
- Synchronous calls directly in `async def` handlers: rejected, they block the event loop.

## ADR-004: One relational model on SQLite and PostgreSQL, `pg8000` driver

### Status
Accepted.

### Context
SPEC §2 requires SQLite for development and test and PostgreSQL for production with one ORM model. NFR-07 excludes LGPL.

### Decision
Keep one set of ORM models and migrations for both databases. Use `pg8000` as the PostgreSQL driver.

### Rationale
One set of models and migrations is what SPEC §2 asks for, so development and production share one schema definition. `pg8000` is chosen because its own licence is inside the NFR-07 allowlist and it has a synchronous interface that fits ADR-003.

### Consequences
- Positive: `pg8000` is BSD-3-Clause.
- Negative: its `scramp` dependency is MIT-0, which NFR-07 allows since CR-02; the others are `asn1crypto` (MIT), `python-dateutil` (BSD-3-Clause) and `tzdata` (Apache-2.0). Behaviour that differs between the databases (row locking, transactional DDL) needs explicit handling; the SPEC verification steps exercise SQLite only.

### Alternatives considered
- `psycopg`: rejected, LGPL.
- `asyncpg`: rejected, it is async only and does not fit ADR-003.

## ADR-005: In-process asyncio executor with a fixed worker pool

### Status
Accepted

### Context
FR-02 returns 202 before execution. FR-08 requires `asyncio.TaskGroup`, a `TASKQ_MAX_CONCURRENT` limit, queueing without unbounded coroutine creation, graceful drain within `TASKQ_DRAIN_TIMEOUT`, and propagation of `CancelledError`.

### Decision
`service.executor` owns an `asyncio.Queue` and exactly `TASKQ_MAX_CONCURRENT` workers inside one `TaskGroup`, started and drained by the application lifespan. Each job has its own `except Exception` boundary that logs, marks the run `failed` and continues; `CancelledError` is not caught. While the database cannot be connected to, a worker waits to claim a run or to write its final status: it logs each attempt, doubles the delay up to 1 s, and stops at drain; other failures are not waited on (SAD §3.3, CR-06). Drain stops new submissions, waits for the queue and pending releases (ADR-006) up to the timeout, cancels the workers, marks running and queued tasks `interrupted`, and refuses later submissions with 503 and `type` `/errors/not-ready` (the instance is not ready to accept runs). For a refused submission, `service.runs` marks the run `interrupted` and clears the reservation (§3.3).

### Rationale
A fixed set of workers reading one queue enforces `TASKQ_MAX_CONCURRENT` and queues the excess without creating a coroutine per run (FR-08). Returning after `submit` gives the 202 of FR-02, and owning the workers in one `TaskGroup` gives a single place to drain and to propagate `CancelledError` (FR-08, NFR-03).

### Consequences
- Positive: concurrency is bounded; no broker is needed; one failing job does not end the `TaskGroup`.
- Negative: the queue is in memory and per process, so the concurrency limit applies per process and queued work is not resumed after a restart. A killed process, a shutdown while the database is away, or a status write that keeps failing leaves a task reserved until its lease runs out (ADR-014).

### Alternatives considered
- `concurrent.futures.ThreadPoolExecutor` running `subprocess`: rejected, FR-02 and FR-08 require asyncio subprocesses, `TaskGroup` and `wait_for`.
- One coroutine per run limited by a semaphore: rejected, FR-08 forbids unbounded coroutine creation.
- External queue (Celery, Redis): rejected, not in the SPEC and adds infrastructure and dependencies.

## ADR-006: Run state held in the database with conditional updates

### Status
Accepted. The rerun rule (§4.1 OI-08) needs stakeholder confirmation.

### Context
Concurrent `POST .../run` requests, deletion during a run and drain can act on the same task.

### Decision
`tasks.active_run_id` marks a queued or running run. Reservation is one conditional update (`active_run_id IS NULL`, or an expired lease, ADR-014), committed before `submit`; a failed reservation is 404 or 409. If that commit itself fails it may have been written all the same, so the caller gets 503 and the executor releases that run in the background, skipping a locked row and trying again (SAD §3.3, CR-07). A release is one `TaskGroup` task per failed commit, not per run: it starts no command, and in the worker queue it would hold back accepted runs while a server keeps a dead transaction open. Claim and finish are conditional on `active_run_id = run_id`, and a claim starts only from `pending`. The final status and the `task_results` insert share one transaction. Deletion is allowed in any state and locks the task row first; the orphaned job is skipped or its result discarded. States: `pending -> running -> done | failed | timeout | interrupted`; `pending -> interrupted` covers queued runs at drain and released reservations, `pending | running -> failed` covers the per-job error boundary; a rerun returns a finished task to `pending` (§3.3).

### Rationale
The database is the only state shared by all processes, so a conditional update on it rejects a second concurrent run (409) where an in-process lock cannot. Writing status and result in one transaction keeps the history of FR-02 consistent with the task state.

### Consequences
- Positive: at most one active run per task without in-process locks.
- Negative: adds a column not listed in SPEC §5.2 and an `interrupted` path from `pending`; a stale reservation answers 409 until its lease runs out, at most 30 s (ADR-014). A task whose reservation commit failed may end `interrupted` instead of keeping its earlier status, and answers 409 until its release succeeds or its lease runs out.

### Alternatives considered
- In-memory set of active task ids: rejected, not consistent across processes.
- Check status then update in two statements: rejected, it races.
- Startup sweep of stale reservations: not designed, it cannot tell another process's live run from a dead one.

## ADR-007: Child processes started without a shell

### Status
Accepted

### Context
FR-02 runs stored command text. NFR-02 forbids `shell=True`, `eval` and `exec`. FR-08 forbids orphan processes. A `write` key can run arbitrary host commands by design; execution is not sandboxed.

### Decision
`service.runner` uses `asyncio.create_subprocess_exec(*shlex.split(command))` with `start_new_session=True`, bounded output tails and `asyncio.wait_for(TASKQ_TASK_TIMEOUT)`. On timeout or cancellation it kills the process group and the process, awaits `process.wait()` and re-raises `CancelledError`. The child environment contains no `TASKQ_` variable. A bad command line or missing executable is recorded as `failed`.

### Rationale
Passing an argument vector to `exec` leaves no shell to interpret metacharacters (NFR-02). A separate session gives one process group to kill, and awaiting `wait()` reaps the child, which covers the no-orphan rule of FR-08 for children that stay in the group.

### Consequences
- Positive: shell metacharacters are not interpreted; children in the same group are terminated; memory use is bounded.
- Negative: no pipes or redirection; process groups are POSIX-specific; a child that starts its own session escapes the group kill. The literal grep in SPEC §8 #16 matches `create_subprocess_exec(` (§4.1 OI-04, unresolved).

### Alternatives considered
- `create_subprocess_shell`: rejected, violates NFR-02.
- Killing only the direct child: rejected, grandchildren would survive.
- Container or sandbox execution: rejected, not in the SPEC.

## ADR-008: Database transactions for atomicity, Alembic for schema change

### Status
Accepted

### Context
State is in a relational database. FR-07 requires four reversible revisions, the third moving `tasks.result_json` into `task_results` without data loss. NFR-03 requires a failed migration to stay at the previous revision.

### Decision
Multi-row changes (finish plus result insert, delete with results and tag links) run in one transaction. Migrations are Alembic revisions `v1_initial`, `v2_tags`, `v3_split_results` and `v4_leases`; `env.py` runs each in an explicit transaction, including DDL on SQLite. `result_json` holds a JSON array of all results; downgrade writes every column including `id`, and upgrade restores them unchanged (§3.4).

### Rationale
The data is relational (FR-06), so the database transaction provides atomicity without a second mechanism. Alembic provides the reversible revisions of FR-07, and running each revision in a transaction keeps a failed one at the previous revision (NFR-03).

### Consequences
- Positive: no partially written state; the v3 round trip preserves multiple results per task.
- Negative: SQLite transactional DDL needs explicit driver handling; data migration time grows with the number of results.

### Alternatives considered
- File store with temp-file plus `os.replace` atomic writes: rejected, FR-06 and FR-07 require a relational database and ORM; the database transaction provides the atomicity.
- `Base.metadata.create_all` at startup: rejected, no downgrade or data migration.
- Keeping only the latest result on downgrade: rejected, loses data.

## ADR-009: Fail-closed readiness, no circuit breaker

### Status
Accepted

### Context
FR-09 requires `/readyz` to return 503 when the database is unreachable or not at the Alembic head. NFR-03 forbids silent unlimited retries. The only remote dependency is the database.

### Decision
`/healthz` reports process liveness only. `/readyz` checks connectivity and `current revision == head` on each call and names the failed check. Stale pooled connections are handled by `pool_pre_ping`. No retry loop is added for requests or readiness, and no circuit breaker; only the executor waits for the database (ADR-005, ADR-006).

### Rationale
Checking the database and the revision on each `/readyz` call makes the answer fail closed as FR-09 requires. The database is the only remote dependency, requests are not retried, and the executor's wait is logged, paced and ended by drain, so it is not the silent unlimited retry NFR-03 forbids; a circuit breaker would add state without meeting a requirement.

### Consequences
- Positive: an unmigrated or disconnected instance can be removed from traffic by its orchestrator.
- Negative: during a database outage each request still attempts a connection and waits for the driver or pool timeout.

### Alternatives considered
- Circuit breaker around the database: rejected, no SPEC requirement, and it adds shared state and thresholds that must be tested.
- Retry with backoff: rejected, delays the failure that readiness must report.

## ADR-010: HTTP interface: versioned REST, keyset pagination, RFC 7807 errors

### Status
Accepted

### Context
FR-01, FR-02, FR-09 and FR-10 define the endpoints and error contract. NFR-01 requires a constant statement count and latency targets at 10,000 rows.

### Decision
Resources are under `/v1`; health probes are unversioned (§3.1). Bodies are pydantic v2 models. Lists use keyset pagination on `(created_at, id)` with an opaque cursor, `limit` 50 by default and at most 200. Every non-2xx response is `application/problem+json`; `api.problems` also overrides the framework's validation and HTTP exception handlers. `detail` is a fixed string per error class; exception text goes only to the redacted log. The two readiness failures (database unavailable, migration not at head) are separate error classes, so each fixed `detail` names the failed check (FR-09). The 503 `type` `/errors/not-ready` covers both an unready database (§3.5) and a run refused during drain (ADR-005); no type outside the SPEC error table is added. Because `api` and `service` may not import `sqlalchemy`, `repository` translates database exceptions into `errors` classes: `task_repo` maps the `IntegrityError` on unique `tasks.name` to 409, `session_scope` rolls back and maps connection failures (`OperationalError`, `InterfaceError`, pool `TimeoutError`) to 503, and any other database exception becomes 500 (§3.5). Checked on PostgreSQL 16 with `pg8000` 1.31.8 (CR-02): a duplicate name gives 409 and a stopped server gives 503. When the server refuses the connection (connection limit, wrong password, unknown database), `pg8000` raises `ProgrammingError`, the class it also uses for a wrong statement. Each transaction therefore takes its connection first, and any database error at that point gives 503 (CR-04). When the driver itself fails instead of the server, for example on a parameter it cannot convert, the connection is discarded: `pg8000` may already have sent part of the statement, and the next user of that connection would read the wrong replies (CR-03).

### Rationale
Keyset pagination on an indexed `(created_at, id)` keeps the statement count constant and avoids scanning skipped rows (FR-01, NFR-01). Central exception handlers are the one place that can make every non-2xx response `application/problem+json` without internal detail (FR-10).

### Consequences
- Positive: list cost does not grow with page depth; errors expose no internals.
- Negative: no jumping to an arbitrary page; fixed `detail` text gives clients less diagnostic information.

### Alternatives considered
- Offset pagination: rejected, forbidden by FR-01.
- FastAPI default error bodies: rejected, they do not meet FR-10.

## ADR-011: Hashed API keys and a single authorization dependency

### Status
Accepted

### Context
FR-03 requires `X-API-Key`, SHA-256 storage, constant-time comparison and revocation. FR-04 requires hierarchical scopes, one enforcement point and no disclosure of resource existence.

### Decision
Store only SHA-256 hashes of high-entropy random keys; print the plaintext once from `key create`. Every `/v1` route declares `Security(authorize, scopes=[...])`; a route with no declared scope is denied. The dependency authenticates, applies the rate limit, then checks scope, all before any resource lookup (§3.2).

### Rationale
SHA-256 with a constant-time comparison is what FR-03 specifies, and it is adequate because the keys are random and high-entropy. One `Security` dependency is the single enforcement point of FR-04, and checking scope before any lookup prevents disclosure of resource existence.

### Consequences
- Positive: a database leak exposes no usable key; 403 bodies are identical for known and unknown ids.
- Negative: a lost key cannot be recovered; each request costs a key lookup and a bucket write.

### Alternatives considered
- Slow password hashing (bcrypt, argon2): rejected, FR-03 specifies SHA-256 and the keys are high-entropy.
- Per-handler or middleware path-matching checks: rejected, FR-04 requires one dependency and a test that every route uses it.
- JWT or OAuth2: rejected, not in the SPEC.

## ADR-012: Database-backed token bucket

### Status
Accepted

### Context
FR-05 requires a per-key token bucket with state in the database, consistent across workers, updated in one transaction under a row lock.

### Decision
`rate_repo` creates the bucket row on demand. The first statement of the bucket transaction is an upsert keyed on `key_id`, which must therefore be the primary key or unique in `v1_initial`: `INSERT` with a full bucket (`TASKQ_RATE_BURST`) `ON CONFLICT (key_id) DO UPDATE SET key_id = excluded.key_id`. It inserts a missing row or writes to the existing one, taking the row lock on PostgreSQL and the write lock on SQLite (which ignores `FOR UPDATE`). The transaction then reads and updates the token count. Key creation does not touch `rate_buckets`, so the `service.auth` dependencies (§2.2) are unchanged. A rejection increments `rate_buckets.rejected_count`, commits and returns 429 with `Retry-After`.

### Rationale
The database is the shared store that keeps the limit consistent across workers, and writing before reading serializes consumers of one key on both databases, which is the single locked transaction of FR-05. The upsert creates a missing bucket in the same statement that locks it, so a key's first concurrent requests are serialized as well.

### Consequences
- Positive: the limit holds across processes; rejections are countable for `/v1/metrics`.
- Negative: a database write per authenticated request; SQLite serializes all writers; `rate_repo` needs the dialect-specific `insert` of SQLite and PostgreSQL; `rejected_count` is a column not listed in SPEC §5.2.

### Alternatives considered
- In-memory bucket: rejected, not consistent across workers.
- Redis: rejected, not in the SPEC.
- `SELECT ... FOR UPDATE` alone: rejected, gives no lock on SQLite.
- Insert the bucket row at key creation: rejected, it couples `service.auth` to `rate_repo`, and a key created by any other path would have no row to lock.
- Plain `UPDATE` as the first write: rejected, on PostgreSQL an update of a missing row locks nothing.

## ADR-013: Redaction and correlation id at every output boundary

### Status
Accepted

### Context
NFR-04 requires whole-line redaction of secrets before persistence or output, and no database URL in logs, errors or metrics. FR-10 requires a correlation id in the response header, body and logs.

### Decision
One pure function, `models.redaction.redact`, replaces a matching line with `[REDACTED]` and is applied to output tails, log records and error bodies. The pattern also covers driver-qualified URLs, `postgres(ql)?\+\w+://`. When `service.runner` truncates a stream to its bounded tail and the cut falls inside a line, it drops that leading partial line before redaction; if the tail holds no complete line start, the stored tail is `[REDACTED]`. A pure ASGI middleware sets the correlation id in a context variable; the 500 handler sets the header itself. CORS denies all origins unless listed in `TASKQ_CORS_ORIGINS`.

### Rationale
A single pure function gives output tails, logs and error bodies the same whole-line rule before anything is persisted or sent (NFR-04). The context variable makes one correlation id available to the response header, body and log records (FR-10).

### Consequences
- Positive: one rule to test; requests can be traced across response and logs.
- Negative: pattern matching misses secrets in other formats; a truncated tail loses its leading partial line, and output that is one over-long line is not kept at all.

### Alternatives considered
- Masking only the matched substring: rejected, NFR-04 requires the whole line.
- Redaction only in the log formatter: rejected, persisted output and error bodies would be uncovered.
- Redacting every line before truncating: rejected, a line without a newline would have to be buffered without bound.

## ADR-014: Expiring reservations and a command watchdog per server

### Status
Accepted (owner decision on OI-10, 2026-12-29, CR-09).

### Context
`tasks.active_run_id` said which run held a task, not whether its server was still alive, so a killed server left the task answering 409 for good. Its command also kept running, with nobody to apply the timeout. Freeing the reservation alone would let the same command run twice.

### Decision
A reservation carries a lease: `tasks.lease_until`, 30 s ahead on the database clock, renewed every 10 s by the owning server over a connection of its own. Renewal is set-based, in batches of 1000 with running commands first, skips a locked row, bounds each socket wait to 5 s and retries after 1 s. Each server starts one watchdog process that kills a command's process group 25 s after the last renewal, or as soon as the server's end of its pipe closes. Deleting a task does not stop its command. An expired reservation can be replaced by a new run. The times are fixed, not configurable. Migration `v4_leases` adds the column and marks existing reservations expired; every server is stopped for that upgrade.

### Rationale
The database is the only state shared by all servers (ADR-006), so expiry is judged by its clock. The command must be gone before the lease ends, and a server that is dead or paused cannot do that itself, so a second process holds the deadline. The command is still spawned as FR-02 words it; only its process group is reported to the watchdog.

### Consequences
- Positive: a task held by a dead server can be run again within 30 s without deleting it; its command is stopped first.
- Negative: commands without a successful renewal for 25 s are stopped and end `interrupted`; a database outage longer than 25 s always does that, one shorter than about 9 s never (14 s when connections fail at once). The application's own connections keep no network time limit. Each server process has one more child process and one more database connection. A command that leaves its process group, or a suspended host, is outside the watchdog's reach; while no watchdog can be started, commands run unguarded; a group id freed and reused before the runner forgets it could be killed by mistake (accepted, SAD §6).

### Alternatives considered
- Startup sweep of reservations: rejected, it frees runs other servers are still executing.
- A manual release command: rejected, it rests on the operator knowing that no server still runs the task.
- Lease without a watchdog: rejected, a dead or paused server's command keeps running beside its replacement.
- A wrapper process around every command: rejected, the argv would no longer be the one FR-02 requires.
