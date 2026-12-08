import asyncio
import json
import logging
from contextlib import asynccontextmanager
from secrets import compare_digest

import portalocker
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from qdrant_client.http.exceptions import ApiException
from starlette.exceptions import HTTPException
from starlette.middleware.cors import CORSMiddleware

from nova_docintel.api.bootstrap import bootstrap
from nova_docintel.api.health import router as health_router
from nova_docintel.api.http import ApiError, RateLimiter, RequestControls, WorkLimiter, error_response
from nova_docintel.api.monitor import Monitor
from nova_docintel.api.routes import router as v1_router
from nova_docintel.api.runtime import Runtime
from nova_docintel.api.settings import Settings

LOGGER = logging.getLogger("nova_docintel.api")


def create_app(settings: Settings | None = None, runtime: Runtime | None = None) -> FastAPI:
    options = settings or Settings.from_env()
    services = runtime or Runtime(options)
    work = WorkLimiter(options.concurrency, options.request_timeout)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if not LOGGER.handlers:
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter("%(message)s"))
            LOGGER.addHandler(handler)
            LOGGER.setLevel(logging.INFO)
            LOGGER.propagate = False
        logging.getLogger("pypdf").setLevel(logging.CRITICAL)
        options.db.parent.mkdir(parents=True, exist_ok=True)
        process_lock = portalocker.Lock(f"{options.db}.api.lock", mode="a", timeout=0, fail_when_locked=True)
        try:
            process_lock.acquire()
        except portalocker.LockException:
            raise RuntimeError("another API worker already owns this SQLite catalog") from None
        stop = asyncio.Event()

        async def jobs() -> None:
            while not stop.is_set():
                try:
                    if await asyncio.to_thread(services.run_job):
                        continue
                except Exception as exc:
                    LOGGER.error(json.dumps({"event": "job_worker_failure", "type": type(exc).__name__}))
                try:
                    await asyncio.wait_for(stop.wait(), timeout=0.25)
                except TimeoutError:
                    pass

        try:
            await asyncio.to_thread(services.catalog.initialize)
            if options.bootstrap_corpus:
                await asyncio.to_thread(bootstrap, services)
            worker = asyncio.create_task(jobs())
            try:
                yield
            finally:
                stop.set()
                await worker
                await work.drain()
        finally:
            process_lock.release()

    app = FastAPI(title="Nova DocIntel", version="1.0.0", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.settings = options
    app.state.runtime = services
    app.state.work = work
    app.state.subject_limiter = RateLimiter(options.requests_per_minute)
    app.add_middleware(
        CORSMiddleware, allow_origins=list(options.allowed_origins), allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE"], allow_headers=["Authorization", "Content-Type"],
        expose_headers=["X-Request-ID", "Location", "Retry-After"],
    )
    app.state.monitor = Monitor()
    app.add_middleware(RequestControls, settings=options, monitor=app.state.monitor)

    @app.exception_handler(ApiError)
    async def api_error(request: Request, error: ApiError):
        return await error_response(request, error)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, _: RequestValidationError):
        return await error_response(request, ApiError(422, "invalid_request", "The request does not match the endpoint schema."))

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException):
        code = {400: "invalid_request", 404: "not_found", 405: "method_not_allowed"}.get(error.status_code, "http_error")
        return await error_response(request, ApiError(error.status_code, code, "The request could not be completed.", error.headers))

    @app.exception_handler(ApiException)
    async def vector_error(request: Request, _: ApiException):
        return await error_response(request, ApiError(503, "vector_unavailable", "The vector service is unavailable."))

    @app.get("/metrics", include_in_schema=False)
    async def metrics(request: Request) -> Response:
        secret = options.metrics_token
        if secret is None:
            raise ApiError(404, "not_found", "The requested resource is unavailable.")
        scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
        if scheme.casefold() != "bearer" or not compare_digest(supplied.encode(), secret.get_secret_value().encode()):
            raise ApiError(401, "invalid_metrics_token", "A valid metrics bearer token is required.",
                           {"WWW-Authenticate": "Bearer"})
        counts = await asyncio.to_thread(services.catalog.job_counts)
        body, content_type = app.state.monitor.telemetry.render(counts)
        return Response(body, headers={"Content-Type": content_type})

    app.include_router(health_router)
    app.include_router(v1_router)
    return app


app = create_app()
