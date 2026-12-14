"""One confirmed publisher per relay process, recreated after a disconnect."""

import asyncio
import json
from contextlib import suppress

import aio_pika
from aiormq import spec

from config import settings

TASK_EXCHANGE = "tasks.exchange"
TASK_QUEUE = "tasks.queue"
DLX_EXCHANGE = "tasks.dlx"
DLQ_QUEUE = "tasks.dlq"
DELAYS = (1, 2, 4, 8, 16, 32, 64)


async def connect():
    return await aio_pika.connect(
        host=settings.rabbitmq_host,
        port=settings.rabbitmq_port,
        login=settings.rabbitmq_user,
        password=settings.rabbitmq_password,
        virtualhost=settings.rabbitmq_vhost or "/",
        timeout=4,
        heartbeat=30,
    )


async def declare_topology(channel):
    main = await channel.declare_exchange(TASK_EXCHANGE, "direct", durable=True)
    dlx = await channel.declare_exchange(DLX_EXCHANGE, "direct", durable=True)
    # RabbitMQ queue arguments are immutable. Retain the original key on the
    # main queue and bind it as an alias on the one-second retry queue.
    queue = await channel.declare_queue(
        TASK_QUEUE,
        durable=True,
        arguments={
            "x-dead-letter-exchange": DLX_EXCHANGE,
            "x-dead-letter-routing-key": "retry.1s",
        },
    )
    await queue.bind(main, routing_key=TASK_QUEUE)
    await queue.bind(dlx, routing_key=TASK_QUEUE)
    for seconds in DELAYS:
        name = f"tasks.retry.{seconds}s"
        retry = await channel.declare_queue(
            name,
            durable=True,
            arguments={
                "x-message-ttl": seconds * 1000,
                "x-dead-letter-exchange": DLX_EXCHANGE,
                "x-dead-letter-routing-key": TASK_QUEUE,
            },
        )
        await retry.bind(dlx, routing_key=name)
        if seconds == 1:
            await retry.bind(dlx, routing_key="retry.1s")
    failed = await channel.declare_queue(DLQ_QUEUE, durable=True)
    await failed.bind(dlx, routing_key="failed")
    return main, dlx


class Publisher:
    def __init__(self):
        self.connection = None
        self.channel = None
        self.main = None
        self.dlx = None

    async def close(self):
        old = self.connection
        self.connection = self.channel = self.main = self.dlx = None
        if old is not None and not old.is_closed:
            with suppress(Exception):
                await asyncio.wait_for(old.close(), timeout=3)

    async def ready(self):
        if (
            self.connection
            and not self.connection.is_closed
            and self.channel
            and not self.channel.is_closed
            and self.main
        ):
            return
        await self.close()
        async with asyncio.timeout(10):
            self.connection = await connect()
            self.channel = await self.connection.channel(
                publisher_confirms=True, on_return_raises=True
            )
            self.main, self.dlx = await declare_topology(self.channel)

    async def publish(self, event):
        payload = {"task_id": str(event.task_id)}
        if event.kind == "failed":
            payload.update(
                attempts=event.expected_count,
                error="previous attempt expired, HTTP outcome unknown",
            )
            exchange, key = self.dlx, "failed"
        else:
            if event.expected_count:
                payload["expected_count"] = event.expected_count
            exchange, key = self.main, TASK_QUEUE
        message = aio_pika.Message(
            body=json.dumps(payload).encode(),
            content_type="application/json",
            message_id=str(event.id),
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        )
        confirmation = await exchange.publish(
            message, routing_key=key, mandatory=True, timeout=5
        )
        confirmed = isinstance(confirmation, spec.Basic.Ack)
        if not confirmed:
            raise RuntimeError("Broker did not confirm delivery")


class QueueDepth:
    """Passive inspection on the metrics endpoint, independent of the relay."""

    def __init__(self):
        self.connection = None
        self.channel = None
        self.lock = asyncio.Lock()

    async def read(self) -> int:
        async with asyncio.timeout(2), self.lock:
            if self.connection is None or self.connection.is_closed:
                self.connection = await connect()
                self.channel = None
            if self.channel is None or self.channel.is_closed:
                self.channel = await self.connection.channel(publisher_confirms=False)
            queue = await self.channel.declare_queue(TASK_QUEUE, passive=True)
            return queue.declaration_result.message_count

    async def close(self):
        if self.connection is not None:
            with suppress(Exception):
                await asyncio.wait_for(self.connection.close(), 3)
        self.connection = self.channel = None


queue_depth = QueueDepth()
