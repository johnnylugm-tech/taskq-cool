# Software Architecture Document (SAD) — `taskq-api`

Sources: `SPEC.md` v1.0.0, `01-requirements/SRS.md`. `SPEC.md` has no §6; the module tree in §2 is derived from SPEC §1, §4 NFR-06, §5.3, §8 and §10.

## 1. Architecture Overview

`taskq-api` is one ASGI service (FastAPI, Python 3.11) over a relational database (SQLite for development and test, PostgreSQL for production). It is started with `uvicorn taskq_api.app:app` and administered with `python -m taskq_api`.

Layering is `api > service > repository > models`: a layer imports only layers below it. `config` and `errors` sit outside the stack, import nothing from the package, and do not import each other. `app.py` and `__main__.py` are composition roots above `api`.

```mermaid
flowchart TD
  entry["app / __main__"] --> api --> service --> repository --> models
  repository --> db[(SQLite / PostgreSQL)]
  service --> proc["child processes"]
```

Arrows show the direction of the main call path. A layer may also skip downward (for example `api` to `models`), never upward.

### 1.1 System Verification Target

**Makefile target**: `verify-system`

**Exercises**: all four high-risk modules (`taskq_api.service.runner`, `taskq_api.service.auth`, `taskq_api.repository.session`, `migrations.versions.v3_split_results`).

Steps, each able to fail the target:

1. `alembic upgrade head`
2. `pytest 03-development/tests`
3. Start `uvicorn taskq_api.app:app`; request `/healthz` and `/readyz`; create a key with `python -m taskq_api key create`; create and run one task over HTTP.
4. `alembic downgrade base`, then `alembic upgrade head`
5. Print `verify-system: PASS`

The target sets `TASKQ_DB_URL` to a temporary SQLite file, so step 4 never touches real data.

## 2. Module Design

### 2.1 Directory Structure

```
03-development/src/
├── taskq_api/
│   ├── __init__.py
│   ├── __main__.py          # CLI: migrate / seed / healthcheck / key create
│   ├── app.py               # app factory, lifespan, `app`
│   ├── config.py            # 12 TASKQ_* variables
│   ├── errors.py            # domain exceptions + problem metadata
│   ├── logging_setup.py     # json/text formatter, redaction, correlation id
│   ├── api/
│   │   ├── __init__.py
│   │   ├── deps.py          # authorize dependency, unit-of-work provider
│   │   ├── middleware.py    # correlation id, CORS
│   │   ├── problems.py      # exception handlers -> problem+json
│   │   ├── schemas.py       # pydantic v2 request/response models
│   │   ├── tasks.py         # task CRUD routes
│   │   ├── runs.py          # run / runs routes
│   │   ├── health.py        # /healthz, /readyz
│   │   └── metrics.py       # /v1/metrics
│   ├── service/
│   │   ├── __init__.py
│   │   ├── tasks.py
│   │   ├── runs.py
│   │   ├── executor.py      # TaskGroup workers, queue, drain
│   │   ├── job_writes.py    # claim and final status, waiting out an outage
│   │   ├── lease.py         # renewal of reservations
│   │   ├── fence.py         # command deadlines, the watchdog process
│   │   ├── watchdog.py      # separate process that kills command groups
│   │   ├── runner.py        # subprocess spawn, timeout, kill
│   │   ├── auth.py
│   │   ├── ratelimit.py
│   │   ├── health.py
│   │   └── metrics.py
│   ├── repository/
│   │   ├── __init__.py
│   │   ├── session.py       # engine, pool, unit of work
│   │   ├── orm.py           # SQLAlchemy declarative classes
│   │   ├── task_repo.py
│   │   ├── result_repo.py
│   │   ├── key_repo.py
│   │   ├── lease_repo.py    # renewal of reservations, database clock
│   │   ├── rate_repo.py
│   │   └── schema_state.py  # DB ping, alembic current/head/upgrade
│   └── models/
│       ├── __init__.py
│       ├── domain.py        # dataclasses, TaskStatus, Scope
│       ├── validation.py    # pure input rules
│       └── redaction.py     # pure line redaction
└── migrations/
    ├── env.py
    ├── script.py.mako
    └── versions/
        ├── v1_initial.py
        ├── v2_tags.py
        ├── v3_split_results.py
        └── v4_leases.py
```

No directory exceeds 15 files. Project-root files: `alembic.ini` (`script_location = 03-development/src/migrations`), `.importlinter`, `requirements.txt`, `requirements.lock`, `requirements-dev.txt`, `.env.example`, `Makefile`. Tests: `03-development/tests` (SQLite) and `03-development/tests_postgres` (needs a PostgreSQL server in `TASKQ_TEST_PG_URL` and fails without one; run by `.github/workflows/postgres.yml` on each push to `main`).

### 2.2 Modules

Module names are dotted paths relative to `03-development/src/`.

| Module | Responsibility | Interface | Depends on |
|--------|----------------|-----------|------------|
| `taskq_api.app` | Wire routers, middleware, handlers; own executor lifespan | `create_app()`, `app` | api, service, repository, config, logging_setup |
| `taskq_api.__main__` | Management CLI | `main(argv)` | service, repository, config, logging_setup |
| `taskq_api.config` | Read environment | `Settings`, `load_settings()` | none |
| `taskq_api.errors` | `ProblemError` subclasses (status, type, title, safe detail) | exception classes | none |
| `taskq_api.logging_setup` | Log format, redaction filter, correlation id | `configure(level, fmt)` | models.redaction |
| `taskq_api.api.deps` | The only authn/authz/rate-limit gate; unit of work per request | `authorize`, `get_uow` | service.auth, service.ratelimit, repository.session, models, config, errors |
| `taskq_api.api.middleware` | `X-Correlation-Id`; CORS deny by default | pure ASGI middleware | config, logging_setup (correlation id context variable) |
| `taskq_api.api.problems` | Map all errors to RFC 7807 | `register_handlers(app)` | errors, logging_setup, models.redaction |
| `taskq_api.api.schemas` | `TaskCreate`, `TaskOut`, `TaskPage`, `RunAccepted`, `RunOut`, `MetricsOut`; `TaskId`, a path id where NUL gives 404 | pydantic models | models, errors |
| `taskq_api.api.tasks` | CRUD routes, each at most 40 lines | `router` | deps, schemas, service.tasks |
| `taskq_api.api.runs` | `POST .../run`, `GET .../runs` | `router` | deps, schemas, service.runs |
| `taskq_api.api.health` | `/healthz`, `/readyz` | `router` | service.health |
| `taskq_api.api.metrics` | `/v1/metrics` | `router` | deps, schemas, service.metrics |
| `taskq_api.service.tasks` | Create, get, list, delete; cursor encode/decode | `create_task`, `get_task`, `list_tasks`, `delete_task` | repository, models, errors |
| `taskq_api.service.runs` | Accept a run, list history | `run_task`, `list_runs` | service.executor, repository, models, errors |
| `taskq_api.service.executor` | Bounded workers, state transitions, drain | `submit`, `release`, `start`, `drain` | service.runner, service.job_writes, service.lease, repository, models, errors |
| `taskq_api.service.runner` | Spawn, capture tails, timeout, kill | `run_command(command, timeout, fence)` | service.fence, models |
| `taskq_api.service.job_writes` | Claim and final status writes of one job, with the database-outage waits | `JobWrites`, base of `Executor` | repository, models, errors |
| `taskq_api.service.lease` | Renew held reservations and move each command's deadline | `Leases` | service.fence, repository, models |
| `taskq_api.service.fence` | Each command's deadline; start, feed and replace the watchdog process | `Fence`, `Watchdog` | none |
| `taskq_api.service.watchdog` | Program of its own: kill command groups past their deadline or when its pipe closes | `main(stream)` | none |
| `taskq_api.service.auth` | Hash, verify, scope order, key creation | `authenticate`, `require_scope`, `create_key` | repository.key_repo, models, errors |
| `taskq_api.service.ratelimit` | Token-bucket arithmetic | `consume_token` | repository.rate_repo, errors |
| `taskq_api.service.health` | Readiness decision | `readiness` | repository.schema_state, errors |
| `taskq_api.service.metrics` | Counts, latency quantiles, rejections | `collect_metrics` | repository, models |
| `taskq_api.repository.session` | Engine, pool, transaction boundary | `session_scope`, `UnitOfWork` | orm, repos, config, errors |
| `taskq_api.repository.orm` | Table mappings | declarative classes | models |
| `taskq_api.repository.task_repo` | Task queries, keyset pagination, atomic run reserve/claim/finish/release | class | repository.lease_repo, orm, models, errors |
| `taskq_api.repository.lease_repo` | Renew held reservations in one statement, never waiting for a locked row; the database clock | `LeaseRepository`, `database_now` | orm, models |
| `taskq_api.repository.result_repo` | Result insert, history, durations | class | orm, models |
| `taskq_api.repository.key_repo` | Key lookup and insert | class | orm, models |
| `taskq_api.repository.rate_repo` | Bucket row creation on demand, locked read/update | class | orm, models |
| `taskq_api.repository.schema_state` | Connectivity and revision checks | `ping`, `current_revision`, `head_revision`, `upgrade_head` | config |
| `taskq_api.models.domain` | Plain data types | dataclasses, enums | none |
| `taskq_api.models.validation` | Non-empty, length at most 1000, no NUL and nothing UTF-8 cannot encode, forbidden characters in `command` (§4.1 OI-01) | pure functions | none |
| `taskq_api.models.redaction` | NFR-04 pattern plus `postgres(ql)?\+\w+://` URLs, whole line to `[REDACTED]` | `redact(text)` | none |
| `migrations.versions.v1_initial` | `tasks` (incl. `result_json`, `active_run_id`), `api_keys`, `rate_buckets` | `upgrade`, `downgrade` | alembic, sqlalchemy |
| `migrations.versions.v2_tags` | `tags`, `task_tags`, unique `tasks.name` | `upgrade`, `downgrade` | alembic, sqlalchemy |
| `migrations.versions.v3_split_results` | Move `result_json` to `task_results` and back | `upgrade`, `downgrade` | alembic, sqlalchemy |
| `migrations.versions.v4_leases` | `tasks.lease_until`; existing reservations marked expired | `upgrade`, `downgrade` | alembic, sqlalchemy |

### 2.3 FR to Module Traceability

| FR | Modules |
|----|---------|
| FR-01 | `taskq_api.api.tasks`, `taskq_api.api.schemas`, `taskq_api.service.tasks`, `taskq_api.repository.task_repo`, `taskq_api.models.validation` |
| FR-02 | `taskq_api.api.runs`, `taskq_api.service.runs`, `taskq_api.service.executor`, `taskq_api.service.job_writes`, `taskq_api.service.lease`, `taskq_api.repository.lease_repo`, `taskq_api.service.fence`, `taskq_api.service.runner`, `taskq_api.repository.task_repo`, `taskq_api.repository.result_repo` |
| FR-03 | `taskq_api.service.auth`, `taskq_api.api.deps`, `taskq_api.repository.key_repo`, `taskq_api.__main__` |
| FR-04 | `taskq_api.api.deps`, `taskq_api.service.auth` |
| FR-05 | `taskq_api.service.ratelimit`, `taskq_api.repository.rate_repo`, `taskq_api.api.deps` |
| FR-06 | `taskq_api.repository.session`, `taskq_api.repository.orm` |
| FR-07 | `migrations.versions.v1_initial`, `migrations.versions.v2_tags`, `migrations.versions.v3_split_results`, `migrations.versions.v4_leases` |
| FR-08 | `taskq_api.service.executor`, `taskq_api.service.job_writes`, `taskq_api.service.lease`, `taskq_api.repository.lease_repo`, `taskq_api.service.fence`, `taskq_api.service.watchdog`, `taskq_api.service.runner`, `taskq_api.app` |
| FR-09 | `taskq_api.api.health`, `taskq_api.api.metrics`, `taskq_api.service.health`, `taskq_api.service.metrics`, `taskq_api.repository.schema_state` |
| FR-10 | `taskq_api.api.problems`, `taskq_api.errors`, `taskq_api.api.middleware` |

### 2.4 Logical Constraints and Design Decisions

- **ORM placement.** Declarative classes live in `repository/orm.py`; `models/` holds plain types. This keeps `sqlalchemy` inside `repository/` as NFR-06 words it (resolves SRS OI-06).
- **`.importlinter`.** Contracts: (1) layers `api > service > repository > models`; (2) independence of `config` and `errors`; (3) forbidden `sqlalchemy` for `app`, `__main__`, `config`, `errors`, `logging_setup`, `api`, `service`, `models`, with `include_external_packages = True` and `allow_indirect_imports = True` (without the latter, `service -> repository -> sqlalchemy` is reported). No `ignore_imports`. `migrations` is outside the `taskq_api` package.
- **Sessions.** One `Session` per request. The service layer sees a `UnitOfWork` exposing repositories and never a `Session`. The auth and rate-limit step commits its own short transaction before business work, so the bucket lock is not held for the whole request and a later rollback does not refund the token. SQLite runs in write-ahead logging mode, where that commit skips the disk sync (only an occasional WAL checkpoint waits for it), so a stalled disk does not delay every request (NFR-01); a power loss may drop the last token spends and rejection counts. Every other transaction syncs before the reply.
- **Blocking I/O.** Handlers are `async def`; synchronous database work runs in a worker thread (`asyncio.to_thread`), so the event loop is not blocked. A session is used by one thread at a time.
- **Relationships.** ORM relationships are `lazy="raise"`; a path that reads one declares `selectinload`/`joinedload`.
- **Settings injection.** `app` holds the `Settings` it was built with and passes the values on: task timeout, concurrency limit and drain timeout to `service.executor`, and burst and rate, through `api.deps`, to `service.ratelimit`. Neither service module reads the environment.
- **No cycles.** Within `service`, `runs -> executor -> runner -> fence` is one way (`executor -> lease -> fence` as well). Within `repository`, `session -> repos -> orm` is one way.

## 3. Interfaces and Data Flows

### 3.1 HTTP Interface

| Method and path | Scope | Success |
|-----------------|-------|---------|
| `POST /v1/tasks` | write | 201 |
| `GET /v1/tasks/{id}` | read | 200 |
| `GET /v1/tasks?status=&limit=&cursor=` | read | 200; `limit` default 50, max 200 |
| `DELETE /v1/tasks/{id}` | admin | 204 (derived, OI-08) |
| `POST /v1/tasks/{id}/run` | write | 202 with `run_id` |
| `GET /v1/tasks/{id}/runs` | read | 200, newest first |
| `GET /v1/metrics` | admin | 200 |
| `GET /healthz` | none | 200 `{"status":"ok"}` |
| `GET /readyz` | none | 200 or 503 |

### 3.2 Authenticated Request

```mermaid
sequenceDiagram
  participant C as Client
  participant M as api.middleware
  participant D as api.deps.authorize
  participant H as api route handler
  participant S as service
  participant R as repository
  C->>M: request + X-API-Key
  M->>D: correlation id set
  D->>S: auth.authenticate
  S->>R: key_repo lookup by hash
  D->>S: ratelimit.consume_token
  S->>R: rate_repo locked update (commit)
  D->>S: auth.require_scope
  D-->>M: 401 / 429 / 403 before any resource lookup
  D->>H: authorized
  H->>S: call service
  S->>R: queries via UnitOfWork
  R-->>S: rows
  S-->>H: result
  Note over D,R: get_uow commits on success, rolls back on exception
  H-->>C: response
```

- Each `/v1` route declares `Security(authorize, scopes=[...])`: one callable for every route. A route with no declared scope is denied.
- The bucket transaction's first statement is an upsert on `rate_buckets.key_id` (primary key or unique in v1): it inserts a full bucket if the row is missing, otherwise writes to the existing row. That takes the row lock on PostgreSQL and the write lock on SQLite (which ignores `FOR UPDATE`), before the token count is read. Key creation does not touch `rate_buckets`.
- A rejected request increments `rate_buckets.rejected_count` and commits, then returns 429 with `Retry-After`.

### 3.3 Task Execution

```mermaid
sequenceDiagram
  participant A as api.runs
  participant S as service.runs
  participant E as service.executor
  participant R as service.runner
  participant DB as repository
  A->>S: run_task(id)
  S->>DB: reserve: status -> pending, active_run_id = run_id (commit; 404 / 409)
  S->>E: submit(task_id, run_id)
  A-->>A: 202 {run_id}
  E->>DB: claim: pending -> running where active_run_id = run_id
  E->>R: run_command
  R-->>E: exit code, tails, duration
  E->>DB: status, clear active_run_id, insert task_results (id = run_id), one transaction
  Note over E,DB: every 10 s the lease of each held run is renewed
```

- **Reserve before 202.** `tasks.active_run_id` (nullable, added column) marks a queued or running run. The reservation is one conditional update, `WHERE id = :id AND (active_run_id IS NULL OR lease_until < now)`; if no row changes, the answer is 404 (unknown task) or 409 (run already active). It commits before `submit`, so a second `POST .../run` on a queued task gets 409. When that commit itself fails, it may have been written all the same, so the caller gets 503, the run is not queued, and the executor releases the possible reservation in the background: it marks the run `interrupted` if `active_run_id` is still this run (CR-07). The release locks the row first, because the commit may still be on its way, but skips a locked row, since a server can keep the transaction of a dead connection open for long. It tries again on any not-ready error, after a delay that doubles up to 1 s, and logs each failed attempt; any other exception is logged and ends it (OI-10). A release is one task in the `TaskGroup`; it starts no command and uses no worker, so accepted runs are not held back. There is one per reservation whose commit failed, not one per run, so FR-08's queueing of runs is unchanged.
- **Claim and finish** are conditional on `active_run_id = run_id`. A claim starts only from `pending`. If the claim changes no row, the job is skipped; if the finishing update changes no row, the result is discarded.
- **Lease (CR-09).** `tasks.lease_until` is when the reservation stops holding, in epoch seconds of the database clock (`clock_timestamp()` on PostgreSQL), so servers need not share one. Reserve and claim set it 30 s ahead; `service.lease` renews every queued and running run each 10 s over a connection of its own, so a busy pool does not delay it; finish and release clear it. Renewal is one statement for up to 1000 runs, each batch its own transaction, runs with a command first, and the 10 s count from the start of a round; so a long queue neither delays a running command's renewal nor keeps rows locked. It never waits for a row: one that is locked is skipped (`FOR UPDATE SKIP LOCKED`) and the others are renewed. On PostgreSQL each wait on that connection's socket is bounded to 5 s, after which it is replaced. A renewal that failed or skipped a row is tried again after 1 s. The application's own pool has no such network bound. A reservation whose lease ran out no longer refuses `POST .../run`: the new run replaces it, and the old run can then neither claim nor finish. Nothing sweeps expired leases, so an abandoned task keeps its status until it is run again. The times are fixed: SPEC §8 #26 fixes the set of variables.
- **Command watchdog (CR-09).** Each server process starts one `service.watchdog` process in its own session. `runner` still spawns the command itself and then has the watchdog watch its process group. The deadline is 25 s after the claim or the last successful renewal, on the host's monotonic clock; a run whose task another run took over gets a deadline already past. A dead watchdog is replaced at the next renewal or command, and told every command still running. The watchdog kills a group at its deadline, and every watched group when its pipe closes, which the kernel does when the server dies however it dies. A command stopped this way ends `interrupted` if the run still holds its task. The last renewal may be up to 10 s old when a database outage starts: an outage shorter than about 9 s stops nothing (about 14 s when connections fail at once rather than go silent), one longer than 25 s stops every running command. CR-06's waits still apply to a command that has ended. Limits: a command that leaves its process group escapes, as it escapes the timeout; while the whole host is suspended its monotonic clock stands still.
- **Delete during a run.** `DELETE` is allowed in any state. Its transaction locks the task row first, then removes results, tag links and the task. A queued job is then skipped at claim; a running command ends normally or by timeout and its result is discarded; renewal treats the deleted task as still covered, since no other server can take it.
- **Per-job error boundary.** A worker catches `Exception` around each job, logs it (redacted) with `task_id` and `run_id`, tries in a new unit of work to set `failed` and clear `active_run_id`, and takes the next job. While the database cannot be connected to, the claim and the final status write are not given up: the worker logs each attempt and tries again after a delay that doubles up to 1 s, until the database returns or drain cancels it (CR-06). A final write that fails with any other not-ready error (a lock, a lost connection, a pool checkout timeout) is tried 5 times; after that, or at once on any other exception, `failed` is written the same way; if that fails too, it is logged and the reservation stays until its lease runs out (OI-10). A claim that fails with any other error is not retried, because after a lost connection it may have been written; the run ends `failed`. `CancelledError` is not caught and propagates to the `TaskGroup`.

- `executor` owns an `asyncio.Queue` and exactly `TASKQ_MAX_CONCURRENT` workers inside one `asyncio.TaskGroup`. Excess runs wait in the queue; no coroutine is created per run.
- `runner` uses `asyncio.create_subprocess_exec(*shlex.split(command))` with `start_new_session=True`, keeps only bounded output tails, and applies `asyncio.wait_for`. On timeout or cancellation it kills the process group and the process, then awaits `process.wait()`. `CancelledError` is re-raised.
- When truncation to the tail cuts inside a line, `runner` drops that leading partial line before redaction; a tail with no complete line start is stored as `[REDACTED]` (ADR-013).
- A failure that ends one command (bad quoting, missing executable) is recorded as `failed`, so it does not end the `TaskGroup`.
- Drain: stop accepting runs, wait for the queue and pending releases up to `TASKQ_DRAIN_TIMEOUT`, then cancel the workers. Running and still-queued tasks are marked `interrupted` and their `active_run_id` is cleared, unless the database is still away (OI-10). An accepted run is ended by a plain conditional update, which waits for the row if its claim still holds it. A pending release gets one last attempt. A `submit` or `release` after drain has started is refused; `service.runs` then ends that run itself, in one attempt, and returns 503. Leases are renewed while drain waits; the watchdog's pipe closes last (CR-09).

State machine: `pending -> running -> done | failed | timeout | interrupted`. A rerun is `done | failed | timeout | interrupted -> pending`, made by the reservation. `pending -> interrupted` covers queued runs at drain (OI-07) and released reservations (CR-07), and `pending | running -> failed` covers the per-job error boundary.

### 3.4 Data and Migrations

- Pagination is keyset on `(created_at, id)` with an opaque cursor; no `OFFSET`.
- Indexes: `tasks(created_at, id)`, `tasks(status, created_at, id)` and unique `api_keys(key_hash)` in v1; unique `tasks(name)` in v2, on PostgreSQL over the SHA-256 of the name, because an index entry there holds at most 2704 bytes and a valid name takes up to 4000 (CR-05); `task_results(task_id, finished_at)` in v3.
- v4 adds `tasks.lease_until` and marks existing reservations expired (0). Every server must be stopped before upgrading: an older one does not renew, so its run could be started a second time.
- A task can have several results, so `result_json` holds a JSON array. v3 downgrade writes every result, including `id` and all columns, back into it; v3 upgrade restores them unchanged.
- Delete removes results, tag links and the task in one transaction (lock order in §3.3).
- `env.py` runs each migration in an explicit transaction, including DDL on SQLite, so a failed step stays at the previous revision.

### 3.5 Error Handling

| Condition | Status | `type` |
|-----------|--------|--------|
| Validation | 422 | `/errors/validation` |
| Missing, invalid or revoked key | 401 | `/errors/unauthenticated` |
| Insufficient scope | 403 | `/errors/forbidden` |
| Unknown task or route | 404 | `/errors/not-found` |
| Duplicate name, or run already active | 409 | `/errors/conflict` |
| Rate limited | 429 | `/errors/rate-limited` |
| Database unavailable or not at head, or run refused during drain | 503 | `/errors/not-ready` |
| Anything else | 500 | `/errors/internal` |

`repository` translates database exceptions into `errors` classes, because `api` and `service` may not import `sqlalchemy`. `task_repo` turns an `IntegrityError` on unique `tasks.name`, raised when it flushes the insert, into the conflict error (409). `session_scope` rolls back and turns connection failures (`OperationalError`, `InterfaceError`, pool `TimeoutError`) into the not-ready error (503). Any other database exception propagates unchanged and becomes 500. Checked on PostgreSQL 16 with pg8000 1.31.8 (CR-02): a duplicate name gives 409 and a stopped server gives 503. When the server refuses the connection (connection limit, wrong password, unknown database), pg8000 raises `ProgrammingError`, the class it also uses for a wrong statement. Each transaction therefore takes its connection first, and any database error at that point gives 503 (CR-04), as `DatabaseUnavailableError`, the not-ready subclass the executor waits on (CR-06). When the driver itself fails instead of the server, for example on a parameter it cannot convert, the connection is discarded: pg8000 may already have sent part of the statement, and the next user of that connection would read the wrong replies (CR-03).

`api.problems` also overrides the framework's default validation and HTTP exception handlers. `detail` is a fixed safe string per error class; exception text goes only to the redacted log. The 500 handler runs outside user middleware, so it sets `X-Correlation-Id` itself. `CancelledError` is never converted to a response.

### 3.6 Technology Choices

| Technology | Rationale |
|------------|-----------|
| FastAPI + uvicorn | Required by SPEC §2 |
| pydantic v2 | Required request/response validation |
| SQLAlchemy 2.x, synchronous `Session` | SPEC §2; matches the `sqlite:///` URL form; see §2.4 for thread offload |
| Alembic | FR-07 |
| pg8000 (PostgreSQL driver) | BSD-3-Clause, inside the NFR-07 allowlist, whereas psycopg is LGPL. Its transitive dependencies are MIT-0, MIT, BSD-3-Clause and Apache-2.0 |

## 4. NFR Handling

| NFR | Design response | Verification |
|-----|-----------------|--------------|
| NFR-01 performance | Keyset pagination, indexes in §3.4, constant statement count, pooled connections. Targets: p95 < 30ms get, < 80ms list at 10,000 rows. Each request also costs a key lookup and a bucket write. | `pytest-benchmark` over ASGI transport (with a high `TASKQ_RATE_BURST`); SQLAlchemy event-listener count |
| NFR-02 security | §6; no `shell=True`/`eval`/`exec`; ORM or bound parameters only; CORS deny by default | bandit 0 HIGH/MEDIUM, grep tests, integration tests |
| NFR-03 error handling | `session_scope` commit/rollback; no bare or swallowing handlers; `CancelledError` re-raised; transactional migrations; readiness fails without retry loops; the executor's wait for the database is logged and ends at drain | AST check plus dedicated tests |
| NFR-04 redaction | `models.redaction` applied to output tails before persistence, to log records and to error bodies; database URL never logged or returned; the AC-N4.1 pattern is extended to `+driver` URLs such as `postgresql+pg8000://`; key plaintext printed once | unit and integration tests, including a `+driver` URL with a password |
| NFR-05 documentation | Docstring with `[FR-XX]`/`[NFR-XX]` on every public symbol; `summary` and `description` on every route | docstring check, `/openapi.json` test |
| NFR-06 layering | §1 layers, §2.4 contracts | `lint-imports` exit 0; test that a `sqlalchemy` import in `service` is rejected |
| NFR-07 licences | `==` pins, `requirements.lock`, SBOM at `08-config/SBOM.json` | `pip-licenses --format=json --with-system` over the full tree |
| NFR-08 mutation | `service/` and `repository/` scope, reason recorded in `.methodology/harness_config.json` | mutmut score >= 70 |
| NFR-09 verification | Real SQLite files for migrations, and a real PostgreSQL 16 server in a separate CI job; no skip/xfail/deselect | skipped = 0, zero-assert = 0, line coverage 100% |
| NFR-10 integration | `tests/integration/` drives the app with `httpx.ASGITransport`; app factory takes `Settings` | integration line coverage >= 80% |
| NFR-11 readability | One responsibility per module, files <= 400 lines, CC <= 10, handlers <= 40 lines | radon and size checks, MI >= 80 |
| NFR-12 system verification | §1.1 | `make verify-system` exit 0 and `verify-system: PASS` |

Cost: SPEC states no cost requirement.

### 4.1 Open Items

| Item | Status |
|------|--------|
| OI-01 forbidden character set | Resolved (SRS §7, `FR-01-deferred`): `;` `\|` `&` `$` `>` `<` and the backtick. A `command` containing any of them returns 422. One constant in `models.validation`. |
| OI-02 `rate_buckets` revision | Design follows SPEC §5.2: created in v1. `rejected_count` is an added column. |
| OI-03 duplicate name | 409, as in SRS AC-1.7. |
| OI-04 literal grep `exec(` | Unresolved. It matches the FR-02 mandated `create_subprocess_exec(`, so SPEC §8 #16 cannot return 0 hits as written. Proposed reading: builtin `exec(` only. Needs stakeholder decision. |
| OI-05 latency quantiles | Derived: p50, p95, p99. |
| OI-08 rerun behaviour | Derived from run history: a finished task may run again; an active one (queued or running) returns 409. Needs confirmation. |
| OI-09 CLI subcommands | `migrate` upgrades to head; `healthcheck` runs the readiness check and exits non-zero on failure. `seed` behaviour is undefined by SPEC. |
| OI-10 stale reservation | Resolved by the owner on 2026-12-29 (CR-09): a reservation expires unless its server renews it (§3.3), and the watchdog stops commands their server no longer covers. This covers a killed process, a shutdown before the database returns, final writes that keep failing and an unsuccessful release: each leaves a lease nobody renews. Until the lease runs out, at most 30 s, the task answers 409. Queued work is still not resumed after a restart. |

## 5. SAB Block (machine-readable)

Derived from §2 and §6.

<!-- SAB:START -->
```yaml
sab:
  version: "1.0"
  created_at: "2026-12-25"
  phase: 2
  project: "taskq-api"
  layers:
    - name: entry
      modules: ["taskq_api.app", "taskq_api.__main__"]
      allowed_dependencies: ["api", "service", "repository", "config", "errors", "logging"]
    - name: api
      modules: ["taskq_api.api.deps", "taskq_api.api.middleware", "taskq_api.api.problems", "taskq_api.api.schemas", "taskq_api.api.tasks", "taskq_api.api.runs", "taskq_api.api.health", "taskq_api.api.metrics"]
      allowed_dependencies: ["service", "repository", "models", "config", "errors", "logging"]
    - name: service
      modules: ["taskq_api.service.tasks", "taskq_api.service.runs", "taskq_api.service.executor", "taskq_api.service.job_writes", "taskq_api.service.lease", "taskq_api.repository.lease_repo", "taskq_api.service.fence", "taskq_api.service.watchdog", "taskq_api.service.runner", "taskq_api.service.auth", "taskq_api.service.ratelimit", "taskq_api.service.health", "taskq_api.service.metrics"]
      allowed_dependencies: ["repository", "models", "config", "errors"]
    - name: repository
      modules: ["taskq_api.repository.session", "taskq_api.repository.orm", "taskq_api.repository.task_repo", "taskq_api.repository.result_repo", "taskq_api.repository.key_repo", "taskq_api.repository.rate_repo", "taskq_api.repository.schema_state", "taskq_api.repository.lease_repo"]
      allowed_dependencies: ["models", "config", "errors"]
    - name: models
      modules: ["taskq_api.models.domain", "taskq_api.models.validation", "taskq_api.models.redaction"]
      allowed_dependencies: []
    - name: config
      modules: ["taskq_api.config"]
      allowed_dependencies: []
    - name: errors
      modules: ["taskq_api.errors"]
      allowed_dependencies: []
    - name: logging
      modules: ["taskq_api.logging_setup"]
      allowed_dependencies: ["models"]
    - name: migrations
      modules: ["migrations.versions.v1_initial", "migrations.versions.v2_tags", "migrations.versions.v3_split_results", "migrations.versions.v4_leases"]
      allowed_dependencies: ["repository", "config"]
  allowed_dependencies:
    - {from: entry, to: api}
    - {from: entry, to: service}
    - {from: entry, to: repository}
    - {from: entry, to: config}
    - {from: entry, to: errors}
    - {from: entry, to: logging}
    - {from: api, to: service}
    - {from: api, to: repository}
    - {from: api, to: models}
    - {from: api, to: config}
    - {from: api, to: errors}
    - {from: api, to: logging}
    - {from: service, to: repository}
    - {from: service, to: models}
    - {from: service, to: config}
    - {from: service, to: errors}
    - {from: repository, to: models}
    - {from: repository, to: config}
    - {from: repository, to: errors}
    - {from: logging, to: models}
    - {from: migrations, to: repository}
    - {from: migrations, to: config}
  quality_targets:
    max_complexity: 10
    min_coverage: 100
    min_maintainability_index: 80
    max_file_lines: 400
  nfr_dimension_mapping: {}
  nfr_traceability:
    NFR-01:
      type: performance
      dimension: performance
      target: "p95 < 30ms get and < 80ms list at 10,000 rows; constant SQL statement count"
      module: "taskq_api.repository.task_repo"
    NFR-02:
      type: security
      dimension: security
      target: "bandit 0 HIGH and 0 MEDIUM; no shell=True/eval/exec; no SQL string building; CORS deny by default"
      module: "taskq_api.api.deps"
    NFR-03:
      type: reliability
      dimension: error_handling
      target: "no bare or swallowing except; CancelledError re-raised; rollback on exception; readiness fails closed"
      module: "taskq_api.repository.session"
    NFR-04:
      type: security
      dimension: security
      target: "matching secret lines stored and logged as [REDACTED]; database URL and key plaintext never persisted"
      module: "taskq_api.models.redaction"
    NFR-05:
      type: documentation
      dimension: documentation
      target: "100% public symbols have a docstring with FR/NFR reference; every route has summary and description"
      module: "taskq_api.api.tasks"
    NFR-06:
      type: layering
      dimension: architecture_constraints
      target: "lint-imports exit 0; sqlalchemy imported only under repository"
      module: "taskq_api.repository.orm"
    NFR-07:
      type: licensing
      dimension: license_compliance
      target: "full dependency tree within MIT/MIT-0/BSD-2-Clause/BSD-3-Clause/Apache-2.0/PSF; pinned and locked; SBOM produced"
      module: "taskq_api.app"
    NFR-08:
      type: mutation
      dimension: mutation_testing
      target: "mutation score >= 70"
      module: "taskq_api.service.runner"
      scope_layers: ["service", "repository"]
    NFR-09:
      type: testability
      dimension: test_assertion_quality
      target: "skipped = 0 and zero_assert = 0; migrations tested on real SQLite files"
      module: "migrations.versions.v3_split_results"
    NFR-10:
      type: integration
      dimension: integration_coverage
      target: "integration suite line coverage >= 80"
      module: "taskq_api.app"
    NFR-11:
      type: maintainability
      dimension: readability
      target: "MI >= 80; CC <= 10; files <= 400 lines; handlers <= 40 lines"
      module: "taskq_api.api.tasks"
    NFR-12:
      type: verifiability
      dimension: execute_verification_target
      target: "make verify-system exit 0 and prints verify-system: PASS"
      module: "taskq_api.app"
  advisory_only: []
  gate_score_overrides: {}
  fr_module_traceability:
    FR-01: ["taskq_api.api.tasks", "taskq_api.api.schemas", "taskq_api.service.tasks", "taskq_api.repository.task_repo", "taskq_api.models.validation"]
    FR-02: ["taskq_api.api.runs", "taskq_api.service.runs", "taskq_api.service.executor", "taskq_api.service.job_writes", "taskq_api.service.lease", "taskq_api.repository.lease_repo", "taskq_api.service.fence", "taskq_api.service.runner", "taskq_api.repository.task_repo", "taskq_api.repository.result_repo"]
    FR-03: ["taskq_api.service.auth", "taskq_api.api.deps", "taskq_api.repository.key_repo", "taskq_api.__main__"]
    FR-04: ["taskq_api.api.deps", "taskq_api.service.auth"]
    FR-05: ["taskq_api.service.ratelimit", "taskq_api.repository.rate_repo", "taskq_api.api.deps"]
    FR-06: ["taskq_api.repository.session", "taskq_api.repository.orm"]
    FR-07: ["migrations.versions.v1_initial", "migrations.versions.v2_tags", "migrations.versions.v3_split_results", "migrations.versions.v4_leases"]
    FR-08: ["taskq_api.service.executor", "taskq_api.service.job_writes", "taskq_api.service.lease", "taskq_api.repository.lease_repo", "taskq_api.service.fence", "taskq_api.service.watchdog", "taskq_api.service.runner", "taskq_api.app"]
    FR-09: ["taskq_api.api.health", "taskq_api.api.metrics", "taskq_api.service.health", "taskq_api.service.metrics", "taskq_api.repository.schema_state"]
    FR-10: ["taskq_api.api.problems", "taskq_api.errors", "taskq_api.api.middleware"]
  architecture_constraints:
    - id: layers-stack
      executor: import-linter
      contract_type: layers
      contract_name: "Layered architecture"
      source_modules: ["taskq_api.api", "taskq_api.service", "taskq_api.repository", "taskq_api.models"]
    - id: independence-config-errors
      executor: import-linter
      contract_type: independence
      contract_name: "config and errors are independent"
      source_modules: ["taskq_api.config", "taskq_api.errors"]
    - id: forbidden-sqlalchemy
      executor: import-linter
      contract_type: forbidden
      contract_name: "sqlalchemy only inside repository"
      source_modules: ["taskq_api.app", "taskq_api.__main__", "taskq_api.config", "taskq_api.errors", "taskq_api.logging_setup", "taskq_api.api", "taskq_api.service", "taskq_api.models"]
      forbidden_modules: ["sqlalchemy"]
  decision_issues:
    - id: FR-01-deferred
      status: resolved
      blocks_phase: 3
      resolution_ref: "01-requirements/SRS.md"
  high_risk_modules:
    - "taskq_api.service.runner"
    - "taskq_api.service.auth"
    - "taskq_api.repository.session"
    - "migrations.versions.v3_split_results"
  required_artifacts:
    - {path: ".importlinter", required_by_phase: 3}
    - {path: "requirements.txt", required_by_phase: 3}
    - {path: "requirements.lock", required_by_phase: 3}
    - {path: "requirements-dev.txt", required_by_phase: 3}
    - {path: ".env.example", required_by_phase: 3}
    - {path: "alembic.ini", required_by_phase: 3}
    - {path: "Makefile", required_by_phase: 3}
    - {path: ".methodology/harness_config.json", required_by_phase: 3}
    - {path: "03-development/src/migrations/versions/v1_initial.py", required_by_phase: 3}
    - {path: "03-development/src/migrations/versions/v2_tags.py", required_by_phase: 3}
    - {path: "03-development/src/migrations/versions/v3_split_results.py", required_by_phase: 3}
    - {path: "03-development/src/migrations/versions/v4_leases.py", required_by_phase: 3}
    - {path: "08-config/SBOM.json", required_by_phase: 4}
```
<!-- SAB:END -->

## 6. Security Design (STRIDE-lite Threat Model)

A `write` key can run arbitrary commands on the host by design (FR-02). Execution is not sandboxed; the controls below limit who can reach it and what leaks from it.

<!-- SEC:START -->
```yaml
security_design:
  version: "1.0"
  applicability: full
  justification: ""
  trust_boundaries:
    - id: TB-01
      name: "HTTP client to API"
      description: "untrusted requests crossing into the /v1 and health endpoints"
    - id: TB-02
      name: "service to child process"
      description: "stored command text becomes a process on the host"
    - id: TB-03
      name: "application to database"
      description: "queries, stored key hashes and rate-limit state"
    - id: TB-04
      name: "application to logs, responses and persisted output"
      description: "internal data and process output leaving the running service"
  threats:
    - id: T-01
      boundary: TB-01
      category: spoofing
      description: "missing, forged or revoked API key is accepted"
      mitigation: "SHA-256 lookup, hmac.compare_digest, revoked_at check in one authorize dependency"
      owner_module: "taskq_api.service.auth"
      nfr: NFR-02
      verified_by: "test_sec_t01_invalid_or_revoked_key_rejected"
    - id: T-02
      boundary: TB-01
      category: elevation_of_privilege
      description: "lower scope reaches a higher-scope route or a route skips authorization"
      mitigation: "every /v1 route declares Security(authorize); hierarchy check; deny when no scope declared"
      owner_module: "taskq_api.api.deps"
      nfr: NFR-02
      verified_by: "test_sec_t02_every_v1_route_enforces_scope"
    - id: T-03
      boundary: TB-01
      category: information_disclosure
      description: "403 response reveals whether a task id exists"
      mitigation: "scope decided before any resource lookup; identical body for known and unknown ids"
      owner_module: "taskq_api.api.deps"
      nfr: NFR-02
      verified_by: "test_sec_t03_forbidden_hides_existence"
    - id: T-04
      boundary: TB-01
      category: denial_of_service
      description: "request flood or concurrent requests overrun the per-key limit"
      mitigation: "database token bucket updated under lock in one transaction; bounded page size"
      owner_module: "taskq_api.service.ratelimit"
      nfr: NFR-02
      verified_by: "test_sec_t04_concurrent_requests_do_not_exceed_burst"
    - id: T-05
      boundary: TB-02
      category: tampering
      description: "shell metacharacters in command text execute extra commands"
      mitigation: "create_subprocess_exec with shlex.split, never a shell; input validation"
      owner_module: "taskq_api.service.runner"
      nfr: NFR-02
      verified_by: "test_sec_t05_shell_metacharacters_not_interpreted"
    - id: T-06
      boundary: TB-02
      category: denial_of_service
      description: "hung, forking or noisy commands exhaust processes or memory"
      mitigation: "fixed worker count, timeout, process-group kill and wait, bounded output tails"
      owner_module: "taskq_api.service.runner"
      verified_by: "test_sec_t06_timeout_kills_process_group"
    - id: T-07
      boundary: TB-02
      category: information_disclosure
      description: "child process reads TASKQ_DB_URL from the inherited environment"
      mitigation: "child environment is built without any TASKQ_ variable"
      owner_module: "taskq_api.service.runner"
      nfr: NFR-04
      verified_by: "test_sec_t07_child_env_excludes_taskq_settings"
    - id: T-08
      boundary: TB-03
      category: tampering
      description: "SQL injection through query parameters, cursor or body"
      mitigation: "ORM and bound parameters only; cursor decoded and type-checked"
      owner_module: "taskq_api.repository.task_repo"
      nfr: NFR-02
      verified_by: "test_sec_t08_injection_input_treated_as_data"
    - id: T-09
      boundary: TB-03
      category: information_disclosure
      description: "database read exposes usable API keys"
      mitigation: "only SHA-256 hashes of high-entropy random keys are stored; plaintext printed once"
      owner_module: "taskq_api.service.auth"
      nfr: NFR-04
      verified_by: "test_sec_t09_api_key_stored_only_as_hash"
    - id: T-10
      boundary: TB-04
      category: information_disclosure
      description: "error body exposes stack trace, SQL, file path or schema"
      mitigation: "fixed safe detail per error class; catch-all 500 handler"
      owner_module: "taskq_api.api.problems"
      nfr: NFR-02
      verified_by: "test_sec_t10_internal_error_body_is_generic"
    - id: T-11
      boundary: TB-04
      category: information_disclosure
      description: "secrets or connection strings appear in logs or stored output"
      mitigation: "line redaction, including postgresql+driver URLs, before persistence and on every log record"
      owner_module: "taskq_api.models.redaction"
      nfr: NFR-04
      verified_by: "test_sec_t11_secret_lines_redacted"
    - id: T-12
      boundary: TB-04
      category: repudiation
      description: "a failed or abusive request cannot be traced to server records"
      mitigation: "correlation_id in response header, body and every log line"
      owner_module: "taskq_api.api.middleware"
      verified_by: "test_sec_t12_correlation_id_in_response_and_log"
```
<!-- SEC:END -->

**CR-09 and this model.** The watchdog adds no trust boundary or input: it is this service's own program, fed by the server over a private pipe, and started with an empty environment. It limits T-06 further: a command does not outlive its server. It is not a control against a hostile command, which by design runs as the service user and can kill or stop the watchdog, or leave its process group. A dead watchdog is replaced; a stopped one is not noticed. A group is forgotten when the runner is done with its command, which includes reading its output to the end. If a descendant that left the group holds a pipe, the group can be empty, and its id free, until the task timeout; a kill then would hit a reused id, as the timeout's own kill already could. Accepted. A watchdog that cannot be started is retried at each renewal, which goes on meanwhile, so commands are then unguarded but not taken over.
