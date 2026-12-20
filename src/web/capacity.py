from __future__ import annotations

import asyncio
import logging

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger(__name__)


class RequestBudgetMiddleware:
    """Bound API admission and cancel work when its request budget expires."""

    def __init__(self, app: ASGIApp, *, max_inflight: int, timeout: float, auth_max_inflight: int = 20, execution_max_inflight: int = 40) -> None:
        self.app = app
        self.max_inflight = max_inflight
        self.timeout = timeout
        self.active = 0
        self.auth_slots = asyncio.Semaphore(auth_max_inflight)
        self.execution_slots = asyncio.Semaphore(execution_max_inflight)
        self.executing = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/v1/"):
            await self.app(scope, receive, send)
            return
        if self.active >= self.max_inflight:
            log.warning("api_admission outcome=rejected active=%s", self.active)
            await JSONResponse(
                {"detail": "Service temporarily busy", "code": "api_capacity"},
                status_code=503, headers={"Retry-After": "2"},
            )(scope, receive, send)
            return
        self.active += 1
        started = False

        async def tracked_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        deadline = asyncio.timeout(self.timeout)
        try:
            async with deadline:
                # Keep excessive work outside the database pool. Admission
                # and execution wait share the original request deadline.
                async with self.execution_slots:
                    self.executing += 1
                    try:
                        if scope["path"] == "/api/v1/auth/telegram":
                            async with self.auth_slots:
                                await self.app(scope, receive, tracked_send)
                        else:
                            await self.app(scope, receive, tracked_send)
                    finally:
                        self.executing -= 1
        except TimeoutError:
            # Query timeouts remain the responsibility of the error mapper.
            if not deadline.expired():
                raise
            log.warning("api_deadline outcome=expired active=%s executing=%s", self.active, self.executing)
            if started:
                # A second response would corrupt a streaming download.
                raise
            await JSONResponse(
                {"detail": "Request deadline exceeded", "code": "api_deadline"},
                status_code=503, headers={"Retry-After": "2"},
            )(scope, receive, send)
        finally:
            self.active -= 1
