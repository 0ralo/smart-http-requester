"""Opt-in suite for a disposable database, Redis and an isolated RabbitMQ vhost."""

import asyncio
import json
import os
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from outbox import Relay
from repository import outbox
from repository.task import TaskRepository
from schemas import TaskCreate
from services.database import async_session, engine
from services.metrics import tasks_created_total
from services.rabbitmq import DLQ_QUEUE, TASK_QUEUE
from services.redis_service import check_rate_limit

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("RUN_INTEGRATION") != "1",
        reason="use a disposable stack with RUN_INTEGRATION=1",
    ),
]


async def scalar(statement, **args):
    async with engine.begin() as conn:
        return await conn.scalar(text(statement), args)


@pytest.fixture
async def live():
    relay = Relay()
    await relay.publisher.ready()
    channel = await relay.publisher.connection.channel()
    main = await channel.declare_queue(TASK_QUEUE, passive=True)
    dlq = await channel.declare_queue(DLQ_QUEUE, passive=True)
    for queue in [main, dlq]:
        assert (
            queue.declaration_result.consumer_count
            == queue.declaration_result.message_count
            == 0
        )
    assert await scalar("SELECT count(*) FROM task_outbox") == 0
    assert await scalar("SELECT count(*) FROM tasks WHERE status='running'") == 0
    try:
        yield relay, main, dlq
    finally:
        if not channel.is_closed:
            await channel.close()
        await relay.publisher.close()


@pytest.fixture
async def account(client, valid_password_hash):
    data = {"username": "test-" + uuid4().hex, "password_hash": valid_password_hash}
    try:
        regs = await asyncio.gather(
            *(client.post("/v1/auth/register", json=data) for _ in range(2))
        )
        assert sorted(r.status_code for r in regs) == [200, 409]
        user_id = next(r.json()["user_id"] for r in regs if r.status_code == 200)
        login = await client.post("/v1/auth/login", json=data)
        assert login.status_code == 200, login.text
        headers = {"Authorization": "Bearer " + login.json()["access_token"]}
        yield user_id, data, headers
    finally:
        await scalar(
            "DELETE FROM tasks WHERE user_id=(SELECT id FROM users WHERE username=:u) RETURNING id",
            u=data["username"],
        )
        await scalar(
            "DELETE FROM users WHERE username=:u RETURNING id", u=data["username"]
        )


async def message(queue):
    msg = await queue.get(timeout=3)
    assert msg.delivery_mode == 2
    data = json.loads(msg.body)
    await msg.ack()
    return data


async def test_expired_session_and_refresh(client, account):
    uid, data, old = account
    await scalar(
        "UPDATE tokens SET valid_until=now()-interval '1 minute' WHERE user_id=:u RETURNING user_id",
        u=uid,
    )
    response = await client.post("/v1/auth/login", json=data)
    new = {"Authorization": "Bearer " + response.json()["access_token"]}
    assert old != new
    assert (await client.get("/v1/auth/me", headers=old)).status_code == 401
    assert (await client.get("/v1/auth/me", headers=new)).status_code == 200
    changed = await client.post("/v1/auth/refresh", headers=new)
    assert changed.status_code == 200
    assert (await client.get("/v1/auth/me", headers=new)).status_code == 401
    rotated = {"Authorization": "Bearer " + changed.json()["access_token"]}
    assert (await client.post("/v1/auth/logout", headers=rotated)).status_code == 200
    assert (await client.get("/v1/auth/me", headers=rotated)).status_code == 401


async def test_atomic_batch_and_competing_relays(client, account, live, offline_dns):
    uid, _, headers = account
    relay, queue, _ = live
    batch = [
        {"url": "https://example.org/a", "max_attempts": 1},
        {
            "url": "https://example.org/b",
            "max_attempts": 20,
            "headers": {"X-Key": "abc"},
        },
    ]
    before = tasks_created_total._value.get()
    response = await client.post("/v1/requests/batch", headers=headers, json=batch)
    assert response.status_code == 202, response.text
    rows = response.json()
    assert [r["url"] for r in rows] == [x["url"] for x in batch]
    assert all(r["status"] == "pending" and r["attempt_count"] == 0 for r in rows)
    assert tasks_created_total._value.get() == before + 2
    assert await scalar("SELECT count(*) FROM task_outbox") == 2
    assert not await queue.get(fail=False)
    another = Relay()
    try:
        assert sum(await asyncio.gather(relay.dispatch(), another.dispatch())) == 2
    finally:
        await another.publisher.close()
    assert await scalar("SELECT count(*) FROM task_outbox") == 0
    assert {(await message(queue))["task_id"] for _ in range(2)} == {
        r["id"] for r in rows
    }
    assert not await queue.get(fail=False)
    offline_dns.reset_mock()
    offline_dns.side_effect = AssertionError("unexpected DNS read")
    assert len((await client.get("/v1/requests/", headers=headers)).json()) == 2
    offline_dns.assert_not_called()
    with pytest.raises(RuntimeError):
        async with async_session.begin() as session:
            await TaskRepository(session).create_tasks_batch(
                uid, [TaskCreate(url="https://example.org")]
            )
            assert await session.scalar(text("select count(*) from task_outbox")) == 1
            assert await relay.dispatch() == 0
            raise RuntimeError("roll back")
    assert await scalar("SELECT count(*) FROM task_outbox") == 0
    assert not await queue.get(fail=False)


async def test_put_cancel_limits_and_owner(client, account, live):
    uid, _, headers = account
    url = {"url": "https://example.org/"}
    for limit in [0, 21]:
        resp = await client.post(
            "/v1/requests/", headers=headers, json=dict(url, max_attempts=limit)
        )
        assert resp.status_code == 422
        with pytest.raises(IntegrityError):
            await scalar(
                "INSERT INTO tasks(url,max_attempts) VALUES ('https://example.org',:n) RETURNING id",
                n=limit,
            )
    assert (
        await client.post("/v1/requests/batch", headers=headers, json=[url] * 51)
    ).status_code == 422
    assert await scalar("SELECT count(*) FROM task_outbox") == 0
    task = await client.post("/v1/requests/", headers=headers, json=url)
    assert task.status_code == 202
    key = UUID(task.json()["id"])
    path = f"/v1/requests/{key}"
    await scalar("UPDATE tasks SET user_id=NULL WHERE id=:key RETURNING id", key=key)
    # A row belonging to a different actual account cannot be modified.
    other = await scalar(
        "INSERT INTO users(username,password_hash) VALUES (:name,'x') RETURNING id",
        name=uuid4().hex,
    )
    try:
        await scalar(
            "UPDATE tasks SET user_id=:u WHERE id=:key RETURNING id", u=other, key=key
        )
        assert (await client.delete(path, headers=headers)).status_code == 403
        assert (await client.put(path, headers=headers, json=url)).status_code == 403
    finally:
        await scalar(
            "UPDATE tasks SET user_id=:u WHERE id=:key RETURNING id", u=uid, key=key
        )
        await scalar("DELETE FROM users WHERE id=:u RETURNING id", u=other)
    changed = await client.put(
        path, headers=headers, json=dict(url, method="POST", body="abc")
    )
    assert changed.json()["body"] == "abc"
    assert (await client.delete(path, headers=headers)).json()["status"] == "canceled"
    assert await scalar("SELECT count(*) FROM task_outbox") == 0
    assert (await client.delete(path, headers=headers)).status_code == 400
    await scalar(
        "UPDATE tasks SET status='pending' WHERE id=:key RETURNING id", key=key
    )
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE tasks SET status='done' WHERE id=:id"), {"id": key}
        )
        cancel = asyncio.create_task(client.delete(path, headers=headers))
        await asyncio.sleep(0.05)
    assert (await cancel).status_code == 400
    assert await scalar("SELECT status FROM tasks WHERE id=:key", key=key) == "done"


async def test_recover_publisher_and_worker(client, account, live):
    uid, _, headers = account
    relay, queue, _ = live

    async def create(method):
        r = await client.post(
            "/v1/requests/",
            headers=headers,
            json={"url": "https://example.org", "method": method},
        )
        return UUID(r.json()["id"])

    key = await create("GET")
    async with async_session.begin() as session:
        (old,) = await outbox.claim(session)
    assert await relay.dispatch() == 0
    await scalar("UPDATE task_outbox SET available_at=now() RETURNING id")
    async with async_session.begin() as session:
        (new,) = await outbox.claim(session)
        await outbox.settle(session, old, None)
    assert await scalar("SELECT lease_token FROM task_outbox") == new.lease_token
    await scalar("UPDATE task_outbox SET available_at=now() RETURNING id")
    await queue.unbind("tasks.exchange", routing_key=TASK_QUEUE)
    await relay.dispatch()
    assert await scalar("SELECT last_error FROM task_outbox") is not None
    await scalar("UPDATE task_outbox SET available_at=now() RETURNING id")
    assert await relay.dispatch() == 1
    await relay.publisher.ready()
    fresh = await relay.publisher.channel.declare_queue(TASK_QUEUE, passive=True)
    assert (await message(fresh)) == {"task_id": str(key)}
    post = await create("POST")
    await scalar(
        """UPDATE tasks SET status='running',attempt_count=1,
                 updated_at=timezone('UTC',now())-interval '2 minutes' WHERE user_id=:u RETURNING id""",
        u=uid,
    )
    async with async_session.begin() as session:
        assert await outbox.recover(session) == 2
    assert await scalar("SELECT status FROM tasks WHERE id=:key", key=post) == "failed"
    assert await scalar("SELECT status FROM tasks WHERE id=:key", key=key) == "pending"
    await scalar("UPDATE task_outbox SET available_at=now() RETURNING id")
    assert await relay.dispatch() == 2
    assert await message(fresh) == {"task_id": str(key), "expected_count": 1}
    failed = await relay.publisher.channel.declare_queue(DLQ_QUEUE, passive=True)
    assert (await message(failed))["task_id"] == str(post)


async def test_redis_rate_limit_and_metrics(client, live, account, offline_dns):
    _, _, headers = account
    relay, queue, _ = live
    key = f"test-limit:{uuid4()}"
    assert (await check_rate_limit(key, 1, 60))[0]
    assert not (await check_rate_limit(key, 1, 60))[0]
    urls = [{"url": "https://example.org/"}] * 20
    assert (
        await client.post("/v1/requests/batch", json=urls, headers=headers)
    ).status_code == 202
    for _ in range(3):
        assert (
            await client.post("/v1/requests/batch", json=urls, headers=headers)
        ).status_code == 202
    offline_dns.reset_mock()
    assert len((await client.get("/v1/requests/", headers=headers)).json()) == 20
    offline_dns.assert_not_called()
    while await relay.dispatch():
        pass
    metrics = (await client.get("/v1/metrics")).text
    assert "tasks_in_queue 80.0" in metrics
    assert "outbox_pending 0.0" in metrics
    for _ in range(80):
        await message(queue)
    assert "tasks_in_queue 0.0" in (await client.get("/v1/metrics")).text


async def test_embedded_relay_and_lost_retry(client, account, live, monkeypatch):
    from application import app, lifespan
    from config import settings

    monkeypatch.setattr(settings, "outbox_mode", "embedded")
    monkeypatch.setattr(settings, "outbox_poll_seconds", 0.05)
    _, _, headers = account
    _, queue, _ = live

    async def receive():
        async with asyncio.timeout(6):
            while (msg := await queue.get(fail=False)) is None:
                await asyncio.sleep(0.025)
            assert msg.delivery_mode == 2
            await msg.ack()
            return json.loads(msg.body)

    async with lifespan(app):
        r = await client.post(
            "/v1/requests/", headers=headers, json={"url": "https://example.org"}
        )
        key = UUID(r.json()["id"])
        assert await receive() == {"task_id": str(key)}
        await scalar(
            """UPDATE tasks SET status='running',attempt_count=1
                     WHERE id=:key RETURNING id""",
            key=key,
        )
        # Simulate a worker that committed pending but died before publishing to the TTL queue.
        await scalar(
            "UPDATE tasks SET status='pending' WHERE id=:key RETURNING id", key=key
        )
        assert await scalar(
            """SELECT available_at>now()+interval '55 seconds'
                              FROM task_outbox WHERE task_id=:key""",
            key=key,
        )
        await scalar(
            "UPDATE task_outbox SET available_at=now() WHERE task_id=:key RETURNING id",
            key=key,
        )
        assert await receive() == {"task_id": str(key), "expected_count": 1}
        # A normal claim removes the next fallback before it becomes due.
        await scalar(
            "UPDATE tasks SET status='running',attempt_count=2 WHERE id=:key RETURNING id",
            key=key,
        )
        await scalar(
            "UPDATE tasks SET status='pending' WHERE id=:key RETURNING id", key=key
        )
        assert await scalar("SELECT count(*) FROM task_outbox") == 1
        await scalar(
            "UPDATE tasks SET status='running',attempt_count=3 WHERE id=:key RETURNING id",
            key=key,
        )
        assert await scalar("SELECT count(*) FROM task_outbox") == 0


async def test_legacy_rows_are_not_replayed(client, account, live):
    uid, _, headers = account
    key = await scalar(
        """INSERT INTO tasks(user_id,url,method,status)
        VALUES (:uid,'https://example.org','POST','BEFORE RMQ') RETURNING id""",
        uid=uid,
    )
    result = await client.get(f"/v1/requests/{key}", headers=headers)
    assert result.json()["status"] == "needs_review"
    assert (
        await client.delete(f"/v1/requests/{key}", headers=headers)
    ).status_code == 400
    assert await live[0].dispatch() == 0
    assert not await live[1].get(fail=False)


async def test_retry_alias_and_expiration(live):
    import aio_pika

    relay, _, _ = live
    expected = [str(uuid4()), str(uuid4())]
    for key, task in zip(("retry.1s", "tasks.retry.1s"), expected, strict=True):
        await relay.publisher.dlx.publish(
            aio_pika.Message(
                body=json.dumps({"task_id": task}).encode(),
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            ),
            routing_key=key,
            mandatory=True,
        )
    async with asyncio.timeout(6):
        while (
            q := await relay.publisher.channel.declare_queue(TASK_QUEUE, passive=True)
        ).declaration_result.message_count < 2:
            await asyncio.sleep(0.05)
    assert [(await message(q))["task_id"] for _ in range(2)] == expected
