# ADR-003 · Share one task contract across Go and Rust

Accepted 20 July 2026 · Updated 14 December 2026

## Context

Retries can move between languages. Redeliveries and cancellation can race with execution.

## Decision

Both clients conditionally update `pending` to `running` using the task UUID and expected count. They increment once, commit before HTTP and fence completion by status and attempt number. The API edits only pending tasks owned by the caller. Workers recheck destinations at connection time and disable redirects.

## Consequences

A stale result cannot overwrite a newer attempt. Execution currently relies on the counter and UTC `updated_at`, with a separate UUID lease for outbox events only. Schema changes require updating Rust SQLx metadata where affected.
