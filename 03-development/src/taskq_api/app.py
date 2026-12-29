"""Application factory. [FR-01]

Citations: 02-architecture/SAD.md#L106
"""

# pragma: no error-handling - wiring only; a startup failure must propagate

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from taskq_api import logging_setup
from taskq_api.api import health, metrics, runs, tasks
from taskq_api.api.middleware import CorrelationIdMiddleware, add_cors
from taskq_api.api.problems import register_handlers
from taskq_api.config import Settings, load_settings
from taskq_api.repository.session import make_session_factory
from taskq_api.service.executor import Executor
from taskq_api.service.lease import RENEW_TIMEOUT


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    await app.state.executor.start()
    try:
        yield
    finally:
        await app.state.executor.drain()


def create_app(settings: Settings) -> FastAPI:
    """Wire routers, handlers, logging, database and executor. [FR-01] [FR-02] [FR-08] [FR-09] [FR-10]

    Citations: SPEC.md#L147-L148; SPEC.md#L152-L168; 02-architecture/SAD.md#L106;
    02-architecture/SAD.md#L169
    """
    logging_setup.configure(settings.log_level, settings.log_format)
    app = FastAPI(title="taskq-api", lifespan=_lifespan)
    app.state.settings = settings
    app.state.session_factory = make_session_factory(
        settings.db_url, settings.db_pool_size
    )
    app.state.executor = Executor(
        app.state.session_factory,
        settings.task_timeout,
        settings.max_concurrent,
        settings.drain_timeout,
        # Renewal has its own connection: a busy pool must not expire leases.
        make_session_factory(settings.db_url, 1, RENEW_TIMEOUT),
    )
    app.include_router(tasks.router)
    app.include_router(runs.router)
    app.include_router(health.router)
    app.include_router(metrics.router)
    register_handlers(app)
    add_cors(app, settings.cors_origins)
    app.add_middleware(CorrelationIdMiddleware)
    return app


# The target of ``uvicorn taskq_api.app:app``; no connection is opened here.
app = create_app(load_settings())
