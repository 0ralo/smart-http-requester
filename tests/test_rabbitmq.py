"""AMQP contract tests with real message objects and no network connections."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call
from uuid import uuid4

import pytest
from aio_pika import DeliveryMode
from aiormq import spec

from repository.outbox import Event
from services import rabbitmq as mq


def make_event(*, kind="task", count=0):
    return Event(
        id=uuid4(),
        task_id=uuid4(),
        expected_count=count,
        kind=kind,
        lease_token=uuid4(),
    )


async def test_queue_bindings_delays_and_dead_letter_return_path():
    exchanges, queues = {}, {}

    async def exchange(name, kind, *, durable):
        assert kind == "direct" and durable
        exchanges[name] = Mock(name=name)
        return exchanges[name]

    async def queue(name, *, durable, arguments=None):
        assert durable
        queues[name] = SimpleNamespace(arguments=arguments, bind=AsyncMock())
        return queues[name]

    channel = SimpleNamespace(declare_exchange=exchange, declare_queue=queue)
    main, dlx = await mq.declare_topology(channel)
    assert main is exchanges["tasks.exchange"]
    assert dlx is exchanges["tasks.dlx"]
    incoming = queues["tasks.queue"]
    incoming.bind.assert_has_awaits(
        [call(main, routing_key="tasks.queue"), call(dlx, routing_key="tasks.queue")],
        any_order=True,
    )
    assert incoming.arguments["x-dead-letter-exchange"] == "tasks.dlx"
    alias = incoming.arguments["x-dead-letter-routing-key"]
    assert alias == "retry.1s"
    queues["tasks.retry.1s"].bind.assert_any_await(dlx, routing_key=alias)
    for seconds in (1, 2, 4, 8, 16, 32, 64):
        key = f"tasks.retry.{seconds}s"
        retry = queues[key]
        retry.bind.assert_any_await(dlx, routing_key=key)
        assert retry.arguments["x-message-ttl"] == seconds * 1000
        assert retry.arguments["x-dead-letter-exchange"] == "tasks.dlx"
        assert retry.arguments["x-dead-letter-routing-key"] == "tasks.queue"
    queues["tasks.dlq"].bind.assert_awaited_once_with(dlx, routing_key="failed")


@pytest.mark.parametrize(
    "kind, count, key, extra",
    [
        ("task", 0, "tasks.queue", {}),
        ("task", 3, "tasks.queue", {"expected_count": 3}),
        (
            "failed",
            2,
            "failed",
            {"attempts": 2, "error": "previous attempt expired, HTTP outcome unknown"},
        ),
    ],
)
async def test_publish_worker_contract(kind, count, key, extra):
    item = make_event(kind=kind, count=count)
    publisher = mq.Publisher()
    publisher.main = AsyncMock()
    publisher.dlx = AsyncMock()
    target, unused = publisher.main, publisher.dlx
    if kind == "failed":
        target, unused = unused, target
    target.publish.return_value = spec.Basic.Ack()

    await publisher.publish(item)

    unused.publish.assert_not_awaited()
    target.publish.assert_awaited_once()
    args, kwargs = target.publish.await_args
    message = args[0]
    assert kwargs["routing_key"] == key
    assert kwargs["mandatory"] is True
    assert message.delivery_mode == DeliveryMode.PERSISTENT
    assert message.message_id == str(item.id)
    assert message.content_type == "application/json"
    assert json.loads(message.body) == {"task_id": str(item.task_id), **extra}


@pytest.mark.parametrize("confirm", [None, spec.Basic.Nack(), False])
async def test_missing_or_negative_confirmation_is_an_error(confirm):
    publisher = mq.Publisher()
    publisher.main = AsyncMock()
    publisher.main.publish.return_value = confirm
    with pytest.raises(RuntimeError, match="confirm"):
        await publisher.publish(make_event())


def connection():
    channel = AsyncMock(is_closed=False)
    return SimpleNamespace(
        is_closed=False,
        channel=AsyncMock(return_value=channel),
        close=AsyncMock(),
    )


async def test_publisher_reuses_live_channel_and_reconnects_after_close(monkeypatch):
    first, second = connection(), connection()
    connect = AsyncMock(side_effect=[first, second])
    monkeypatch.setattr(mq.aio_pika, "connect", connect)
    publisher = mq.Publisher()

    await publisher.ready()
    await publisher.ready()
    connect.assert_awaited_once()
    first.channel.assert_awaited_once_with(
        publisher_confirms=True, on_return_raises=True
    )
    first.channel.return_value.is_closed = True
    await publisher.ready()
    first.close.assert_awaited_once()
    assert publisher.connection is second
    assert publisher.channel is second.channel.return_value
    await publisher.close()
    await publisher.close()
    second.close.assert_awaited_once()
    assert publisher.main is None and publisher.dlx is None


async def test_depth_probe_is_passive_and_reopens_a_lost_channel(monkeypatch):
    conn = connection()
    first = conn.channel.return_value
    first.declare_queue.return_value.declaration_result.message_count = 7
    connect = AsyncMock(return_value=conn)
    monkeypatch.setattr(mq, "connect", connect)
    depth = mq.QueueDepth()

    assert await depth.read() == 7
    assert await depth.read() == 7
    conn.channel.assert_awaited_once_with(publisher_confirms=False)
    first.declare_queue.assert_awaited_with("tasks.queue", passive=True)

    first.is_closed = True
    second = AsyncMock(is_closed=False)
    second.declare_queue.return_value.declaration_result.message_count = 0
    conn.channel.return_value = second
    assert await depth.read() == 0
    second.declare_queue.assert_awaited_once_with("tasks.queue", passive=True)
    connect.assert_awaited_once()
    await depth.close()
    conn.close.assert_awaited_once()
