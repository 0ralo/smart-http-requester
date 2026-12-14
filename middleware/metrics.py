import time

from services.metrics import (
    get_endpoint_name,
    http_request_duration_seconds,
    http_request_size_bytes,
    http_requests_in_progress,
    http_requests_total,
    http_response_size_bytes,
)


class MetricsMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        method = scope["method"]
        if method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}:
            method = "OTHER"
        labels = (method, get_endpoint_name(scope["path"]))
        active = http_requests_in_progress.labels(*labels)
        active.inc()
        start = time.perf_counter()
        status = 500
        sent = received = 0

        async def read():
            nonlocal received
            msg = await receive()
            received += len(msg.get("body", b""))
            return msg

        async def write(msg):
            nonlocal status, sent
            if msg["type"] == "http.response.start":
                status = msg["status"]
            sent += len(msg.get("body", b""))
            await send(msg)

        try:
            await self.app(scope, read, write)
        finally:
            active.dec()
            http_request_duration_seconds.labels(*labels).observe(
                time.perf_counter() - start
            )
            http_requests_total.labels(*labels, status).inc()
            http_request_size_bytes.labels(*labels).observe(received)
            http_response_size_bytes.labels(*labels).observe(sent)
