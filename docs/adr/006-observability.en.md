# ADR-006 · Measure acceptance and delivery separately

Accepted 20 July 2026 · Updated 14 December 2026

## Context

Multiple API processes and independent consumers make a local queue counter inaccurate. Arbitrary paths can cause excessive label cardinality.

## Decision

Use the Prometheus multiprocess collector for API counters and histograms. Increment the task counter after commit. Sample ready messages from RabbitMQ and outbox rows from PostgreSQL once per scrape. Label requests with bounded route templates and methods.

## Consequences

Unavailable sources produce `NaN`. Outbox rows include active leases and backups. Ready messages exclude in-flight deliveries. Only API cancellations contribute to the terminal counter. Worker execution metrics require separate instrumentation.
