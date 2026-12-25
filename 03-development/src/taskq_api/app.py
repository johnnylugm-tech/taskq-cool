"""Application factory. [FR-01]

Citations: 02-architecture/SAD.md#L100
"""

from fastapi import FastAPI

from taskq_api.api import tasks
from taskq_api.api.problems import register_handlers
from taskq_api.config import Settings
from taskq_api.repository.session import make_session_factory


def create_app(settings: Settings) -> FastAPI:
    """Wire the router, handlers and database. [FR-01]

    Citations: 02-architecture/SAD.md#L100
    """
    app = FastAPI(title="taskq-api")
    app.state.session_factory = make_session_factory(settings.db_url)
    app.include_router(tasks.router)
    register_handlers(app)
    return app
