# ADR-002 · Separate the API, relay and HTTP workers

Accepted 20 July 2026 · Updated 14 December 2026

## Context

A slow destination must not keep an API request or a database transaction open. The relay must continue to work when API processes restart.

## Decision

Compose starts the Python API, a separate `python -m outbox` process and optional Go and Rust consumers. For local development the ASGI lifespan can run an asyncio relay per API process. No database lock spans AMQP or outbound HTTP.

## Consequences

Each process has its own connection pool. A healthy API can accept tasks while delivery is stalled. Check both the queue and the outbox. Starting a relay after a blocking server call would delay publication until shutdown.
