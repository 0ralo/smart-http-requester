# ADR-004 · Share rate limits across API processes with Redis

Accepted 20 July 2026 · Updated 14 December 2026

## Context

Per-process counters allow the effective request budget to grow with the number of Granian workers.

## Decision

A Lua script checks the current 60-second bucket and the weighted previous bucket atomically. Each accepted request increments its client address bucket with a 120-second expiry. A batch uses one request and has its own size limit.

## Consequences

The result approximates a sliding window. Shared addresses share a budget. A Redis outage returns 503. Configure trusted proxies explicitly, and account for temporary IP storage when documenting retention.
