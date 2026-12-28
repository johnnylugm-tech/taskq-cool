# CONFIG_RECORDS.md - taskq-cool

> On-demand Lazy Load template.

## 1. Version Information
- Version: vharness-v4-20261227-score98-21-gc26863c
- Git Commit: c26863c
- Release Date: 2026-12-27

## 2. Runtime Configuration
| Environment | Config |
|-------------|--------|
| Development | Code defaults from `03-development/src/taskq_api/config.py`: SQLite `sqlite:///./taskq.db`, listen 127.0.0.1:8000, log level INFO, JSON logs |
| Production | Not provisioned. No production configuration exists in the repository |

## 3. Dependency List
```
# requirements.lock (runtime, pinned)
alembic==1.20.1
annotated-doc==0.0.7
annotated-types==0.8.0
anyio==4.16.0
asn1crypto==1.5.1
click==8.5.1
fastapi==0.168.4
h11==0.16.0
idna==3.22
mako==1.4.3
markupsafe==3.0.4
opentelemetry-api==1.46.2
pg8000==1.31.8
pydantic==2.14.4
pydantic-core==2.50.5
python-dateutil==4.0.0
scramp==1.5.0
sqlalchemy==2.1.10
starlette==1.11.2
typing-extensions==4.16.0
typing-inspection==0.4.5
tzdata==2026.6
uvicorn==0.58.0
```

## 4. Environment Variables
| Variable | Type | Description |
|----------|------|-------------|
| TASKQ_DB_URL | secret | Database URL, may carry a password; never logged. Default `sqlite:///./taskq.db` |
| TASKQ_DB_POOL_SIZE | int | Connection pool size. Default 5 |
| TASKQ_TASK_TIMEOUT | float | Seconds before a task subprocess is killed. Default 10.0 |
| TASKQ_MAX_CONCURRENT | int | Maximum tasks running at once. Default 8 (0 is accepted and starts no workers, risk R19) |
| TASKQ_DRAIN_TIMEOUT | float | Seconds shutdown waits for running tasks. Default 30.0 |
| TASKQ_RATE_BURST | int | Token bucket capacity per API key. Default 20 |
| TASKQ_RATE_PER_SEC | float | Tokens refilled per second. Default 5.0 (must be above 0, risk R13) |
| TASKQ_CORS_ORIGINS | list | Comma-separated allowed origins; empty denies all |
| TASKQ_LOG_LEVEL | string | DEBUG, INFO, WARNING or ERROR. Default INFO |
| TASKQ_LOG_FORMAT | string | json or text. Default json |
| TASKQ_HOST | string | Listen address. Default 127.0.0.1 |
| TASKQ_PORT | int | Listen port. Default 8000 |

## 5. Deployment Log
| Date | Version | Method | Executor |
|------|---------|--------|----------|
| 2026-12-27 | harness-v4-20261227-score98-21-gc26863c | Release candidate tagged in git; not deployed to any environment | None (no deployment performed) |

## 6. Configuration Change Log
| Phase | Change | Rationale |
|-------|--------|----------|
| Phase 8 | No runtime configuration value changed; configuration records completed | First release; no prior configuration to differ from |
| Phase 9 (CR-02) | `pg8000` 1.31.8 and its four dependencies added to the runtime dependencies; section 3 lists the current lock file | SPEC 2 production database had no driver |

## 7. Rollback SOP
**Trigger Condition**: After a deployment, `/readyz` returns 503, `python -m taskq_api healthcheck` exits non-zero, a migration fails, or migrated data does not match the pre-upgrade data (risk R1)
**Commands**:
```bash
# Not exercised. Written for the default SQLite file; no PostgreSQL procedure has been tested.
# Before every deployment, with the service stopped:
cp taskq.db taskq.db.pre-deploy

# Rollback:
# 1. Stop the uvicorn process with SIGTERM and wait for it to exit (it drains up to TASKQ_DRAIN_TIMEOUT).
# 2. Keep the failed database for analysis, then restore the backup.
mv taskq.db taskq.db.failed
cp taskq.db.pre-deploy taskq.db
# 3. Check out the previously deployed ref. This is the first release, so none exists:
#    for this release, rollback means leaving the service stopped.
#    For later releases: git checkout "$PREVIOUS_REF" && .venv/bin/pip install -r requirements.lock
# 4. Restart and verify (only when step 3 restored a previous ref):
PYTHONPATH=03-development/src .venv/bin/python -m uvicorn taskq_api.app:app --host 127.0.0.1 --port 8000
curl -f http://127.0.0.1:8000/readyz
```

## 8. Configuration Compliance
- [ ] Phase 7 risk mitigations implemented
- [ ] Monitoring thresholds configured
- [ ] Circuit breaker enabled

## Human Context (P8 append)

No individual owner, secret manager or audit system is recorded in the repository. Entries below say so where that is the case. The compliance boxes above stay unticked: 11 risks are open (`07-risk/RISK_STATUS_REPORT.md`), no monitoring threshold is configured, and the source has no circuit breaker.

### Ownership per configuration item

| Items | Owner |
|-------|-------|
| TASKQ_DB_URL, TASKQ_DB_POOL_SIZE | Project owner (role; no individual assigned) |
| TASKQ_TASK_TIMEOUT, TASKQ_MAX_CONCURRENT, TASKQ_DRAIN_TIMEOUT | Project owner (role; no individual assigned) |
| TASKQ_RATE_BURST, TASKQ_RATE_PER_SEC, TASKQ_CORS_ORIGINS | Project owner (role; no individual assigned) |
| TASKQ_LOG_LEVEL, TASKQ_LOG_FORMAT, TASKQ_HOST, TASKQ_PORT | Project owner (role; no individual assigned) |
| API keys (database table `api_keys`, SHA-256 hashes) | Project owner (role; no individual assigned) |

### Secret rotation cadence

- No scheduled cadence is defined. Required before production: PENDING-HUMAN decision by the project owner.
- On suspected disclosure (risk R3): create a replacement with `python -m taskq_api key create --scope` followed by the scope name, then revoke the old key. There is no revoke command; revocation requires setting `api_keys.revoked_at` directly in the database.
- A database password inside TASKQ_DB_URL is rotated at the database, then the variable is updated and the service restarted.

### Access audit log reference

No access audit log is implemented or referenced in the repository. Application logs must not be treated as an audit trail without a separate decision.
