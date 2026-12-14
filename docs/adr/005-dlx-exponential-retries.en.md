# ADR-005 · Schedule retries with TTL queues and a database fallback

Accepted 20 July 2026 · Updated 14 December 2026

## Context

A worker can stop between committing a retryable failure and publishing the next attempt. An interruption can also leave a task running indefinitely.

## Decision

The worker uses RabbitMQ TTL queues with 1–64 second exponential delays. The transition back to `pending` writes a fallback event due 60 seconds after that delay. A successful claim clears the backup. The relay scans running rows older than 90 seconds. Terminal failure messages route through `tasks.dlx` with key `failed`.

## Consequences

GET, PUT and DELETE may repeat within the attempt budget. POST and PATCH with unknown results require manual review. Duplicate messages are possible. The current workers apply fixed delays and ignore `Retry-After`.
