"""Correlation id middleware. [FR-10]

Citations: SPEC.md#L162-L168; 02-architecture/SAD.md#L106
"""

import uuid

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from taskq_api import logging_setup

CORRELATION_HEADER = "X-Correlation-Id"


class CorrelationIdMiddleware:
    """Give each HTTP request a new id, in its state, logs and response. [FR-10]

    Citations: SPEC.md#L162-L168; 02-architecture/SAD.md#L106
    """

    def __init__(self, app: ASGIApp) -> None:
        """Wrap ``app``. [FR-10]

        Citations: 02-architecture/SAD.md#L106
        """
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Serve one connection; only HTTP requests are tagged. [FR-10]

        Citations: SPEC.md#L162-L168
        """
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        correlation_id = uuid.uuid4().hex
        scope.setdefault("state", {})["correlation_id"] = correlation_id

        async def send_tagged(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault(CORRELATION_HEADER, correlation_id)
            await send(message)

        token = logging_setup.correlation_id_var.set(correlation_id)
        try:
            await self.app(scope, receive, send_tagged)
        finally:
            logging_setup.correlation_id_var.reset(token)
