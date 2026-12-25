"""Offline outbox tests. SQL locking and actual delivery are covered by integration tests."""

import asyncio
from contextlib import asynccontextmanager, nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from sqlalchemy.engine import Result
from sqlalchemy.ext.asyncio import AsyncSession

import outbox
from repository import outbox as repo
from services.rabbitmq import Publisher


def event_row():
    return {
        "id": uuid4(),
        "task_id": uuid4(),
        "expected_count": 0,
        "kind": "task",
        "lease_token": uuid4(),
    }


@pytest.fixture
def relay(monkeypatch):
    worker = outbox.Relay()
    worker.publisher = AsyncMock(spec=Publisher)
    monkeypatch.setattr(outbox, "logger", Mock())
    return worker


async def test_dispatch_preserves_per_event_lease_and_commits_before_publish(
    relay, monkeypatch
):
    """The first event fails after the second succeeds. Only the first is retried."""
    rows = [event_row(), event_row()]
    first, second = (repo.Event(**row) for row in rows)
    recovery = Mock(spec=Result)
    recovery.all.return_value = []
    claimed = Mock(spec=Result)
    claimed.mappings.return_value = rows
    execute = AsyncMock(side_effect=[recovery, claimed, None, None])
    publishing = asyncio.Event()
    in_transaction = False
    during_publish = []

    @asynccontextmanager
    async def begin():
        nonlocal in_transaction
        assert not in_transaction
        in_transaction = True
        try:
            yield SimpleNamespace(execute=execute)
        finally:
            in_transaction = False

    async def send(item):
        during_publish.append(in_transaction)
        if item == first:
            await publishing.wait()
            raise ConnectionError("private connection details")
        publishing.set()

    monkeypatch.setattr(outbox, "async_session", SimpleNamespace(begin=begin))
    relay.publisher.publish.side_effect = send
    async with asyncio.timeout(2):
        assert await relay.dispatch() == 2

    assert during_publish == [False, False]
    relay.publisher.ready.assert_awaited_once()
    relay.publisher.close.assert_awaited_once()
    assert [c.args[0] for c in relay.publisher.publish.await_args_list] == [
        first,
        second,
    ]
    retry, ack = execute.await_args_list[-2:]
    assert retry.args[0] is repo._RETRY
    assert retry.args[1] == {
        "id": first.id,
        "lease": first.lease_token,
        "error": "ConnectionError",
    }
    assert ack.args[0] is repo._ACK
    assert ack.args[1] == {"id": second.id, "lease": second.lease_token}
    assert "private connection details" not in str(outbox.logger.mock_calls)


async def test_successful_dispatch_reuses_publisher_and_throttles_recovery(
    relay, monkeypatch
):
    item = repo.Event(**event_row())
    session = Mock(spec=AsyncSession)
    factory = Mock()
    factory.begin.return_value = nullcontext(session)
    monkeypatch.setattr(outbox, "async_session", factory)
    clock = Mock()
    clock.monotonic.return_value = 100
    monkeypatch.setattr(outbox, "time", clock)
    recover = AsyncMock(side_effect=[1, 0])
    settle = AsyncMock()
    monkeypatch.setattr(repo, "recover", recover)
    monkeypatch.setattr(repo, "claim", AsyncMock(side_effect=[[item], [], []]))
    monkeypatch.setattr(repo, "settle", settle)

    assert await relay.dispatch() == 1
    relay.publisher.publish.assert_awaited_once_with(item)
    settle.assert_awaited_once_with(session, item, None)
    clock.monotonic.return_value = 109
    assert await relay.dispatch() == 0
    assert recover.await_count == 1
    clock.monotonic.return_value = 110
    assert await relay.dispatch() == 0
    assert recover.await_count == 2
    assert settle.await_count == 1
    relay.publisher.close.assert_not_awaited()


async def test_recover_schedules_retries_and_failure_notifications_separately():
    pending = SimpleNamespace(id=uuid4(), status="pending", attempt_count=1)
    failed = SimpleNamespace(id=uuid4(), status="failed", attempt_count=3)
    result = Mock(spec=Result)
    result.all.return_value = [pending, failed]
    session = AsyncMock(spec=AsyncSession)
    session.execute.return_value = result

    assert await repo.recover(session) == 2
    _, reschedule, notify = session.execute.await_args_list
    assert reschedule.args[1] == {"ids": [pending.id]}
    assert notify.args[1] == [{"id": failed.id, "n": 3}]


async def test_broker_down_does_not_claim_a_batch(relay, monkeypatch):
    relay.next_sweep = float("inf")
    relay.publisher.ready.side_effect = ConnectionError("broker unavailable")
    factory = Mock()
    monkeypatch.setattr(outbox, "async_session", factory)
    with pytest.raises(ConnectionError):
        await relay.dispatch()
    factory.begin.assert_not_called()
    relay.publisher.publish.assert_not_awaited()


async def test_backoff_is_capped_and_resets_after_success(relay, monkeypatch):
    # Simulate the passage of time without sleeping or changing asyncio globally.
    delays = []
    outcomes = [ConnectionError] * 7 + [1, ConnectionError, 0]
    relay.dispatch = AsyncMock(side_effect=outcomes)
    monkeypatch.setattr(outbox.settings, "outbox_poll_seconds", 0.25)

    async def wait_for(waiter, timeout):
        delays.append(timeout)
        if len(delays) == 9:
            relay.stopping.set()
            return await waiter
        waiter.close()
        raise TimeoutError

    monkeypatch.setattr(outbox, "asyncio", SimpleNamespace(wait_for=wait_for))
    await relay.run()
    assert delays == [1, 2, 4, 8, 16, 30, 30, 1, 0.25]
    assert relay.dispatch.await_count == len(outcomes)
    assert relay.publisher.close.await_count == 9


async def test_relay_cancellation_closes_publisher_without_retry(relay):
    relay.dispatch = AsyncMock(side_effect=asyncio.CancelledError)
    with pytest.raises(asyncio.CancelledError):
        await relay.run()
    relay.dispatch.assert_awaited_once()
    relay.publisher.close.assert_awaited_once()
