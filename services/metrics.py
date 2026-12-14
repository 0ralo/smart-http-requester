"""Prometheus metrics collection for FastAPI endpoints."""

from prometheus_client import Counter, Gauge, Histogram

# HTTP Request metrics
http_requests_total = Counter(
    "http_requests_total", "Total HTTP requests", ["method", "endpoint", "status"]
)

http_request_duration_seconds = Histogram(
    "http_request_duration_seconds",
    "HTTP request duration in seconds",
    ["method", "endpoint"],
    buckets=(0.01, 0.05, 0.1, 0.5, 1.0, 2.5, 5.0, 10.0),
)

http_request_size_bytes = Histogram(
    "http_request_size_bytes",
    "HTTP request size in bytes",
    ["method", "endpoint"],
    buckets=(100, 500, 1000, 5000, 10000, 50000, 100000),
)

http_response_size_bytes = Histogram(
    "http_response_size_bytes",
    "HTTP response size in bytes",
    ["method", "endpoint"],
    buckets=(100, 500, 1000, 5000, 10000, 50000, 100000),
)

# Active requests gauge
http_requests_in_progress = Gauge(
    "http_requests_in_progress",
    "Number of HTTP requests currently being processed",
    ["method", "endpoint"],
    multiprocess_mode="livesum",
)

# Task-specific metrics
tasks_created_total = Counter("tasks_created_total", "Total number of tasks created")

tasks_completed_total = Counter(
    "tasks_completed_total",
    "Terminal outcomes recorded by the API (cancellations only)",
    ["status"],
)


# Authentication metrics
auth_attempts_total = Counter(
    "auth_attempts_total", "Total authentication attempts", ["type", "status"]
)


_KNOWN = {
    "/v1/auth/" + name
    for name in ("login", "logout", "register", "me", "refresh", "token")
}
_KNOWN.update(
    {
        "/v1/metrics",
        "/v1/requests/",
        "/v1/requests/batch",
        "/docs",
        "/redoc",
        "/api/openapi.json",
    }
)


def get_endpoint_name(path: str) -> str:
    if path in _KNOWN:
        return path
    if path.startswith("/v1/requests/") and path.count("/") == 3:
        return "/v1/requests/{task_id}"
    return "unmatched"
