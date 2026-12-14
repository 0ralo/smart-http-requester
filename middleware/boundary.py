"""Bound the ASGI request before parsing and keep exceptions out of responses."""

import asyncio

import asyncpg
from redis.exceptions import RedisError
from sqlalchemy import exc as sql
from starlette.responses import JSONResponse

from schemas.task import MAX_REQUEST_BYTES
from services.logger import logger


class RequestLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        lengths = [v for k, v in scope["headers"] if k == b"content-length"]
        if lengths and (
            len(lengths) > 1 or not lengths[0].isdigit() or len(lengths[0]) > 18
        ):
            return await JSONResponse({"detail": "Invalid Content-Length"}, 400)(
                scope, receive, send
            )
        rejected = JSONResponse({"detail": "Request exceeds 1 MiB"}, 413)
        if lengths and int(lengths[0]) > MAX_REQUEST_BYTES:
            return await rejected(scope, receive, send)
        # Also bound chunked requests, regardless of the advertised length.
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            part = message.get("body", b"")
            if len(body) + len(part) > MAX_REQUEST_BYTES:
                return await rejected(scope, receive, send)
            body.extend(part)
            if not message.get("more_body"):
                break
        first = True

        async def replay():
            nonlocal first
            if first:
                first = False
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        return await self.app(scope, replay, send)


class SafeErrors:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def write(msg):
            nonlocal started
            if msg["type"] == "http.response.start":
                started = True
            await send(msg)

        try:
            await self.app(scope, receive, write)
        except Exception as exc:  # noqa: BLE001 - sanitize infrastructure errors at this boundary
            unavailable = isinstance(
                exc,
                (
                    RedisError,
                    OSError,
                    asyncio.TimeoutError,
                    sql.OperationalError,
                    sql.InterfaceError,
                    sql.TimeoutError,
                    asyncpg.PostgresError,
                ),
            )
            if isinstance(exc, sql.DBAPIError):
                state = getattr(exc.orig, "sqlstate", "") or ""
                unavailable = (
                    unavailable
                    or exc.connection_invalidated
                    or state.startswith(("08", "53", "57"))
                )
            code = 503 if unavailable else 500
            logger.error("Request failed (%s, HTTP %d)", type(exc).__name__, code)
            if started:
                raise RuntimeError("Response interrupted") from None
            detail = "Service unavailable" if unavailable else "Internal server error"
            await JSONResponse({"detail": detail}, status_code=code)(
                scope, receive, send
            )
