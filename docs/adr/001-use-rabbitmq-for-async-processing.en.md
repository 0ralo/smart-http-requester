# ADR-001 · Publish HTTP tasks through RabbitMQ and a transactional outbox

Accepted 20 July 2026 · Updated 14 December 2026

## Context

Clients need a durable acceptance response even when RabbitMQ is temporarily unavailable. Directly writing the database and publishing a message leaves a failure window in either order.

## Decision

Insert each new pending task and its outbox event in one PostgreSQL transaction. A relay leases committed events with `FOR UPDATE SKIP LOCKED`. It uses persistent messages, mandatory routing and publisher confirms. The task ID and expected attempt count identify eligible work.

## Consequences

A confirmed message may be delivered twice if the relay dies before settling its lease. Consumer claims must reject duplicates. A broker outage shifts pressure to PostgreSQL. Monitor the backlog and disk usage.
