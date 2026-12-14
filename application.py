import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from prometheus_client import multiprocess

from api.v1 import router
from config import settings
from core.task import DNSUnavailable, UnsafeTarget
from domain.auth import SessionExpired
from domain.tasks import (
    AccessDeniedError,
    InvalidBatchError,
    InvalidTaskStatusError,
    TaskNotFoundError,
)
from middleware.boundary import RequestLimit, SafeErrors
from middleware.metrics import MetricsMiddleware
from middleware.rate_limit import RateLimitMiddleware
from outbox import Relay
from services.database import database_ping, engine
from services.logger import logger
from services.rabbitmq import queue_depth
from services.redis_service import close_redis, get_redis


@asynccontextmanager
async def lifespan(_: FastAPI):
    relay = Relay()
    task = None
    try:
        try:
            await database_ping()
            await (await get_redis()).ping()
        except Exception as exc:  # noqa: BLE001 - sanitize infrastructure errors at this boundary
            logger.error(
                "Database, migrations or Redis unavailable (%s)", type(exc).__name__
            )
            raise RuntimeError("Startup checks failed") from None
        if settings.outbox_mode == "embedded":
            task = asyncio.create_task(relay.run(), name="outbox")
        yield
    finally:
        if task:
            relay.stopping.set()
            try:
                await asyncio.wait_for(task, timeout=15)
            except TimeoutError:
                logger.warning("Relay stopped with outstanding leases")
        await asyncio.gather(
            queue_depth.close(), close_redis(), engine.dispose(), return_exceptions=True
        )
        if os.getenv("PROMETHEUS_MULTIPROC_DIR"):
            multiprocess.mark_process_dead(os.getpid())


app = FastAPI(
    title="Smart HTTP Requester",
    lifespan=lifespan,
    openapi_url="/api/openapi.json",
    debug=False,
    description=Path(__file__).with_name("description.md").read_text(encoding="utf-8"),
)

ERRORS = {
    TaskNotFoundError: (404, "Task not found"),
    AccessDeniedError: (403, "Access denied"),
    InvalidTaskStatusError: (400, "Task is not pending"),
    InvalidBatchError: (400, "Invalid batch"),
    UnsafeTarget: (422, "Invalid or forbidden destination"),
    DNSUnavailable: (503, "DNS lookup unavailable"),
    SessionExpired: (401, "Session expired"),
}


async def domain_error(_: Request, exc: Exception):
    status, detail = ERRORS[type(exc)]
    return JSONResponse({"detail": detail}, status_code=status)


for error in ERRORS:
    app.add_exception_handler(error, domain_error)


_PUBLIC_FIELDS = {
    "body",
    "path",
    "query",
    "header",
    "username",
    "password_hash",
    "url",
    "method",
    "headers",
    "max_attempts",
    "task_id",
    "limit",
    "skip",
}


def _safe_location(location):
    # Unknown keys can themselves contain secrets. Preserve batch positions.
    safe = []
    for part in location:
        if isinstance(part, int) or part in _PUBLIC_FIELDS:
            safe.append(part)
        else:
            break
    return safe


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    # FastAPI defaults include rejected values, possibly a password or a private URL.
    errors = [
        {
            "loc": _safe_location(item["loc"]),
            "type": item["type"],
            "msg": "Invalid input",
        }
        for item in exc.errors()[:10]
    ]
    return JSONResponse({"detail": errors}, 422)


app.include_router(router)
app.add_middleware(RequestLimit)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(SafeErrors)
app.add_middleware(MetricsMiddleware)
