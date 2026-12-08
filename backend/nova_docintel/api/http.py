import asyncio
import json
import logging
from collections import OrderedDict
from collections.abc import Callable
from threading import Lock
from time import monotonic
from typing import TypeVar
from uuid import uuid4

from fastapi import Request
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .schemas import ErrorResponse, Problem
from .monitor import Monitor
from .settings import Settings

LOGGER = logging.getLogger("nova_docintel.api")
T = TypeVar("T")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict[str, str] | None = None) -> None:
        super().__init__(code)
        self.status, self.code, self.message, self.headers = status, code, message, headers


def problem(error: ApiError, request_id: str) -> ErrorResponse:
    return ErrorResponse(error=Problem(code=error.code, message=error.message, request_id=request_id))


async def error_response(request: Request, error: ApiError) -> JSONResponse:
    return JSONResponse(
        problem(error, request.state.request_id).model_dump(),
        status_code=error.status, headers=error.headers,
    )


class RateLimiter:
    def __init__(self, maximum: int) -> None:
        self.maximum = maximum
        self.windows: OrderedDict[str, tuple[float, int]] = OrderedDict()
        self.lock = Lock()

    def check(self, key: str) -> None:
        now = monotonic()
        with self.lock:
            start, count = self.windows.get(key, (now, 0))
            if now - start >= 60:
                start, count = now, 0
            if count >= self.maximum:
                raise ApiError(429, "rate_limited", "Too many requests.", {"Retry-After": str(max(1, int(61 - (now - start))))})
            self.windows[key] = start, count + 1
            self.windows.move_to_end(key)
            if len(self.windows) > 4096:
                self.windows.popitem(last=False)


class WorkLimiter:
    def __init__(self, maximum: int, timeout: float) -> None:
        self.slots = asyncio.Semaphore(maximum)
        self.timeout = timeout
        self.inflight: set[asyncio.Task] = set()

    async def run(self, fn: Callable[..., T], *args: object) -> T:
        if self.slots.locked():
            raise ApiError(503, "busy", "The service has reached its work limit.", {"Retry-After": "1"})
        await self.slots.acquire()
        task = asyncio.create_task(asyncio.to_thread(fn, *args))
        self.inflight.add(task)

        def finish(completed: asyncio.Task) -> None:
            self.inflight.discard(completed)
            self.slots.release()
            if not completed.cancelled():
                completed.exception()

        task.add_done_callback(finish)
        try:
            return await asyncio.wait_for(asyncio.shield(task), self.timeout)
        except TimeoutError:
            raise ApiError(504, "operation_timeout", "The operation exceeded its response deadline.") from None

    async def drain(self) -> None:
        if self.inflight:
            await asyncio.gather(*[asyncio.shield(task) for task in self.inflight], return_exceptions=True)


class RequestControls:
    def __init__(self, app: ASGIApp, settings: Settings, monitor: Monitor) -> None:
        self.app, self.settings = app, settings
        self.limiter = RateLimiter(settings.ip_requests_per_minute)
        self.active = asyncio.Semaphore(max(4, settings.concurrency * 2))
        self.monitor = monitor

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = monotonic()
        request_id = uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        response_status = None
        total = 0
        admitted = False
        body_limit = (
            self.settings.max_pdf_bytes + 64 * 1024
            if scope["method"] == "POST" and scope["path"] == "/api/v1/documents"
            else 64 * 1024
        )

        async def limited_receive() -> Message:
            nonlocal total
            if response_status is not None:
                return await receive()
            try:
                remaining = max(0.001, self.settings.body_timeout - (monotonic() - started))
                message = await asyncio.wait_for(receive(), remaining)
            except TimeoutError:
                raise ApiError(408, "body_timeout", "The request body deadline elapsed.") from None
            if message["type"] == "http.request":
                total += len(message.get("body", b""))
                if total > body_limit:
                    raise ApiError(413, "body_too_large", "The request body is too large.")
            return message

        async def identify(message: Message) -> None:
            nonlocal response_status
            if message["type"] == "http.response.start":
                response_status = message["status"]
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Cache-Control"] = "no-store"
            await send(message)

        try:
            if scope["path"] not in ("/health", "/api/v1/health/live"):
                peer = (scope.get("client") or ("unknown", 0))[0]
                self.limiter.check(peer)
                if self.active.locked():
                    raise ApiError(503, "busy", "The service has reached its request limit.", {"Retry-After": "1"})
                await self.active.acquire()
                admitted = True
            length = Headers(scope=scope).get("content-length")
            if length is not None:
                if not length.isascii() or not length.isdecimal() or len(length) > 18:
                    raise ApiError(400, "invalid_length", "Invalid request length.")
                if int(length) > body_limit:
                    raise ApiError(413, "body_too_large", "The request body is too large.")
            await self.app(scope, limited_receive, identify)
        except ApiError as error:
            if response_status is not None:
                raise
            response = JSONResponse(problem(error, request_id).model_dump(), error.status, headers=error.headers)
            await response(scope, receive, identify)
        except Exception as exc:
            LOGGER.error(json.dumps({"event": "request_failure", "request_id": request_id, "type": type(exc).__name__}))
            if response_status is not None:
                raise
            response = JSONResponse(
                problem(ApiError(500, "internal_error", "An internal error occurred."), request_id).model_dump(), 500,
            )
            await response(scope, receive, identify)
        finally:
            if admitted:
                self.active.release()
            route = getattr(scope.get("route"), "path", "unmatched")
            duration = round((monotonic() - started) * 1000, 3)
            self.monitor.request(scope["method"], route, response_status, duration)
            LOGGER.info(json.dumps({
                "event": "request", "request_id": request_id, "method": scope["method"],
                "route": route, "status": response_status, "duration_ms": duration,
            }))
