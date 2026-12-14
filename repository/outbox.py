from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class Event:
    id: UUID
    task_id: UUID
    expected_count: int
    kind: str
    lease_token: UUID


# A dead relay leaves only a timed lease. All SQL locks are released before AMQP.
_CLAIM = text("""
    WITH due AS (
        SELECT id FROM task_outbox
        WHERE available_at<=now() ORDER BY available_at,id
        LIMIT :batch FOR UPDATE SKIP LOCKED
    )
    UPDATE task_outbox e SET lease_token=gen_random_uuid(),
        available_at=now()+interval '30 seconds', publish_attempts=publish_attempts+1
    FROM due WHERE e.id=due.id
    RETURNING e.id,e.task_id,e.expected_count,e.kind,e.lease_token
""")
_ACK = text("DELETE FROM task_outbox WHERE id=:id AND lease_token=:lease")
_RETRY = text("""
    UPDATE task_outbox SET lease_token=NULL, last_error=:error,
        available_at=now()+make_interval(secs => 1 << least(6,publish_attempts-1))
    WHERE id=:id AND lease_token=:lease
""")


async def claim(session: AsyncSession, batch: int = 16) -> list[Event]:
    rows = await session.execute(_CLAIM, {"batch": batch})
    return [Event(**row) for row in rows.mappings()]


async def settle(session: AsyncSession, event: Event, error: str | None):
    args = {"id": event.id, "lease": event.lease_token}
    if error is None:
        await session.execute(_ACK, args)
    else:
        await session.execute(_RETRY, dict(args, error=error))


# Go and Rust have 45 s handler deadlines and check redelivery after 60 s.
# Give their normal recovery path priority before handling abandoned rows.
_RECOVER = text("""
    WITH stale AS (
        SELECT id FROM tasks
        WHERE status='running' AND updated_at < timezone('UTC',now()) - interval '90 seconds'
        ORDER BY updated_at,id LIMIT 50 FOR UPDATE SKIP LOCKED
    )
    UPDATE tasks t SET
        status=CASE WHEN t.method IN ('GET','PUT','DELETE') AND t.attempt_count<t.max_attempts
                    THEN 'pending' ELSE 'failed' END,
        updated_at=timezone('UTC',now()),
        result=jsonb_build_object('error','previous attempt expired, HTTP outcome unknown')
    FROM stale WHERE t.id=stale.id AND t.status='running'
    RETURNING t.id,t.status,t.attempt_count
""")


async def recover(session: AsyncSession) -> int:
    rows = (await session.execute(_RECOVER)).all()
    # The trigger created a backup retry. Here the relay is the primary sender.
    pending = [r.id for r in rows if r.status == "pending"]
    if pending:
        await session.execute(
            text("""
            UPDATE task_outbox SET available_at=now()+make_interval(
                secs => 1 << greatest(0,least(expected_count-1,6)))
            WHERE task_id=ANY(CAST(:ids AS uuid[]))
        """),
            {"ids": pending},
        )
    failed = [{"id": r.id, "n": r.attempt_count} for r in rows if r.status == "failed"]
    if failed:
        await session.execute(
            text("""
            INSERT INTO task_outbox(task_id,expected_count,kind)
            VALUES (:id,:n,'failed')
        """),
            failed,
        )
    return len(rows)
