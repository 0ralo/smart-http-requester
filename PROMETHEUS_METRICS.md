# API and queue metrics

Prometheus scrapes `GET /v1/metrics` every 15 seconds in the optional monitoring profile. The endpoint needs Redis for the same per-IP limit as the rest of the API. Restrict its network access. The Grafana dashboard uses the provisioned `prometheus` data source.

| Series | Meaning |
| --- | --- |
| `http_requests_total{method,endpoint,status}` | Completed API requests and status codes, including rejections. |
| `http_requests_in_progress{method,endpoint}` | Active handlers. A scrape can count itself. |
| `http_request_duration_seconds` | Histogram of elapsed API time, including admission and persistence. Worker latency is separate. |
| `http_request_size_bytes`, `http_response_size_bytes` | Histograms of ASGI body bytes read and sent. Early rejections may read zero bytes. |
| `auth_attempts_total{type,status}` | Login and registration handler outcomes. Schema validation can stop a request before the handler. |
| `tasks_created_total` | Number of committed tasks. Each accepted item in a batch increments the counter. |
| `tasks_completed_total{status="canceled"}` | Successful cancellations through this API. This series excludes worker outcomes. |
| `tasks_in_queue` | Ready messages from a passive declaration of `tasks.queue`. Excludes in-flight, retry and dead-letter messages. |
| `outbox_pending` | PostgreSQL event rows, including active leases and delayed backup retries. |

The two queue gauges are sampled independently at scrape time. An unavailable source produces `NaN`. A delayed backup can coexist with a broker delivery. Adding the gauges would double-count some work. Use `max` across replicas of the same stack for shared-source gauges. Separate unrelated stacks with target labels.

## Multiple API processes

Initialize a clean, writable `PROMETHEUS_MULTIPROC_DIR` before importing the application or starting Granian. All children of that server share one directory. The supplied start script creates it on each boot. Keep a distinct directory per replica. On graceful shutdown the application marks the worker dead so the live in-progress gauge can drop its contribution. After a hard kill, stale files can affect that gauge until the server restarts.

HTTP labels use a bounded method list and endpoint templates. Unknown paths map to `unmatched`. The API never uses a concrete UUID, user or destination as a label.

## Useful PromQL

```promql
sum(rate(tasks_created_total[5m]))
max(tasks_in_queue)
max(outbox_pending)
histogram_quantile(0.95, sum by (le, endpoint) (rate(http_request_duration_seconds_bucket[5m])))
sum(rate(http_requests_total{status=~"5.."}[5m])) / sum(rate(http_requests_total[5m]))
```

Watch for a failed scrape, missing or non-numeric gauges, or an outbox that keeps growing while delivery stops. A queue depth of zero can also mean every message is in flight. Inspect `tasks.dlq`, the broker's unacknowledged count and the database before concluding that execution is healthy. This dashboard has no independent worker exporter.
