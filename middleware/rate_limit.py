import datetime

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse

from config import settings
from services.redis_service import check_rate_limit


class RateLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        client = scope.get("client")
        if not client:
            return await JSONResponse({"detail": "Client address unavailable"}, 400)(
                scope, receive, send
            )
        allowed, total, reset = await check_rate_limit(
            f"rate_limit:{client[0]}", settings.rate_limit, 60
        )

        async def with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-RateLimit-Limit"] = str(settings.rate_limit)
                headers["X-RateLimit-Remaining"] = str(
                    max(0, settings.rate_limit - total)
                )
                headers["X-RateLimit-Reset"] = datetime.datetime.fromtimestamp(
                    reset, tz=datetime.UTC
                ).strftime("%H:%M:%S")
            await send(message)

        if not allowed:
            return await JSONResponse({"detail": "Too many requests"}, 429)(
                scope, receive, with_headers
            )
        await self.app(scope, receive, with_headers)
